#!/usr/bin/env python3
"""Тесты tools/hygiene_scan.py. Запуск: python3 tools/test_hygiene_scan.py

Опасные образцы собираются из кусков во время теста, чтобы в самом файле их не было.
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hygiene_scan as H  # noqa: E402

J = "".join


def codes(text):
    return {f["code"] for f in H.scan_text("x.md", text, [])}


class Rules(unittest.TestCase):
    def test_forbidden_hit(self):
        cases = {
            "SECRET": J(["gh", "p_", "A1b2" * 9]),
            "SECRET_ASSIGN": J(["api_key = ", "Zx9" * 9]),
            "WEBHOOK_PATH": J(["адрес https://example.org", "/web", "hook/", "abc123"]),
            "HOST_ADDR": J(["хост ", "203.", "0.113.", "7"]),
            "SSH": J(["ssh ", "deploy", "@", "example.org"]),
            "UNIT_NAME": J(["запуск ", "mybot", ".ser", "vice"]),
            "BACKUP_PATH": J(["cp db ", "/srv/", "back", "ups/", "db.sqlite"]),
            "PRIVILEGE": J(["user ALL=(ALL) ", "NOPASS", "WD: ALL"]),
        }
        for code, text in cases.items():
            self.assertIn(code, codes(text), (code, text))

    def test_allowed_not_hit(self):
        allowed = [
            "Сервис слушает порт 8080 (role port), мониторинг на :9100.",
            "Платёжный провайдер YooKassa; оплата картой.",
            "Управление: systemd. Запуск через Docker Compose.",
            "webhook на порту 8443",
            "интеграции через API/webhooks/CRM",
            "localhost 127.0.0.1:5001",
            "подсети провайдера " + J(["185.", "71.", "76.0", "/27"]),
            "token: ${BOT_TOKEN}",
            "password: <задать в .env>",
        ]
        for text in allowed:
            self.assertEqual(codes(text), set(), text)


class Repo(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / ".hygiene").mkdir()
        (self.d / "README.md").write_text("ok\n" + J(["ssh ", "root", "@", "example.org"]) + "\n", encoding="utf-8")
        (self.d / "RULES.md").write_text("Role ports собственных сервисов разрешены\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_scan(self, *a):
        return subprocess.run([sys.executable, str(HERE / "hygiene_scan.py"), "--root", str(self.d), *a],
                              capture_output=True, text=True)

    def test_new_finding_fails_then_baseline(self):
        r = self.run_scan()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("НОВАЯ: README.md:2: [SSH]", r.stdout)
        self.assertEqual(self.run_scan("--update-baseline").returncode, 0)
        base = (self.d / ".hygiene" / "baseline.txt").read_text(encoding="utf-8")
        self.assertNotIn("example.org", base)  # в baseline только отпечатки
        r = self.run_scan()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("известных (baseline) 1", r.stdout)

    def test_warn_only(self):
        self.assertEqual(self.run_scan("--warn-only").returncode, 0)

    def test_allow_file(self):
        (self.d / ".hygiene" / "allow.txt").write_text("README\\.md :: example\\.org\n", encoding="utf-8")
        self.assertEqual(self.run_scan().returncode, 0)

    def test_must_keep(self):
        (self.d / ".hygiene" / "must_keep.txt").write_text("RULES.md :: Role ports :: разрешено\n", encoding="utf-8")
        (self.d / ".hygiene" / "allow.txt").write_text("README\\.md :: example\\.org\n", encoding="utf-8")
        self.assertEqual(self.run_scan().returncode, 0)
        (self.d / "RULES.md").write_text("вычищено\n", encoding="utf-8")
        r = self.run_scan()
        self.assertEqual(r.returncode, 1)
        self.assertIn("ПРОПАЛО", r.stdout)

    def test_scanner_source_has_no_findings(self):
        src = (HERE / "hygiene_scan.py").read_text(encoding="utf-8")
        self.assertEqual([f for f in H.scan_text("hygiene_scan.py", src, [])], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
