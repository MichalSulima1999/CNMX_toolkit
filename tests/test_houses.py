"""Testy kreatora budynkow (`core/houses.py`) na tymczasowej kopii plikow gry."""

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

from core.goods import GOODTYPES_REL, ValidationError  # noqa: E402
from core.houses import (  # noqa: E402
    HOUSE_GFX_REL,
    HOUSE_NAMES_REL,
    HOUSES_REL,
    JOBTYPES_REL,
    CreateHouseRequest,
    apply_create_house,
    plan_create_house,
)
from core.inifile import IniFile  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
REAL_GAME = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])


def _copy_house_fixture(dst: Path) -> None:
    for rel in (HOUSES_REL, HOUSE_NAMES_REL, HOUSE_GFX_REL, GOODTYPES_REL, JOBTYPES_REL):
        src = REAL_GAME / rel
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)


@unittest.skipUnless(REAL_GAME.is_dir(), "brak instalacji gry")
class HousesCreatorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="cnmx-houses-test-")
        self.root = Path(self._tmp.name)
        self.game = self.root / "game"
        self.backups = self.root / "backups"
        _copy_house_fixture(self.game)

    def tearDown(self):
        self._tmp.cleanup()

    def test_dry_run_and_apply_house_58(self):
        orig_h = (self.game / HOUSES_REL).read_bytes()
        orig_n = (self.game / HOUSE_NAMES_REL).read_bytes()
        orig_g = (self.game / HOUSE_GFX_REL).read_bytes()

        req = CreateHouseRequest(
            house_id=58,
            source_id=57,
            debugname="work test hut 58",
            display_name_sg="Chata próbna",
            display_name_pl="Chaty próbne",
            workers=[(56, 1)],
            productions=[66],
            stocks=[(5, 2, 1), (66, 20, 0)],
        )

        preview = apply_create_house(self.game, req, dry_run=True)
        self.assertEqual(preview["status"], "dry-run")
        self.assertFalse(self.backups.exists())
        self.assertEqual((self.game / HOUSES_REL).read_bytes(), orig_h)
        self.assertEqual((self.game / HOUSE_NAMES_REL).read_bytes(), orig_n)
        self.assertEqual((self.game / HOUSE_GFX_REL).read_bytes(), orig_g)
        self.assertTrue(any("tribetypes.ini" in w for w in preview["warnings"]))

        res = apply_create_house(
            self.game, req, backup_root=self.backups, dry_run=False
        )
        self.assertEqual(res["status"], "written")
        manifest = json.loads((Path(res["backup_dir"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["files"]), 3)

        new_h = (self.game / HOUSES_REL).read_bytes()
        self.assertTrue(new_h.startswith(orig_h))
        hi = IniFile.from_bytes(new_h)
        sec = hi.find_section("logichousetype", "logictype", 58)
        self.assertIsNotNone(sec)
        assert sec is not None
        self.assertEqual(hi.find_entry(sec, "debugname").value, '"work test hut 58"')
        self.assertEqual([e.value for e in hi.find_entries(sec, "logicworker")], ["56 1"])
        self.assertEqual([e.value for e in hi.find_entries(sec, "logicproduction")], ["66"])
        self.assertEqual(
            [e.value for e in hi.find_entries(sec, "logicstock")],
            ["5 2 1", "66 20 0"],
        )

        new_n = (self.game / HOUSE_NAMES_REL).read_bytes()
        self.assertTrue(new_n.startswith(orig_n))
        txt_n = new_n.decode("cp1250")
        self.assertIn('stringn 58 "Chata próbna"\r\nstring "Chaty próbne"', txt_n)

        new_g = (self.game / HOUSE_GFX_REL).read_bytes()
        self.assertTrue(new_g.startswith(orig_g))
        gi = IniFile.from_bytes(new_g)
        gsec = gi.find_section("GfxHouse", "LogicType", "0 58")
        self.assertIsNotNone(gsec)
        assert gsec is not None
        self.assertEqual(gi.find_entry(gsec, "EditName").value, '"Chata próbna"')

    def test_validation_rejects_bad_inputs(self):
        cases = [
            (
                "id 127",
                CreateHouseRequest(house_id=127, source_id=57, debugname="u", display_name_sg="U"),
            ),
            (
                "zajete id",
                CreateHouseRequest(house_id=57, source_id=56, debugname="u", display_name_sg="U"),
            ),
            (
                "dup debugname",
                CreateHouseRequest(
                    house_id=58, source_id=57, debugname="work charcoal burner", display_name_sg="U"
                ),
            ),
            (
                "dup EditName",
                CreateHouseRequest(
                    house_id=58, source_id=57, debugname="u", display_name_sg="Chata smolarza"
                ),
            ),
            (
                "wielopoziomowy",
                CreateHouseRequest(house_id=58, source_id=31, debugname="u", display_name_sg="U"),
            ),
            (
                "zly zawod",
                CreateHouseRequest(
                    house_id=58, source_id=57, debugname="u", display_name_sg="U", workers=[(999, 1)]
                ),
            ),
            (
                "zle dobro",
                CreateHouseRequest(
                    house_id=58, source_id=57, debugname="u", display_name_sg="U", productions=[125]
                ),
            ),
        ]
        for label, req in cases:
            with self.subTest(label=label):
                with self.assertRaises(ValidationError):
                    plan_create_house(self.game, req)


if __name__ == "__main__":
    unittest.main()
