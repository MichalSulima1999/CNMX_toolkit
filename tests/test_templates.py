"""Testy szablonow PNG (`core/templates.py`) na prawdziwych danych gry (tylko odczyt)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import bmd, templates  # noqa: E402

REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or r"G:\Games\CnMod 1.2")
HAS_BOBS = (REAL_GAME / "Data" / "engine2d" / "bin" / "bobs" / "ls_goods.bmd").is_file()


@unittest.skipUnless(HAS_BOBS, "brak plikow .bmd")
class TemplateTest(unittest.TestCase):
    def test_pile_templates(self):
        piles = templates.list_pile_templates(REAL_GAME)
        self.assertEqual(len(piles), 5)
        self.assertEqual([p["frame"] for p in piles], [15, 16, 17, 18, 19])
        png = templates.render_frame_png(REAL_GAME, "ls_goods.bmd", 15, "goods_stone")
        self.assertTrue(png.startswith(b"\x89PNG"))
        w, h, rgba = bmd.read_png(png)
        self.assertEqual((w, h), (19, 20))
        opaque = [px for row in rgba for px in row if px[3] > 0]
        self.assertGreater(len(opaque), 200)

    def test_house_template_smolarz(self):
        spec = templates.house_template_spec(REAL_GAME, 57)
        self.assertEqual(spec["file"], "ls_houses_viking2.bmd")
        self.assertEqual(spec["frame"], 10)
        self.assertEqual(spec["palette"], "house01")
        png = templates.render_house_template_png(REAL_GAME, 57)
        w, h, rgba = bmd.read_png(png)
        self.assertEqual((w, h), (239, 211))
        opaque = sum(1 for row in rgba for px in row if px[3] > 0)
        self.assertGreater(opaque, 10000)

    def test_palette_by_name(self):
        pal = templates.load_palette_by_name(REAL_GAME, "goods_stone")
        self.assertEqual(len(pal), 256)
        self.assertEqual(pal[0], (12, 12, 12))

    def test_bob_library_path_safety(self):
        for bad in ("..\\ls_goods.bmd", "sub/ls_goods.bmd", "", "nope.bmd"):
            with self.assertRaises(FileNotFoundError):
                templates.resolve_bob_library(REAL_GAME, bad)


if __name__ == "__main__":
    unittest.main()
