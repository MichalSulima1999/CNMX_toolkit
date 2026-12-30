"""Testy `core/sprite.py` + trybu `sprite` w kreatorach (na kopiach tymczasowych)."""

from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import bmd  # noqa: E402
from core.goods import (  # noqa: E402
    BOBS_DIR_REL,
    CNMX_GOODS_REL,
    GOODCATEGORIES_REL,
    GOODGRAPHICS_REL,
    GOODTYPES_REL,
    LANDSCAPE_GOOD_MAP_REL,
    LANDSCAPETYPES_REL,
    RANDOMPALETTE_REL,
    CreateGoodRequest,
    CustomGoodGraphicSpec,
    apply_create_good,
)
from core.graphics import (  # noqa: E402
    GOODS_PAL_DIR_REL,
    LANDSCAPES_CIF_REL,
    LANDSCAPES_PAL_DIR_REL,
    PALETTES_CIF_REL,
    extract_pcx_palette,
)
from core.houses import (  # noqa: E402
    HOUSE_GFX_REL,
    HOUSE_NAMES_REL,
    HOUSES_REL,
    JOBTYPES_REL,
    CreateHouseRequest,
    CustomHouseGraphicSpec,
    apply_create_house,
)
from core.inifile import IniFile  # noqa: E402
from core.sprite import build_sprite_assets, palette_to_pcx, quantize_rgba  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
LANG = CONFIG.get("lang", "pol")
CIF2TXT = REAL_GAME / "mapper tools" / "cif2txt.exe"
GOODS_NAMES_REL = Path("Data") / "text" / LANG / "strings" / "gameobjects" / "goods.ini"


