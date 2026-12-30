"""Testy dekodera/kodera `.bmd` na prawdziwych plikach gry (tylko odczyt)."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import bmd  # noqa: E402
from core.graphics import GOODS_PAL_DIR_REL, extract_pcx_palette  # noqa: E402

BOBS_REL = Path("Data") / "engine2d" / "bin" / "bobs"
REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or r"G:\Games\CnMod 1.2")


@unittest.skipUnless((REAL_GAME / BOBS_REL / "ls_goods.bmd").is_file(), "brak plikow .bmd")
class BmdRealFilesTest(unittest.TestCase):
    def test_parse_goods_bmd(self):
        f = bmd.load_bmd_file(REAL_GAME / BOBS_REL / "ls_goods.bmd")
        self.assertEqual(f.frame_count, 155)
        self.assertEqual(len(f.frames), 155)
        self.assertEqual(len(f.pixel_data), f.header[2])
        self.assertEqual(len(f.row_offsets), f.header[3])
        self.assertTrue(all(fr.flags == bmd.FRAME_TYPE_COLOR for fr in f.frames))

        # Kształt sterty kamienia (klatka 15) — wszystkie piksele w zakresie palety.
        rows = bmd.decode_frame(f, 15)
        self.assertEqual(len(rows), f.frames[15].height)
        decoded_px = 0
        for row in rows:
            if row is None:
                continue
            for px in row.pixels:
                if px is not None:
                    idx, mask = px
                    self.assertLess(idx, 256)
                    decoded_px += 1
        self.assertGreater(decoded_px, 200)

    def test_render_palette_stone_pile(self):
        f = bmd.load_bmd_file(REAL_GAME / BOBS_REL / "ls_goods.bmd")
        pal_path = REAL_GAME / GOODS_PAL_DIR_REL / "goods_stone.pcx"
        palette = extract_pcx_palette(pal_path.read_bytes())
        rgba = bmd.frame_to_rgba(f, 15, palette)
        self.assertEqual(len(rgba), f.frames[15].height)
        opaque = [px for row in rgba for px in row if px is not None]
        self.assertGreater(len(opaque), 200)
        # Monochromatyczna rampa kamienia: piksele szare/lekko cieple.
        for r, g, b, a in opaque[:50]:
            self.assertLessEqual(abs(r - g), 40)
            self.assertEqual(a, 255)

    def test_parse_shadow_bmd(self):
        f = bmd.load_bmd_file(REAL_GAME / BOBS_REL / "ls_goods_s.bmd")
        self.assertEqual(f.frame_count, 155)
        self.assertTrue(all(fr.flags == bmd.FRAME_TYPE_SHADOW for fr in f.frames))
        rows = bmd.decode_frame(f, 0)
        # typ 2: RLE samych dlugosci (bez bajtow pikseli)
        non_empty = [r for r in rows if r is not None]
        self.assertTrue(non_empty)
        self.assertTrue(all(v == 0 for row in non_empty for v in row.pixels if v is not None))

    def test_parse_house_vehicles_bmd(self):
        f = bmd.load_bmd_file(REAL_GAME / BOBS_REL / "ls_houses_vehicles.bmd")
        self.assertEqual(f.frame_count, 6)
        self.assertEqual(len(f.frames), 6)
        self.assertEqual(f.frames[0].flags, bmd.FRAME_TYPE_COLOR)


class BmdRoundTripTest(unittest.TestCase):
    def test_build_and_reparse_color_frames(self):
        frames = [
            [
                [None, (10, 255), (11, 255), None],
                [(12, 255), (13, 0x80), None, None],
            ],
            [[(20, 255), (20, 255), (20, 255)]],
        ]
        built = bmd.build_bmd_from_frames(frames, frame_type=bmd.FRAME_TYPE_COLOR)
        parsed = bmd.load_bmd(built.data)
        self.assertEqual(parsed.frame_count, 2)
        self.assertEqual(parsed.frames[0].width, 4)
        self.assertEqual(parsed.frames[0].height, 2)
        self.assertEqual(parsed.frames[1].width, 3)
        self.assertEqual(parsed.frames[1].height, 1)

        decoded0 = bmd.frame_to_rgba(parsed, 0)
        self.assertIsNone(decoded0[0][0])
        self.assertEqual(decoded0[0][1], (10, 10, 10, 255))
        self.assertEqual(decoded0[1][0], (12, 12, 12, 255))
        # maska 0x80 != 0 => widoczny (a=255); maska 0 => przezroczysty
        self.assertEqual(decoded0[1][1][3], 255)
        frames_mask = [[[(5, 0)]]]
        parsed2 = bmd.load_bmd(bmd.build_bmd_from_frames(frames_mask).data)
        self.assertEqual(bmd.frame_to_rgba(parsed2, 0)[0][0][3], 0)

    def test_build_shadow_bmd(self):
        mask = [[[1, 1, 1, None], [None, 1, 1, 1]]]
        built = bmd.build_bmd_from_frames(mask, frame_type=bmd.FRAME_TYPE_SHADOW)
        parsed = bmd.load_bmd(built.data)
        self.assertEqual(parsed.frame_count, 1)
        self.assertEqual(parsed.frames[0].flags, bmd.FRAME_TYPE_SHADOW)
        rows = bmd.decode_frame(parsed, 0)
        self.assertEqual(rows[0].pixels, [0, 0, 0, None])
        self.assertEqual(rows[1].pixels, [None, 0, 0, 0])

    def test_png_roundtrip(self):
        rgba = [[(255, 0, 0, 255), None], [(0, 128, 64, 200), (1, 2, 3, 0)]]
        with tempfile.TemporaryDirectory(prefix="cnmx-bmd-") as td:
            p = Path(td) / "test.png"
            bmd.write_png(p, rgba)
            w, h, rows = bmd.read_png(p.read_bytes())
        self.assertEqual((w, h), (2, 2))
        self.assertEqual(rows[0][0], (255, 0, 0, 255))
        self.assertEqual(rows[0][1][3], 0)
        self.assertEqual(rows[1][0], (0, 128, 64, 200))
        self.assertEqual(rows[1][1], (1, 2, 3, 0))


if __name__ == "__main__":
    unittest.main()
