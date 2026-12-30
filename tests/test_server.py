"""Smoke test lokalnego serwera HTTP (bez otwierania przegladarki)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.goods import (  # noqa: E402
    CNMX_GOODS_REL,
    GOODCATEGORIES_REL,
    GOODGRAPHICS_REL,
    GOODTYPES_REL,
    LANDSCAPE_GOOD_MAP_REL,
    LANDSCAPETYPES_REL,
    RANDOMPALETTE_REL,
)
from core.houses import HOUSE_GFX_REL, HOUSE_NAMES_REL, HOUSES_REL, JOBTYPES_REL  # noqa: E402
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

    def test_options(self):
        status, body = self.get("/api/options")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn("good_coal", data["palettes"])
        self.assertIn(50, data["free_good_ids"])
        self.assertTrue(any(e["id"] == 50 and e["existing_name"] for e in data["free_good_entries"]))
        self.assertTrue(any(f["name"] == "goods_stone.pcx" for f in data["good_pcx_files"]))
        self.assertTrue(any(f["name"] == "haus01.pcx" for f in data["house_pcx_files"]))
        self.assertIn("house01", data["house_palettes"])
        self.assertIn("colors grey dark", data["carry_colors"])
        self.assertTrue(any(p["editname"] == "stone pile 01" for p in data["pile_templates"]))
        self.assertEqual(len(data["logicmaintypes"]), 7)
        self.assertEqual(len(data["categories"]), 6)
        self.assertTrue(any(h["id"] == 57 and h["single_level_gfx"] for h in data["houses"]))
        tmpl = data.get("templates", {})
        self.assertEqual(len(tmpl.get("piles", [])), 5)
        self.assertTrue(any(h["house_id"] == 57 for h in tmpl.get("houses", [])))

    def test_template_png_endpoints(self):
        status, body = self.get(
            "/api/template/frame.png?file=ls_goods.bmd&index=15&palette=goods_stone"
        )
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))
        status, body = self.get("/api/template/house.png?id=57")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

    def test_palette_preview(self):
        status, body = self.get(
            "/api/palette?kind=goods&file=goods_stone.pcx&color=%23228844&strength=0.9"
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(len(data["original"]), 256)
        self.assertEqual(len(data["recolored"]), 256)


@unittest.skipUnless(
    GAME_DIR.is_dir() and (GAME_DIR / "mapper tools" / "cif2txt.exe").is_file(),
    "brak gry lub cif2txt",
)
class ServerCreatorEndpointsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="cnmx-srv-test-")
        self.root = Path(self._tmp.name)
        self.game = self.root / "game"
        self.backups = self.root / "backups"
        rels = [
            GOODTYPES_REL,
            Path("Data") / "text" / LANG / "strings" / "gameobjects" / "goods.ini",
            GOODGRAPHICS_REL,
            CNMX_GOODS_REL,
            GOODCATEGORIES_REL,
            LANDSCAPE_GOOD_MAP_REL,
            LANDSCAPETYPES_REL,
            RANDOMPALETTE_REL,
            HOUSES_REL,
            HOUSE_NAMES_REL,
            HOUSE_GFX_REL,
            JOBTYPES_REL,
            Path("mapper tools") / "cif2txt.exe",
        ]
        for rel in rels:
            src = GAME_DIR / rel
            if src.is_file():
                dst = self.game / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        # kopiujemy DLL jesli cif2txt lezy obok nich
        for dll in (GAME_DIR / "mapper tools").glob("*.dll"):
            shutil.copy2(dll, self.game / "mapper tools" / dll.name)

        Handler.state = AppState(self.game, LANG, backup_root=self.backups)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def post_json(self, path: str, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.loads(exc.read())

    def test_goods_preview_apply_and_validation_error(self):
        bad_status, bad_data = self.post_json(
            "/api/goods/preview",
            {"good_id": 127, "source_id": 66, "engine_name": "x", "display_name_sg": "X"},
        )
        self.assertEqual(bad_status, 400)
        self.assertFalse(bad_data["ok"])

        payload = {
            "good_id": 50,
            "source_id": 66,
            "engine_name": "resin",
            "display_name_sg": "Żywica",
            "palette": "good_stone",
            "landscapetype": 1,
            "production_input_goods": "5",
            "replace_name": True,
            "registry": {"enabled": True, "job": 56, "house": 57, "carry_type": 0, "carry_source": 0, "icon_fallback": 3},
        }
        st_prev, prev = self.post_json("/api/goods/preview", payload)
        self.assertEqual(st_prev, 200)
        self.assertEqual(prev["status"], "dry-run")
        self.assertFalse(self.backups.exists())

        st_app, app = self.post_json("/api/goods/apply", payload)
        self.assertEqual(st_app, 200)
        self.assertEqual(app["status"], "written")
        self.assertTrue(Path(app["backup_dir"]).is_dir())

    def test_houses_preview_and_apply(self):
        payload = {
            "house_id": 58,
            "source_id": 57,
            "debugname": "work test hut api",
            "display_name_sg": "Chata API",
            "workers": "56 1",
            "productions": "66",
            "stocks": "5 1 1\n66 15 0",
        }
        st_prev, prev = self.post_json("/api/houses/preview", payload)
        self.assertEqual(st_prev, 200)
        self.assertEqual(prev["status"], "dry-run")

        st_app, app = self.post_json("/api/houses/apply", payload)
        self.assertEqual(st_app, 200)
        self.assertEqual(app["status"], "written")
        self.assertTrue(Path(app["backup_dir"]).is_dir())


if __name__ == "__main__":
    unittest.main()
