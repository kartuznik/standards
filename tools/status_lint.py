#!/usr/bin/env python3
"""Линтер статусов продуктов по STATE.md (источник истины о состоянии продуктов и хоста).

1. Строка, где законсервированный продукт (STATE.md §2.1) назван работающим
   («работает», «запущен», «в production», «online», «live»…) без отрицания → находка.
2. README законсервированного продукта без слов о консервации/остановке → предупреждение.
3. Устаревшие формулировки про хост (пути на выведенном хосте как «каноническая копия»,
   «хранятся только на сервере») → предупреждение.
4. STATE.md старше 30 дней → предупреждение.

Файлы этого репозитория (--root): находки п.1 → код 1 (кроме отпечатков в .status-lint/baseline.txt).
Внешние README (--readmes DIR): только предупреждения. Stdlib only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import subprocess
import sys
from pathlib import Path

RUNNING = re.compile(r"(?i)(?<![\w-])(работает|работают|запущен[аоы]?|в\s+production|в\s+проде|крутится|online|онлайн|live)(?![\w-])")
NEGATION = re.compile(r"(?i)(не\s+(?:запущен|работа)|законсерв|остановлен|выведен|снят[ыа]?\s+с|был[аио]?\s+запущен|до\s+(?:остановки|вывода|29\.11)|"
                      r"раньше|ранее|не\s+live|offline|не\s+онлайн|когда\s+(?:хост|сервис)|при\s+(?:воскрешении|запуске)|если\s+(?:запущен|бот))")
SELF_RUNNING = re.compile(r"(?i)(?<![\w-])(сейчас\s+запущен[аоы]?|запущен[аоы]?\s+на\s+(?:сервере|хосте|vps)|в\s+production\s+с|работает\s+24/7)(?![\w-])")
CONSERVED_HINT = re.compile(r"(?i)законсерв|не\s+запущен|остановлен|выведен|conserved|archived|не\s+работает")
STALE_HOST = [
    (re.compile(r"(?i)каноническ\w+\s+копи\w*:\s*`?/opt/"), "каноническая копия на выведенном хосте"),
    (re.compile(r"(?i)хранятся\s+\*{0,2}только\*{0,2}\s+в\s+`?/opt/"), "«хранятся только» на выведенном хосте"),
]
MONTHS = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8,
          "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}


def section(text: str, head_rx: str) -> str:
    m = re.search(head_rx, text, re.M)
    if not m:
        return ""
    n = re.search(r"^#{2,3} ", text[m.end():], re.M)
    return text[m.end(): m.end() + n.start() if n else len(text)]


def products(state: str):
    """[(основное имя, репозиторий, {алиасы})] из STATE.md §2.1."""
    out = []
    for ln in section(state, r"^### 2\.1 .*$").split("\n"):
        m = re.match(r"^\d+\.\s+\[([^\]]+)\]\(https://github\.com/kartuznik/([^)/]+)\)(.*)$", ln.strip())
        if not m:
            continue
        name, repo, rest = m[1], m[2], m[3]
        al = {name, repo}
        al |= set(re.findall(r"репозиторий `([^`]+)`", rest))
        al |= set(re.findall(r"он же ([A-Za-zА-Яа-я_-]+)", rest))
        for a in list(al):
            b = re.sub(r"[-_]bot$", "", a, flags=re.I)
            if b != a and len(b) >= 5:
                al.add(b)
        al = {a for a in al if len(a) >= 4}
        out.append((name, repo, al))
    return out


def state_date(state: str):
    m = re.search(r"Дата записи:\s*(\d{1,2})\s+([а-я]+)\s+(\d{4})", state)
    if m and m[2] in MONTHS:
        return dt.date(int(m[3]), MONTHS[m[2]], int(m[1]))
    return None


def name_rx(aliases):
    return re.compile(r"(?i)(?<![\w-])(" + "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True)) + r")(?![\w-])")


def lint_text(path: str, text: str, prods):
    hits = []
    rxs = [(name, name_rx(al)) for name, _, al in prods]
    in_code = False
    for no, line in enumerate(text.split("\n"), 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not RUNNING.search(line) or NEGATION.search(line):
            continue
        for name, rx in rxs:
            if rx.search(line):
                hits.append({"path": path, "line": no, "product": name, "text": line})
                break
    stale = []
    for no, line in enumerate(text.split("\n"), 1):
        for rx, why in STALE_HOST:
            if rx.search(line):
                stale.append({"path": path, "line": no, "why": why})
    return hits, stale


def fp(h):
    return f"{h['path']}|{h['product']}|{hashlib.sha256(h['text'].strip().encode()).hexdigest()[:16]}"


def md_files(root: Path):
    try:
        out = subprocess.run(["git", "ls-files", "*.md"], cwd=root, capture_output=True, text=True, check=True).stdout
        return [x for x in out.split("\n") if x]
    except Exception:
        return [str(p.relative_to(root)) for p in root.rglob("*.md") if ".git" not in p.parts]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Линтер статусов продуктов по STATE.md")
    ap.add_argument("--root", default=".")
    ap.add_argument("--state", default=None, help="путь к STATE.md (по умолчанию <root>/STATE.md)")
    ap.add_argument("--readmes", default=None, help="папка с внешними README <repo>.README.md (только предупреждения)")
    ap.add_argument("--today", default=None)
    ap.add_argument("--update-baseline", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    state_path = Path(a.state) if a.state else root / "STATE.md"
    state = state_path.read_text(encoding="utf-8")
    prods = products(state)
    if not prods:
        print("ОШИБКА: в STATE.md не найден список §2.1 — линтер не знает, что законсервировано")
        return 1
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    errors, warns = [], []
    own = []
    for f in md_files(root):
        if f.endswith("STATE.md") or f.startswith(".status-lint/"):
            continue
        h, s = lint_text(f, (root / f).read_text(encoding="utf-8"), prods)
        own += h
        warns += [f"{x['path']}:{x['line']}: устаревшая формулировка — {x['why']} (хост выведен, STATE.md §1)" for x in s]
    base_p = root / ".status-lint" / "baseline.txt"
    if a.update_baseline:
        base_p.parent.mkdir(exist_ok=True)
        base_p.write_text("# Известные на момент внедрения находки: путь|продукт|sha256 строки.\n"
                          + "\n".join(sorted({fp(h) for h in own})) + "\n", encoding="utf-8")
        print(f"baseline: {len(own)}")
        return 0
    base = set(x.strip() for x in base_p.read_text(encoding="utf-8").split("\n")) if base_p.exists() else set()
    for h in own:
        msg = f"{h['path']}:{h['line']}: «{h['product']}» назван работающим, а в STATE.md §2.1 он не запущен"
        (warns if fp(h) in base else errors).append(msg + (" (известная)" if fp(h) in base else ""))
    if a.readmes:
        for p in sorted(Path(a.readmes).glob("*.README.md")):
            repo = p.name[:-len(".README.md")]
            text = p.read_text(encoding="utf-8")
            h, s = lint_text(f"{repo}/README.md", text, prods)
            seen_lines = {x["line"] for x in h}
            if any(repo == r for _, r, _ in prods):
                in_code = False
                for no, line in enumerate(text.split("\n"), 1):
                    if line.strip().startswith("```"):
                        in_code = not in_code
                        continue
                    if not in_code and no not in seen_lines and SELF_RUNNING.search(line) and not NEGATION.search(line):
                        h.append({"path": f"{repo}/README.md", "line": no, "product": repo, "text": line})
            warns += [f"{x['path']}:{x['line']}: «{x['product']}» назван работающим (STATE.md: не запущен)" for x in h]
            if any(repo == r for _, r, _ in prods) and not CONSERVED_HINT.search(text):
                warns.append(f"{repo}/README.md: нет слов о консервации/остановке, а в STATE.md §2.1 продукт не запущен")
    d = state_date(state)
    if d and (today - d).days > 30:
        warns.append(f"STATE.md: дата записи {d.isoformat()} старше 30 дней — проверить актуальность")
    for w in warns:
        print("ПРЕДУПРЕЖДЕНИЕ: " + w)
    for e in errors:
        print("ОШИБКА: " + e)
    print(f"status-lint: продуктов в §2.1 {len(prods)}, ошибок {len(errors)}, предупреждений {len(warns)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
