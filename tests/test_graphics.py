"""Testy modulu `core/graphics.py`, nowych plikow w `safeio` i palet w kreatorach."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.cif import decode_cif_bytes  # noqa: E402
from core.goods import (  # noqa: E402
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
    GraphicsError,
    extract_pcx_palette,
    recolor_pcx_bytes,
    validate_pcx_bytes,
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
from core.safeio import Change, ConflictError, WriteError, apply_changes  # noqa: E402
import core.safeio as safeio_mod  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
LANG = CONFIG.get("lang", "pol")
CIF2TXT = REAL_GAME / "mapper tools" / "cif2txt.exe"
GOODS_NAMES_REL = Path("Data") / "text" / LANG / "strings" / "gameobjects" / "goods.ini"


@unittest.skipUnless(REAL_GAME.is_dir() and CIF2TXT.is_file(), "brak gry lub cif2txt")
class GraphicsAndCustomPalettesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="cnmx-gfx-test-")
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

    def tearDown(self):
        self._tmp.cleanup()

    def test_validate_and_recolor_pcx(self):
        stone_bytes = (self.game / GOODS_PAL_DIR_REL / "goods_stone.pcx").read_bytes()
        valid = validate_pcx_bytes(stone_bytes)
        self.assertEqual(len(valid), 901)

        recolored = recolor_pcx_bytes(stone_bytes, "#108030", strength=0.9, brightness=1.0)
        self.assertEqual(len(recolored), 901)
        self.assertEqual(recolored[:132], stone_bytes[:132])
        orig_pal = extract_pcx_palette(stone_bytes)
        new_pal = extract_pcx_palette(recolored)
        # Indeks 0 (klucz przezroczystosci) zostaje bez zmian.
        self.assertEqual(new_pal[0], orig_pal[0])
        # Jasny wpis 1 powinien stac sie wyraznie zielonkawy.
        self.assertGreater(new_pal[1][1], new_pal[1][0])
        self.assertGreater(new_pal[1][1], new_pal[1][2])

        bad_marker = stone_bytes[:-769] + b"\x00" + stone_bytes[-768:]
        for bad in (b"short", b"\x00" * 901, bad_marker):
            with self.assertRaises(GraphicsError):
                validate_pcx_bytes(bad)

    def test_safeio_new_file_conflict_and_rollback(self):
        new_path = self.game / "Data" / "test_new.bin"
        chg = Change.new_file(new_path, b"\x01\x02\x03")
        prev = apply_changes([chg], dry_run=True, base_dir=self.game)
        self.assertEqual(prev["status"], "dry-run")
        self.assertFalse(new_path.exists())

        res = apply_changes([chg], backup_root=self.backups, base_dir=self.game, dry_run=False)
        self.assertEqual(res["status"], "written")
        self.assertEqual(new_path.read_bytes(), b"\x01\x02\x03")
        manifest = json.loads((Path(res["backup_dir"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["files"][0].get("is_new"))

        # Drugi zapis tego samego new_file musi zglosic ConflictError.
        with self.assertRaises(ConflictError):
            apply_changes([chg], backup_root=self.backups, base_dir=self.game, dry_run=False)

        # Rollback powinien usunac nowo utworzony plik jesli drugi replace padnie.
        first_new = self.game / "Data" / "first_new.bin"
        existing = self.game / "Data" / "existing.bin"
        existing.write_bytes(b"old")
        orig_replace = safeio_mod._replace_file
        calls = {"n": 0}

        def boom(src: Path, dst: Path):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("symulowany blad podmiany")
            orig_replace(src, dst)

        safeio_mod._replace_file = boom
        try:
            with self.assertRaises(WriteError):
                apply_changes(
                    [
                        Change.new_file(first_new, b"abc"),
                        Change(existing, b"old", b"new"),
                    ],
                    backup_root=self.backups,
                    base_dir=self.game,
                )
        finally:
            safeio_mod._replace_file = orig_replace
        self.assertFalse(first_new.exists())
        self.assertEqual(existing.read_bytes(), b"old")

    def test_create_good_with_recolored_palette_and_pile(self):
        req = CreateGoodRequest(
            good_id=67,
            source_id=66,
            engine_name="emerald",
            display_name_sg="Szmaragd",
            display_name_pl="Szmaragdy",
            landscapetype=91,
            register_landscape_map=True,
            custom_graphic=CustomGoodGraphicSpec(
                mode="recolor",
                carry_color="colors green",
                source_pcx="goods_stone.pcx",
                hex_color="#149448",
                strength=0.9,
                brightness=1.0,
                create_landscape=True,
                pile_template="stone pile 01",
            ),
        )
        res = apply_create_good(
            self.game, req, lang=LANG, backup_root=self.backups, dry_run=False, cif2txt=CIF2TXT
        )
        self.assertEqual(res["status"], "written")
        new_pcx = self.game / GOODS_PAL_DIR_REL / "goods_emerald.pcx"
        self.assertTrue(new_pcx.is_file())
        self.assertEqual(len(validate_pcx_bytes(new_pcx.read_bytes())), 901)

        pal_txt = decode_cif_bytes(self.game, self.game / PALETTES_CIF_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%editname "goods_emerald"', pal_txt)

        rp_txt = decode_cif_bytes(self.game, self.game / RANDOMPALETTE_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%Name "good_emerald"', rp_txt)
        self.assertIn('%02%Patch 14 "colors green" 10', rp_txt)

        gg_txt = decode_cif_bytes(self.game, self.game / GOODGRAPHICS_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%logicgood 67', gg_txt)
        self.assertIn('%02%graphicshumanrandompalette "good_emerald"', gg_txt)

        lt_txt = decode_cif_bytes(self.game, self.game / LANDSCAPETYPES_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%transition 3 91 2 -1 67', lt_txt)

        ls_txt = decode_cif_bytes(self.game, self.game / LANDSCAPES_CIF_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%EditName "emerald pile 01"', ls_txt)
        self.assertIn('%02%GfxPalette "goods_emerald"', ls_txt)
        self.assertIn('%02%LogicType 91', ls_txt)

        lgm_txt = (self.game / LANDSCAPE_GOOD_MAP_REL).read_bytes().decode("cp1250")
        self.assertIn("91 = 67", lgm_txt)

    def test_create_house_with_uploaded_pcx(self):
        src_haus = (self.game / LANDSCAPES_PAL_DIR_REL / "haus01.pcx").read_bytes()
        req = CreateHouseRequest(
            house_id=58,
            source_id=57,
            debugname="work emerald hut",
            display_name_sg="Chata szmaragdow",
            custom_graphic=CustomHouseGraphicSpec(
                mode="upload",
                palette_name="house_emerald",
                pcx_bytes=src_haus,
            ),
        )
        res = apply_create_house(
            self.game, req, backup_root=self.backups, dry_run=False, cif2txt=CIF2TXT
        )
        self.assertEqual(res["status"], "written")
        self.assertTrue((self.game / LANDSCAPES_PAL_DIR_REL / "house_emerald.pcx").is_file())
        pal_txt = decode_cif_bytes(self.game, self.game / PALETTES_CIF_REL, cif2txt=CIF2TXT).decode("cp1250")
        self.assertIn('%02%editname "house_emerald"', pal_txt)
        gfx_ini = IniFile.from_path(self.game / HOUSE_GFX_REL)
        gsec = gfx_ini.find_section("GfxHouse", "LogicType", "0 58")
        self.assertIsNotNone(gsec)
        assert gsec is not None
        self.assertEqual(gfx_ini.find_entry(gsec, "GfxPalette").value, '"house_emerald"')


if __name__ == "__main__":
    unittest.main()
