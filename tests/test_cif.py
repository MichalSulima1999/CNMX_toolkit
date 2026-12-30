"""Testy obslugi `.cif` przez cif2txt (`core/cif.py`)."""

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

from core.cif import (  # noqa: E402
    CifEditor,
    CifError,
    decode_cif_bytes,
    encode_cif_bytes,
)
from core.inifile import IniError, IniFile  # noqa: E402
from core.safeio import apply_changes  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
GAME_DIR = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
CIF_FILES = [
    r"Data\logic\landscapetypes.cif",
    r"Data\engine2d\inis\goods\goodgraphics.cif",
    r"Data\text\pol\strings\gameobjects\goods.cif",
]


@unittest.skipUnless(GAME_DIR.is_dir(), f"brak katalogu gry: {GAME_DIR}")
class CifTest(unittest.TestCase):
    def test_roundtrip_unchanged_real_cifs_byte_identical(self):
        for rel in CIF_FILES:
            path = GAME_DIR / rel
            if not path.is_file():
                self.skipTest(f"brak pliku: {path}")
            editor = CifEditor(GAME_DIR, path)
            self.assertEqual(editor.build_bytes(), path.read_bytes(), rel)
            self.assertFalse(editor.ini.changed, rel)

    def test_edit_landscapetype_cif_roundtrip_polish_and_header(self):
        src = GAME_DIR / "Data" / "logic" / "landscapetypes.cif"
        if not src.is_file():
            self.skipTest(f"brak pliku: {src}")
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            copy = work / "landscapetypes.cif"
            shutil.copy2(src, copy)
            editor = CifEditor(GAME_DIR, copy)
            old_header = editor.ini.cif_header()
            sec = editor.ini.find_section("landscapetype", "type", "1")
            self.assertIsNotNone(sec)
            name_entry = editor.ini.find_entry(sec, "name")
            self.assertIsNotNone(name_entry)
            editor.ini.set_entry_value(name_entry.line, '"void żółć"')
            editor.ini.append_section(
                "landscapetype",
                [("type", "91"), ("name", '"test91"')],
                style="cif",
            )
            new_text = editor.to_text_bytes()
            self.assertEqual(
                editor.ini.cif_header()[1],
                editor.ini.cif_header()[2],
            )
            self.assertEqual(editor.ini.cif_header()[2], old_header[2] + 3)
            self.assertIn('"void żółć"'.encode("cp1250"), new_text)
            new_bytes = editor.build_bytes()
            self.assertNotEqual(new_bytes, copy.read_bytes())
            # wynik kodowania dekoduje sie z powrotem do tego samego tekstu
            out_txt = work / "out.cif"
            out_txt.write_bytes(new_bytes)
            decoded = decode_cif_bytes(GAME_DIR, out_txt)
            self.assertEqual(decoded, new_text)
            self.assertIn(b"%02%type 91\r\n", decoded)
            self.assertTrue(decoded.rstrip().endswith(b"<CULTURES_CIF_END> Don't modify this line!"))
            # zmiana + zapis transakcyjny z backupem
            change = editor.make_change()
            self.assertIn("void żółć", change.diff("landscapetypes.cif"))
            dry = apply_changes(
                [change],
                backup_root=work / "backups",
                base_dir=work,
                stamp="test",
                dry_run=True,
            )
            self.assertEqual(dry["status"], "dry-run")
            self.assertEqual(copy.read_bytes(), src.read_bytes())
            res = apply_changes(
                [change],
                backup_root=work / "backups",
                base_dir=work,
                stamp="test",
            )
            self.assertEqual(res["status"], "written")
            self.assertEqual(copy.read_bytes(), new_bytes)
            backup = Path(res["backup_dir"]) / "files" / "landscapetypes.cif"
            self.assertEqual(backup.read_bytes(), src.read_bytes())

    def test_tampered_header_is_fixed_on_build(self):
        src = GAME_DIR / "Data" / "logic" / "landscapetypes.cif"
        if not src.is_file():
            self.skipTest(f"brak pliku: {src}")
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "landscapetypes.cif"
            shutil.copy2(src, copy)
            editor = CifEditor(GAME_DIR, copy)
            actual = editor.ini.cif_header()[2]
            editor.ini.set_line_text(
                0,
                f"<CULTURES_CIF_BEGIN><03FD><{0:08X}> Don't modify this line!",
            )
            editor.to_text_bytes()
            self.assertEqual(editor.ini.cif_header()[1], actual)
            self.assertEqual(editor.build_bytes(), src.read_bytes())

    def test_missing_cif2txt_raises(self):
        src = GAME_DIR / "Data" / "logic" / "landscapetypes.cif"
        if not src.is_file():
            self.skipTest(f"brak pliku: {src}")
        with self.assertRaises(FileNotFoundError):
            CifEditor(GAME_DIR, src, cif2txt=GAME_DIR / "nie-ma-takiego-cif2txt.exe")

    def test_encode_invalid_text_raises_cif_error(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.txt"
            bad.write_bytes(b"to nie jest tekst cif\r\n")
            try:
                out = encode_cif_bytes(GAME_DIR, bad.read_bytes())
            except CifError:
                return
            # jesli cif2txt przyjmie smieciowy tekst, zweryfikujmy przynajmniej,
            # ze round-trip nie zgadza sie z wejsciem -> CifError
            self.fail(f"oczekiwano CifError, otrzymano {len(out)} B")

    def test_ini_header_helper_does_not_change_plain_ini(self):
        src = GAME_DIR / "Data" / "logic" / "goodtypes.ini"
        if not src.is_file():
            self.skipTest(f"brak pliku: {src}")
        ini = IniFile.from_path(src)
        with self.assertRaises(IniError):
            ini.update_cif_header_count()


if __name__ == "__main__":
    unittest.main()