def make_png_rgba(width: int, height: int, pixels: list[tuple[int, int, int, int] | None]) -> bytes:
    """Tworzy minimalny PNG RGBA (filtr 0) z listy pikseli (None = transparent)."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            px = pixels[y * width + x] if y * width + x < len(pixels) else None
            raw += bytes(px if px is not None else (0, 0, 0, 0))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def sample_png(seed: int = 0) -> bytes:
    colors = [(180, 40, 40, 255), (40, 160, 60, 255), (50, 80, 200, 255)]
    pixels: list[tuple[int, int, int, int] | None] = []
    for y in range(8):
        for x in range(8):
            if (x + y + seed) % 5 == 0:
                pixels.append(None)
            else:
                pixels.append(colors[(x // 3 + y // 3 + seed) % len(colors)])
    return make_png_rgba(8, 8, pixels)


@unittest.skipUnless(REAL_GAME.is_dir() and CIF2TXT.is_file(), "brak gry lub cif2txt")
class SpriteUnitTest(unittest.TestCase):
    def test_build_sprite_assets_and_bmd_roundtrip(self):
        template = (REAL_GAME / GOODS_PAL_DIR_REL / "goods_stone.pcx").read_bytes()
        assets = build_sprite_assets([sample_png(0), sample_png(1)], template_pcx=template)
        self.assertEqual(assets.frame_count, 2)
        pcx = palette_to_pcx(template, assets.palette)
        self.assertEqual(len(pcx), 901)
        pal = extract_pcx_palette(pcx)
        # kolory z PNG musza byc w palecie
        self.assertIn((180, 40, 40), pal)
        self.assertIn((40, 160, 60), pal)
        self.assertIn((50, 80, 200), pal)

        parsed = bmd.load_bmd(assets.bmd_bytes)
        self.assertEqual(parsed.frame_count, 2)
        self.assertEqual(parsed.frames[0].flags, bmd.FRAME_TYPE_COLOR)
        rgba = bmd.frame_to_rgba(parsed, 0, pal)
        self.assertEqual(len(rgba), 8)
        # piksel (1,1): (1+1)%5 !=0 -> kolor z palety
        px = rgba[1][1]
        self.assertIsNotNone(px)
        self.assertEqual(px[3], 255)
        # piksel (0,0): (0+0)%5==0 -> przezroczysty
        self.assertIsNone(rgba[0][0])

        shadow = bmd.load_bmd(assets.shadow_bmd_bytes)
        self.assertEqual(shadow.frames[0].flags, bmd.FRAME_TYPE_SHADOW)

    def test_quantize_many_colors(self):
        # > 255 unikalnych kolorow -> median cut do <= 255
        rgba = []
        for y in range(32):
            row = []
            for x in range(32):
                row.append(((x * 8) % 256, (y * 8) % 256, ((x + y) * 4) % 256, 255))
            rgba.append(row)
        palette, mapping = quantize_rgba(rgba)
        self.assertEqual(len(palette), 256)
        self.assertLessEqual(len(mapping), 255)
        self.assertGreater(len(mapping), 100)


@unittest.skipUnless(REAL_GAME.is_dir() and CIF2TXT.is_file(), "brak gry lub cif2txt")
class SpriteCreatorsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="cnmx-sprite-test-")
        self.root = Path(self._tmp.name)
        self.game = self.root / "game"
        self.backups = self.root / "backups"
        rels = [
            GOODTYPES_REL,
            GOODS_NAMES_REL,
            GOODGRAPHICS_REL,
            CNMX_GOODS_REL,
            GOODCATEGORIES_REL,
            LANDSCAPE_GOOD_MAP_REL,
            LANDSCAPETYPES_REL,
            LANDSCAPES_CIF_REL,
            PALETTES_CIF_REL,
            RANDOMPALETTE_REL,
            HOUSES_REL,
            HOUSE_NAMES_REL,
            HOUSE_GFX_REL,
            JOBTYPES_REL,
            GOODS_PAL_DIR_REL / "goods_stone.pcx",
            LANDSCAPES_PAL_DIR_REL / "haus01.pcx",
        ]
        for rel in rels:
            src = REAL_GAME / rel
            if src.is_file():
                dst = self.game / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        (self.game / BOBS_DIR_REL).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_good_sprite_mode_end_to_end(self):
        req = CreateGoodRequest(
            good_id=67,
            source_id=66,
            engine_name="orchid",
            display_name_sg="Orchidea",
            landscapetype=91,
            register_landscape_map=True,
            custom_graphic=CustomGoodGraphicSpec(
                mode="sprite",
                palette_name="goods_orchid",
                human_palette_name="good_orchid",
                carry_color="colors green",
                source_pcx="goods_stone.pcx",
                sprite_pngs=[sample_png(0), sample_png(1), sample_png(2)],
                create_landscape=True,
                pile_template="stone pile 01",
            ),
        )
        res = apply_create_good(
            self.game, req, lang=LANG, backup_root=self.backups, dry_run=False, cif2txt=CIF2TXT
        )
        self.assertEqual(res["status"], "written")
        bmd_path = self.game / BOBS_DIR_REL / "ls_goods_orchid.bmd"
        shadow_path = self.game / BOBS_DIR_REL / "ls_goods_orchid_s.bmd"
        self.assertTrue(bmd_path.is_file())
        self.assertTrue(shadow_path.is_file())
        parsed = bmd.load_bmd_file(bmd_path)
        self.assertEqual(parsed.frame_count, 3)
        self.assertEqual(parsed.frames[0].flags, bmd.FRAME_TYPE_COLOR)
        self.assertTrue(parsed.frames[0].width == 8 and parsed.frames[0].height == 8)
        shadow = bmd.load_bmd_file(shadow_path)
        self.assertEqual(shadow.frame_count, 3)
        self.assertEqual(shadow.frames[0].flags, bmd.FRAME_TYPE_SHADOW)

        # paleta z PNG zarejestrowana
        pal = extract_pcx_palette(
            (self.game / GOODS_PAL_DIR_REL / "goods_orchid.pcx").read_bytes()
        )
        self.assertIn((180, 40, 40), pal)

        # landscapes.cif: GfxBobLibs wskazuje nowe pliki, GfxFrames 1..5 -> 0..2 (min)
        ls_txt = bmd_decode_cif(self.game / LANDSCAPES_CIF_REL)
        self.assertIn('GfxBobLibs "data\\engine2d\\bin\\bobs\\ls_goods_orchid.bmd" '
                      '"data\\engine2d\\bin\\bobs\\ls_goods_orchid_s.bmd"', ls_txt)
        self.assertIn('GfxPalette "goods_orchid"', ls_txt)
        for val, fidx in ((1, 0), (2, 1), (3, 2), (4, 2), (5, 2)):
            self.assertIn(f"GfxFrames {val} {fidx}", ls_txt)
        self.assertIn('%02%EditName "orchid pile 01"', ls_txt)
        self.assertIn('%02%transition 3 91 2 -1 67', bmd_decode_cif(self.game / LANDSCAPETYPES_REL))

    def test_house_sprite_mode_end_to_end(self):
        req = CreateHouseRequest(
            house_id=58,
            source_id=57,
            debugname="work orchid hut",
            display_name_sg="Chata orchidei",
            custom_graphic=CustomHouseGraphicSpec(
                mode="sprite",
                palette_name="house_orchid",
                source_pcx="haus01.pcx",
                sprite_pngs=[sample_png(3)],
            ),
        )
        res = apply_create_house(
            self.game, req, backup_root=self.backups, dry_run=False, cif2txt=CIF2TXT
        )
        self.assertEqual(res["status"], "written")
        self.assertTrue((self.game / BOBS_DIR_REL / "ls_house_orchid.bmd").is_file())
        self.assertTrue((self.game / BOBS_DIR_REL / "ls_house_orchid_s.bmd").is_file())
        self.assertTrue(any("EKSPERYMENTALNY" in w for w in res["warnings"]))

        gfx_ini = IniFile.from_path(self.game / HOUSE_GFX_REL)
        sec = gfx_ini.find_section("GfxHouse", "LogicType", "0 58")
        self.assertIsNotNone(sec)
        assert sec is not None
        self.assertEqual(
            gfx_ini.find_entry(sec, "GfxBobLibs").value,
            '"data\\engine2d\\bin\\bobs\\ls_house_orchid.bmd" '
            '"data\\engine2d\\bin\\bobs\\ls_house_orchid_s.bmd"',
        )
        self.assertEqual(gfx_ini.find_entry(sec, "GfxBobId").value, "0 0")
        self.assertEqual(gfx_ini.find_entry(sec, "GfxPalette").value, '"house_orchid"')
        layers = gfx_ini.find_entries(sec, "GfxBobConstructionLayer")
        self.assertTrue(layers)
        for layer in layers:
            self.assertIn(" 0 -1 ", layer.value)
        self.assertIsNone(gfx_ini.find_entry(sec, "Gfxdoorbobid"))
        pal = extract_pcx_palette(
            (self.game / LANDSCAPES_PAL_DIR_REL / "house_orchid.pcx").read_bytes()
        )
        self.assertIn((180, 40, 40), pal)


def bmd_decode_cif(path: Path) -> str:
    from core.cif import decode_cif_bytes

    return decode_cif_bytes(REAL_GAME, path, cif2txt=CIF2TXT).decode("cp1250")


if __name__ == "__main__":
    unittest.main()
