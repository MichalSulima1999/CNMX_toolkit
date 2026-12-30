"""Testy kreatora dobr (`core/goods.py`) na tymczasowej kopii plikow gry."""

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
    MAX_MODDED_GOODS,
    RANDOMPALETTE_REL,
    CreateGoodRequest,
    ModdedGoodRegistrySpec,
    ValidationError,
    apply_create_good,
    list_modded_goods_registry,
    plan_create_good,
)
from core.inifile import IniFile  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
LANG = CONFIG.get("lang", "pol")
CIF2TXT = REAL_GAME / "mapper tools" / "cif2txt.exe"
GOODS_NAMES_REL = Path("Data") / "text" / LANG / "strings" / "gameobjects" / "goods.ini"


def _copy_good_fixture(dst: Path) -> None:
    rels = [
        GOODTYPES_REL,
        GOODS_NAMES_REL,
        GOODGRAPHICS_REL,
        CNMX_GOODS_REL,
        GOODCATEGORIES_REL,
        LANDSCAPE_GOOD_MAP_REL,
        LANDSCAPETYPES_REL,
        RANDOMPALETTE_REL,
    ]
    for rel in rels:
        src = REAL_GAME / rel
        if src.is_file():
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)


@unittest.skipUnless(REAL_GAME.is_dir() and CIF2TXT.is_file(), "brak instalacji gry lub cif2txt")
class GoodsCreatorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="cnmx-goods-test-")
        self.root = Path(self._tmp.name)
        self.game = self.root / "game"
        self.backups = self.root / "backups"
        _copy_good_fixture(self.game)

    def tearDown(self):
        self._tmp.cleanup()

    def test_dry_run_and_apply_good_50(self):
        orig_gt = (self.game / GOODTYPES_REL).read_bytes()
        orig_names = (self.game / GOODS_NAMES_REL).read_bytes()
        orig_gg = (self.game / GOODGRAPHICS_REL).read_bytes()

        req = CreateGoodRequest(
            good_id=50,
            source_id=66,
            engine_name="resin",
            display_name_sg="Żywica",
            display_name_pl="Żywice",
            palette="good_stone",
            landscapetype=1,
            is_input=1,
            is_house=1,
            is_map=0,
            production_input_goods=[5],
            atomic_for_production=46,
            clear_harvest_fields=True,
            category=3,
            replace_name=True,
            registry=ModdedGoodRegistrySpec(
                job=56,
                house=57,
                carry_type=21,
                carry_source=20,
                icon_fallback=3,
            ),
        )

        # Dry-run: nie zmienia plikow ani nie tworzy backupow
        preview = apply_create_good(
            self.game, req, lang=LANG, dry_run=True, cif2txt=CIF2TXT
        )
        self.assertEqual(preview["status"], "dry-run")
        self.assertIsNone(preview["backup_dir"])
        self.assertFalse(self.backups.exists())
        self.assertEqual((self.game / GOODTYPES_REL).read_bytes(), orig_gt)
        self.assertEqual((self.game / GOODS_NAMES_REL).read_bytes(), orig_names)
        self.assertEqual((self.game / GOODGRAPHICS_REL).read_bytes(), orig_gg)
        diffs = "\n".join(c["diff"] for c in preview["changes"])
        self.assertIn("type 50", diffs)
        self.assertIn('stringn 50 "Żywica"', diffs)
        self.assertIn('%02%logicgood 50', diffs)
        self.assertIn("50 = 3", diffs)

        # Zapis z backupem
        written = apply_create_good(
            self.game,
            req,
            lang=LANG,
            backup_root=self.backups,
            dry_run=False,
            cif2txt=CIF2TXT,
        )
        self.assertEqual(written["status"], "written")
        backup_dir = Path(written["backup_dir"])
        self.assertTrue((backup_dir / "manifest.json").is_file())
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["files"]), 5)

        # goodtypes.ini: prefiks bajt w bajt, brak pol harvestu, brak BOM/U+FFFD
        new_gt = (self.game / GOODTYPES_REL).read_bytes()
        self.assertTrue(new_gt.startswith(orig_gt))
        self.assertNotIn(b"\xef\xbf\xbd", new_gt)
        gt_ini = IniFile.from_bytes(new_gt)
        sec50 = gt_ini.find_section("goodtype", "type", 50)
        self.assertIsNotNone(sec50)
        assert sec50 is not None
        self.assertEqual(gt_ini.find_entry(sec50, "name").value, '"resin"')
        self.assertEqual(gt_ini.find_entry(sec50, "landscapetype").value, "1")
        self.assertIsNone(gt_ini.find_entry(sec50, "landscapeToHarvest"))
        self.assertEqual(gt_ini.find_entry(sec50, "productionInputGoods").value, "5")

        # goods.ini: nadpisanie istniejacego stringn 50 (bez zmiany liczby linii)
        orig_hdr = IniFile.from_bytes(orig_names).cif_header()
        new_names_ini = IniFile.from_path(self.game / GOODS_NAMES_REL)
        new_hdr = new_names_ini.cif_header()
        self.assertEqual(new_hdr[1], orig_hdr[1])
        self.assertEqual(new_hdr[1], new_hdr[2])
        txt_names = new_names_ini.to_text()
        self.assertIn('stringn 50 "Żywica"\r\nstring "Żywice"\r\n', txt_names)

        # goodgraphics.cif: round-trip + nowy blok na koncu
        gg_txt = decode_cif_bytes(
            self.game, self.game / GOODGRAPHICS_REL, cif2txt=CIF2TXT
        ).decode("cp1250")
        gg_ini = IniFile.from_bytes(gg_txt.encode("cp1250"))
        self.assertEqual(gg_ini.cif_header()[1], gg_ini.cif_header()[2])
        sec_gg = gg_ini.find_section("goodgraphics", "logicgood", 50)
        self.assertIsNotNone(sec_gg)
        assert sec_gg is not None
        self.assertEqual(
            gg_ini.find_entry(sec_gg, "graphicshumanrandompalette").value, '"good_stone"'
        )

        # cnmx_goods.ini + goodcategories.ini
        reg_rows = list_modded_goods_registry(self.game)
        self.assertTrue(any(r.get("good") == 50 and r.get("carry_type") == 21 for r in reg_rows))
        cat_txt = (self.game / GOODCATEGORIES_REL).read_bytes().decode("cp1250")
        self.assertIn("\r\n50 = 3\r\n", cat_txt)

    def test_good_above_66_with_unique_landscapetype_and_map(self):
        orig_hdr = IniFile.from_path(self.game / GOODS_NAMES_REL).cif_header()
        req = CreateGoodRequest(
            good_id=67,
            source_id=66,
            engine_name="tar",
            display_name_sg="Smoła",
            landscapetype=91,
            register_landscape_map=True,
        )
        plan = plan_create_good(self.game, req, lang=LANG, cif2txt=CIF2TXT)
        self.assertTrue(any("Phase 2" in w for w in plan.warnings))
        self.assertTrue(any("landscapetype=91" in w for w in plan.warnings))

        res = apply_create_good(
            self.game, req, lang=LANG, backup_root=self.backups, dry_run=False, cif2txt=CIF2TXT
        )
        self.assertEqual(res["status"], "written")
        new_names_ini = IniFile.from_path(self.game / GOODS_NAMES_REL)
        self.assertEqual(new_names_ini.cif_header()[1], orig_hdr[1] + 2)
        self.assertEqual(new_names_ini.cif_header()[1], new_names_ini.cif_header()[2])
        self.assertIn(
            'stringn 67 "Smoła"\r\nstring "Smoła"\r\n<CULTURES_CIF_END>',
            new_names_ini.to_text(),
        )
        lgm_txt = (self.game / LANDSCAPE_GOOD_MAP_REL).read_bytes().decode("cp1250")
        self.assertIn("91 = 67", lgm_txt)

    def test_validation_rejects_bad_inputs(self):
        cases = [
            ("id 0", dict(good_id=0, source_id=66, engine_name="x", display_name_sg="X")),
            ("id 127", dict(good_id=127, source_id=66, engine_name="x", display_name_sg="X")),
            ("zajete", dict(good_id=66, source_id=5, engine_name="x", display_name_sg="X")),
            ("dup src", dict(good_id=50, source_id=27, engine_name="x", display_name_sg="X")),
            (
                "void >66",
                dict(good_id=67, source_id=66, engine_name="x", display_name_sg="X", landscapetype=1),
            ),
            (
                "kat 0",
                dict(good_id=50, source_id=66, engine_name="x", display_name_sg="X", category=0),
            ),
            (
                "carry asym",
                dict(
                    good_id=50,
                    source_id=66,
                    engine_name="x",
                    display_name_sg="X",
                    registry=ModdedGoodRegistrySpec(carry_type=21, carry_source=0),
                ),
            ),
            (
                "cudzyslow",
                dict(good_id=50, source_id=66, engine_name='a"b', display_name_sg="X"),
            ),
            (
                "spoza cp1250",
                dict(good_id=50, source_id=66, engine_name="x", display_name_sg="Test \u2603"),
            ),
            (
                "istniejace stringn bez replace_name",
                dict(good_id=50, source_id=66, engine_name="x", display_name_sg="X"),
            ),
        ]
        for label, kwargs in cases:
            with self.subTest(label=label):
                with self.assertRaises(ValidationError):
                    plan_create_good(
                        self.game, CreateGoodRequest(**kwargs), lang=LANG, cif2txt=CIF2TXT
                    )

    def test_validation_rejects_full_cnmx_registry(self):
        path = self.game / CNMX_GOODS_REL
        ini = IniFile.from_path(path)
        for gid in range(1, MAX_MODDED_GOODS):
            ini.append_section("modded_good", [("good", str(gid))], style="ini")
        path.write_bytes(ini.to_bytes())

        req = CreateGoodRequest(
            good_id=50,
            source_id=66,
            engine_name="x",
            display_name_sg="X",
            registry=ModdedGoodRegistrySpec(job=0, house=0),
        )
        with self.assertRaises(ValidationError) as ctx:
            plan_create_good(self.game, req, lang=LANG, cif2txt=CIF2TXT)
        self.assertTrue(any("limit 32" in e for e in ctx.exception.errors))


if __name__ == "__main__":
    unittest.main()
