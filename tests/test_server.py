"""Smoke test lokalnego serwera HTTP (bez otwierania przegladarki)."""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app import AppState, Handler  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
GAME_DIR = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
LANG = CONFIG.get("lang", "pol")


@unittest.skipUnless(GAME_DIR.is_dir(), f"brak katalogu gry: {GAME_DIR}")
class ServerSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Handler.state = AppState(GAME_DIR, LANG)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path: str):
        with urllib.request.urlopen(self.base + path, timeout=30) as response:
            return response.status, response.read()

    def test_health(self):
        status, body = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_index(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"CNMX Toolkit", body)

    def test_report(self):
        status, body = self.get("/api/report")
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertEqual(report["tables"]["goods"]["status"], "ok")

    def test_table(self):
        status, body = self.get("/api/table?name=goods")
        self.assertEqual(status, 200)
        self.assertGreater(len(json.loads(body)["rows"]), 0)


if __name__ == "__main__":
    unittest.main()
