#!/usr/bin/env python3
"""Тесты tools/status_lint.py. Запуск: python3 tools/test_status_lint.py"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = """# State

Дата записи: 5 декабря 2026. Факты сообщил владелец.

## 2. Продукты

### 2.1 Не запущены

1. [shopbot](https://github.com/kartuznik/shopbot)
2. [vacancy-hunter](https://github.com/kartuznik/vacancy-hunter-bot) (репозиторий `vacancy-hunter-bot`)
3. [telegram-ai-bot](https://github.com/kartuznik/telegram-ai-bot), он же Kuzya

### 2.2 Работают независимо от хоста

- [poket_game](https://kartuznik.github.io/poket_game/)
"""


class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "STATE.md").write_text(STATE, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def lint(self, *a):
        return subprocess.run([sys.executable, str(HERE / "status_lint.py"), "--root", str(self.d),
                               "--today", "2026-12-07", *a], capture_output=True, text=True)

    def write(self, name, text):
        (self.d / name).write_text(text, encoding="utf-8")

    def test_running_claim_is_error(self):
        self.write("a.md", "Сейчас shopbot работает в production.\n")
        r = self.lint()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("«shopbot» назван работающим", r.stdout)

    def test_alias_and_repo_names(self):
        self.write("a.md", "Kuzya запущен и отвечает.\nvacancy-hunter-bot online.\n")
        r = self.lint()
        self.assertEqual(r.stdout.count("назван работающим"), 2, r.stdout)

    def test_negations_and_pages_ok(self):
        self.write("a.md", "shopbot не запущен с 29.11.\nshopbot законсервирован, раньше работал.\n"
                           "poket_game работает на Pages.\nshopbot был запущен до остановки хоста.\n"
                           "```\nshopbot работает\n```\n")
        r = self.lint()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_baseline(self):
        self.write("a.md", "shopbot работает.\n")
        self.assertEqual(self.lint("--update-baseline").returncode, 0)
        r = self.lint()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("(известная)", r.stdout)

    def test_external_readme_warnings_only(self):
        rd = self.d / "rd"
        rd.mkdir()
        (rd / "shopbot.README.md").write_text("# Shopbot\nБот сейчас запущен на сервере.\n", encoding="utf-8")
        r = self.lint("--readmes", str(rd))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("shopbot/README.md:2", r.stdout)
        self.assertIn("нет слов о консервации", r.stdout)

    def test_stale_host_and_old_state(self):
        self.write("a.md", "Каноническая копия: `/opt/x/y.md`.\n")
        r = self.lint("--today", "2027-02-01")
        self.assertIn("устаревшая формулировка", r.stdout)
        self.assertIn("старше 30 дней", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
