#!/usr/bin/env python3
"""Сканер гигиены публичных и приватных файлов Team Kartuznik (RULES.md §4, §14–15, §17).

Ищет ОБОБЩЁННЫЕ признаки того, что в файл попали: пути вебхуков, адреса и имена хостов,
учётные записи и SSH-конкретика, имена юнитов, пути бэкапов, привилегии, значения секретов.
Конкретных запрещённых значений в этом файле нет — только шаблоны.

Разрешено и НЕ считается находкой (решения владельца, RULES §15/§17): role ports собственных
сервисов, имя платёжного провайдера, класс управления (systemd, Docker Compose), слово
webhook рядом с портом. Точечные исключения — в .hygiene/allow.txt; известные на момент
внедрения находки — в .hygiene/baseline.txt (только отпечатки sha256, без текста строки).

Режимы: по умолчанию новые находки → код 1; --warn-only → всегда 0. --update-baseline
переписывает baseline текущими находками (делает человек осознанно).
Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

TEXT_EXT = {".md", ".txt", ".py", ".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".sh",
            ".example", ".env", ".conf", ".service", ".timer", ".html", ".js", ".ts", ""}

# (код, описание, шаблон). Шаблоны обобщённые; значений нет.
RULES = [
    ("SECRET", "похоже на значение токена или ключа", re.compile(
        r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b|\bsk-(?:proj-)?[A-Za-z0-9_-]{30,}\b"
        r"|\bAKIA[0-9A-Z]{16}\b|\b\d{8,10}:AA[A-Za-z0-9_-]{30,}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"|\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("SECRET_ASSIGN", "секрет с длинным значением в присваивании", re.compile(
        r"(?i)\b(?:api[_-]?key|secret(?:_key)?|password|passwd|token|access[_-]?key)\b\s*[:=]\s*['\"]?"
        r"(?![<{$])(?=[A-Za-z0-9/+_\-]*\d)(?=[A-Za-z0-9/+_\-]*[A-Za-z])[A-Za-z0-9/+_\-]{24,}")),
    ("WEBHOOK_PATH", "путь вебхука (слово webhook рядом с портом разрешено)", re.compile(
        r"(?i)(?:^|[\s`'\"(=]|:\d{2,5}|\.[a-z]{2,10})/(?:[a-z0-9_.-]+/)*(?:[a-z0-9_-]*[-_])?webhooks?/[a-z0-9_{}<>:.-]+"
        r"|/bot\d{6,}:|\bwebhook[_ -]?(?:path|url)\b\s*[:=]\s*['\"]?/\S+")),
    ("HOST_ADDR", "IP-адрес хоста", re.compile(
        r"(?<![\d.])(?!(?:127\.0\.0\.1|0\.0\.0\.0|255\.255\.255\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+)\b)"
        r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.]|/\d)")),  # подсеть /NN — публичные диапазоны провайдеров
    ("SSH", "SSH-конкретика: user@host, порт, конфиг", re.compile(
        r"\bssh\s+(?:-\S+\s+)*[A-Za-z0-9._-]+@[A-Za-z0-9.-]+|\bssh\s+-p\s*\d+|^\s*(?:HostName|IdentityFile)\s+\S+"
        r"|\b[a-z_][a-z0-9_-]{1,31}@(?:\d{1,3}\.){3}\d{1,3}\b", re.M)),
    ("UNIT_NAME", "имя юнита systemd (класс «systemd» разрешён)", re.compile(
        r"\b[A-Za-z0-9][A-Za-z0-9_@.-]*\.(?:service|timer|socket)\b")),
    ("BACKUP_PATH", "путь бэкапа", re.compile(
        r"(?i)(?:^|[\s`'\"(])/(?:[\w.-]+/)*(?:backups?|bak|dumps?)/[\w./-]+|(?:^|[\s`'\"(])/(?:[\w.-]+/)+[\w.-]+\.(?:sql|dump)(?:\.gz)?\b")),
    ("PRIVILEGE", "привилегии и пути эскалации", re.compile(
        r"(?i)\bN[O]PASSWD\b|/etc/sudo[e]rs|\bsudo[e]rs\.d\b|\buserm[o]d\s+-aG\b|\bALL\s*=\s*\(A[L]L")),  # [X] — чтобы файл не ловил сам себя
]


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def fingerprint(path: str, code: str, line: str) -> str:
    return f"{path}|{code}|{sha(line.strip())}"


def load_list(p: Path) -> list[str]:
    if not p.exists():
        return []
    return [ln.strip() for ln in p.read_text(encoding="utf-8").split("\n") if ln.strip() and not ln.startswith("#")]


def tracked_files(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout
        return [x for x in out.split("\n") if x]
    except Exception:
        return [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


def scan_text(path: str, text: str, allow: list[tuple[str, re.Pattern]]):
    found = []
    for no, line in enumerate(text.split("\n"), 1):
        for code, desc, rx in RULES:
            for m in rx.finditer(line):
                if any(re.fullmatch(fp, path) and ar.search(line) for fp, ar in allow):
                    continue
                found.append({"path": path, "line": no, "code": code, "desc": desc, "text": line})
                break
    return found


def parse_allow(lines: list[str]):
    out = []
    for ln in lines:
        if "\t" in ln:
            fp, rx = ln.split("\t", 1)
        elif " :: " in ln:
            fp, rx = ln.split(" :: ", 1)
        else:
            continue
        out.append((fp.strip(), re.compile(rx.strip())))
    return out


def must_keep(root: Path, lines: list[str]) -> list[str]:
    """Обратная проверка: разрешённое и обязательное не вычищено (ложная «чистка»)."""
    errs = []
    for ln in lines:
        parts = [x.strip() for x in ln.split(" :: ")]
        if len(parts) < 2:
            continue
        f, rx = parts[0], parts[1]
        why = parts[2] if len(parts) > 2 else ""
        p = root / f
        if not p.exists() or not re.search(rx, p.read_text(encoding="utf-8")):
            errs.append(f"{f}: пропало обязательное/разрешённое «{rx}» ({why}) — не вычищать разрешённое (RULES §17 п.3)")
    return errs


def scan_repo(root: Path, conf: Path, files: list[str] | None = None):
    allow = parse_allow(load_list(conf / "allow.txt"))
    base = set(load_list(conf / "baseline.txt"))
    self_name = Path(__file__).name
    res = []
    for f in (files if files is not None else tracked_files(root)):
        p = root / f
        if Path(f).name in (self_name, "test_" + self_name) or f.startswith(".hygiene/"):
            continue
        if Path(f).suffix.lower() not in TEXT_EXT or not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        res += scan_text(f, text, allow)
    for r in res:
        r["fp"] = fingerprint(r["path"], r["code"], r["text"])
        r["known"] = r["fp"] in base
    keep = must_keep(root, load_list(conf / "must_keep.txt"))
    return res, keep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--conf", default=None, help="папка с allow.txt / baseline.txt / must_keep.txt (по умолчанию <root>/.hygiene)")
    ap.add_argument("--warn-only", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--show-known", action="store_true", help="печатать и известные (baseline) находки")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    conf = Path(a.conf) if a.conf else root / ".hygiene"
    res, keep = scan_repo(root, conf)
    if a.update_baseline:
        conf.mkdir(parents=True, exist_ok=True)
        head = ("# Известные находки на момент внедрения: путь|код|sha256 строки (без текста).\n"
                "# Новые находки сюда не добавлять молча — либо исправить файл, либо allow.txt с причиной.\n")
        (conf / "baseline.txt").write_text(head + "\n".join(sorted({r["fp"] for r in res})) + "\n", encoding="utf-8")
        print(f"baseline: {len({r['fp'] for r in res})} отпечатков")
        return 0
    new = [r for r in res if not r["known"]]
    known = [r for r in res if r["known"]]
    for r in (res if a.show_known else new):
        tag = "известная" if r["known"] else "НОВАЯ"
        print(f"{tag}: {r['path']}:{r['line']}: [{r['code']}] {r['desc']}")
    for e in keep:
        print("ПРОПАЛО: " + e)
    print(f"hygiene: новых {len(new)}, известных (baseline) {len(known)}, пропавших обязательных {len(keep)}")
    if a.warn_only:
        return 0
    return 1 if (new or keep) else 0


if __name__ == "__main__":
    sys.exit(main())
