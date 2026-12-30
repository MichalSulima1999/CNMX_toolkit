"""Testy edytora linii (`core/inifile.py`) na prawdziwych danych i syntetycznych."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.inifile import IniError, IniFile  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
GAME_DIR = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])


def _synthetic_cif(content_lines: list[str], declared: int | None = None) -> bytes:
    count = len(content_lines) if declared is None else declared
    lines = [
        f"<CULTURES_CIF_BEGIN><03FD><{count:08X}> Don't modify this line!",
        *content_lines,
        "<CULTURES_CIF_END> Don't modify this line!",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("cp1250")


class IniFileSyntheticTest(unittest.TestCase):
    def test_header_count_update_and_append_before_footer(self):
        raw = _synthetic_cif(
            ["%01%landscapetype", "%02%type 1", "%02%name \"void\""]
        )
        ini = IniFile.from_bytes(raw)
        self.assertEqual(ini.cif_header(), (0, 3, 3))
        sec = ini.find_section("landscapetype", "type", "1")
        self.assertIsNotNone(sec)
        ini.append_section(
            "landscapetype",
            [("type", "2"), ("name", '"las"')],
            style="cif",
        )
        lines = ini.lines
        self.assertEqual(lines[-1], "<CULTURES_CIF_END> Don't modify this line!")
        self.assertEqual(lines[-4:], [
            "%01%landscapetype",
            "%02%type 2",
            '%02%name "las"',
            "<CULTURES_CIF_END> Don't modify this line!",
        ])
        self.assertEqual(ini.update_cif_header_count(), 6)
        out = ini.to_bytes()
        self.assertTrue(out.startswith(b"<CULTURES_CIF_BEGIN><03FD><00000006>"))
        self.assertEqual(out.count(b"\r\n"), len(lines))
        self.assertNotIn(b"\n", out.replace(b"\r\n", b""))

    def test_header_count_fix_only_changes_hex_field(self):
        raw = _synthetic_cif(
            ["%01%sec", "%02%key val"], declared=99
        )
        ini = IniFile.from_bytes(raw)
        self.assertEqual(ini.cif_header(), (0, 99, 2))
        ini.update_cif_header_count()
        old_lines = raw.split(b"\r\n")
        new_lines = ini.to_bytes().split(b"\r\n")
        self.assertEqual(len(old_lines), len(new_lines))
        self.assertEqual(old_lines[0][:29], new_lines[0][:29])
        self.assertEqual(new_lines[0].split(b">")[2], b"<00000002")
        for a, b in zip(old_lines[1:], new_lines[1:]):
            self.assertEqual(a, b)

    def test_insert_into_empty_file_and_missing_final_newline(self):
        ini = IniFile.from_bytes(b"key1 value1")
        self.assertEqual(len(ini), 1)
        ini.append_lines(["key2 value2"])
        self.assertEqual(ini.to_bytes(), b"key1 value1\r\nkey2 value2\r\n")

    def test_reject_bom_crlf_in_text_and_bad_encoding(self):
        with self.assertRaises(IniError):
            IniFile.from_bytes(b"\xef\xbb\xbfabc")
        ini = IniFile.from_bytes(b"key value\r\n")
        with self.assertRaises(IniError):
            ini.set_line_text(0, "key val\nnext")
        with self.assertRaises(IniError):
            ini.set_line_text(0, "key \U0001f600")
        with self.assertRaises(IniError):
            ini.set_line_text(0, "key \ufffd")

    def test_crlf_preserved_when_setting_value(self):
        raw = "name \"W\u0119giel\"\r\n".encode("cp1250")
        ini = IniFile.from_bytes(raw)
        ini.set_entry_value(0, '"W\u0119giel testowy"')
        out = ini.to_bytes()
        self.assertTrue(out.endswith(b"\r\n"))
        self.assertEqual(out.count(b"\n"), 1)
        self.assertIn('"W\u0119giel testowy"'.encode("cp1250"), out)
        self.assertFalse(out.startswith(b"\xef\xbb\xbf"))


@unittest.skipUnless(GAME_DIR.is_dir(), f"brak katalogu gry: {GAME_DIR}")
class IniFileRealDataTest(unittest.TestCase):
    REAL_FILES = [
        r"Data\logic\goodtypes.ini",
        r"CN.PLMOD\types\houses.ini",
        r"CN.PLMOD\types\cnmx_goods.ini",
        r"Data\logic\vehicletypes.ini",
        r"Data\text\pol\strings\gameobjects\goods.ini",
        r"CN.PLMOD\stringstext\gameobjects\houses.ini",
    ]

    def test_noop_roundtrip_is_byte_identical(self):
        for rel in self.REAL_FILES:
            path = GAME_DIR / rel
            if not path.is_file():
                self.skipTest(f"brak pliku: {path}")
            ini = IniFile.from_path(path)
            self.assertEqual(ini.to_bytes(), path.read_bytes(), rel)
            self.assertFalse(ini.changed, rel)
            self.assertFalse(ini.mixed_newlines, rel)

    def test_polish_cp1250_edit_preserves_other_bytes(self):
        path = GAME_DIR / "Data" / "text" / "pol" / "strings" / "gameobjects" / "goods.ini"
        if not path.is_file():
            self.skipTest(f"brak pliku: {path}")
        raw = path.read_bytes()
        ini = IniFile.from_bytes(raw, source=str(path))
        idx = next(
            i for i, text in enumerate(ini.lines) if text.startswith("stringn 66 ")
        )
        ini.set_entry_value(idx, '66 "Węgiel testowy"')
        out = ini.to_bytes()
        old_lines = raw.splitlines(keepends=True)
        new_lines = out.splitlines(keepends=True)
        self.assertEqual(len(old_lines), len(new_lines))
        for i, (a, b) in enumerate(zip(old_lines, new_lines)):
            if i == idx:
                self.assertNotEqual(a, b)
                self.assertIn("Węgiel testowy".encode("cp1250"), b)
                self.assertTrue(b.endswith(b"\r\n"))
            else:
                self.assertEqual(a, b, f"linia {i} zmieniona")
        self.assertTrue(ini.changed)
        self.assertEqual(ini.cif_header()[2], len(old_lines) - 2)

    def test_goodtype_section_edit_delete_append(self):
        path = GAME_DIR / "Data" / "logic" / "goodtypes.ini"
        if not path.is_file():
            self.skipTest(f"brak pliku: {path}")
        raw = path.read_bytes()
        ini = IniFile.from_bytes(raw, source=str(path))
        secs = ini.find_sections("goodtype")
        self.assertEqual(len(secs), 69)
        coal = ini.find_section("goodtype", "type", 66)
        self.assertIsNotNone(coal)
        entries = {e.key: e.value for e in ini.entries(coal)}
        self.assertEqual(entries["name"], '"coal"')
        name_entry = ini.find_entry(coal, "name")
        self.assertIsNotNone(name_entry)
        ini.set_entry_value(name_entry.line, '"coal_edit"')
        edited = ini.to_bytes()
        old_lines = raw.splitlines(keepends=True)
        new_lines = edited.splitlines(keepends=True)
        self.assertEqual(len(old_lines), len(new_lines))
        changed = [i for i, (a, b) in enumerate(zip(old_lines, new_lines)) if a != b]
        self.assertEqual(changed, [name_entry.line])
        # usuniecie ostatniego bloku i dopisanie nowego
        coal2 = ini.find_section("goodtype", "type", 66)
        self.assertIsNotNone(coal2)
        start, end = coal2.start, coal2.end
        ini.delete_section(coal2)
        self.assertEqual(len(ini.find_sections("goodtype")), 68)
        new_sec = ini.append_section(
            "goodtype",
            [("name", '"newgood"'), ("type", "67")],
        )
        self.assertEqual(new_sec.name, "goodtype")
        out = ini.to_bytes()
        self.assertTrue(out.endswith(b'type 67\r\n'))
        self.assertNotIn(b"name \"coal_edit\"", out)
        self.assertEqual(len(out.split(b"\r\n")), len(raw.split(b"\r\n")) - (end - start) + 3)

    def test_goods_ini_append_strings_updates_cif_header(self):
        path = GAME_DIR / "Data" / "text" / "pol" / "strings" / "gameobjects" / "goods.ini"
        if not path.is_file():
            self.skipTest(f"brak pliku: {path}")
        raw = path.read_bytes()
        ini = IniFile.from_bytes(raw, source=str(path))
        declared, actual = ini.cif_header()[1:]
        self.assertEqual(declared, actual)
        sec = ini.find_section("text")
        self.assertIsNotNone(sec)
        ini.append_entries_to_section(
            sec,
            [("stringn", '67 "Test"'), ("string", '"Test"')],
        )
        new_count = ini.update_cif_header_count()
        self.assertEqual(new_count, actual + 2)
        out = ini.to_bytes()
        m = out.split(b"\r\n")[0]
        self.assertIn(f"<{new_count:08X}>".encode("ascii"), m)
        self.assertIn(b"stringn 67 \"Test\"\r\n", out)
        # linia naglowka poza licznikiem bez zmian, pozostale linie bez zmian
        old_lines = raw.splitlines(keepends=True)
        new_lines = out.splitlines(keepends=True)
        self.assertEqual(new_lines[0][:29], old_lines[0][:29])
        self.assertEqual(new_lines[1:], old_lines[1:-1] + [
            b'stringn 67 "Test"\r\n',
            b'string "Test"\r\n',
            old_lines[-1],
        ])


if __name__ == "__main__":
    unittest.main()
