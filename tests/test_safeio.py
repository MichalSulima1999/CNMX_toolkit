"""Testy bezpiecznego zapisu: diff, backup, konflikt, rollback (`core/safeio.py`)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import safeio  # noqa: E402
from core.inifile import IniFile  # noqa: E402
from core.safeio import (  # noqa: E402
    Change,
    ConflictError,
    SafeIOError,
    WriteError,
    apply_changes,
    make_diff,
    sha256_hex,
    write_atomic,
)


class SafeIOTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.work = Path(self._td.name)
        self.a = self.work / "a.ini"
        self.b = self.work / "b.txt"
        self.a.write_bytes(b"key value\r\n")
        self.b.write_bytes(b"drugi plik\r\n")

    def tearDown(self):
        self._td.cleanup()

    def _changes(self):
        return [
            Change(self.a, self.a.read_bytes(), b"key value2\r\n"),
            Change(self.b, self.b.read_bytes(), b"drugi plik zmieniony\r\n"),
        ]

    def test_dry_run_shows_diff_and_touches_nothing(self):
        changes = self._changes()
        backups = self.work / "backups"
        report = apply_changes(
            changes,
            backup_root=backups,
            base_dir=self.work,
            stamp="s1",
            dry_run=True,
        )
        self.assertEqual(report["status"], "dry-run")
        self.assertIsNone(report["backup_dir"])
        self.assertFalse(backups.exists())
        self.assertEqual(self.a.read_bytes(), b"key value\r\n")
        self.assertEqual(self.b.read_bytes(), b"drugi plik\r\n")
        diffs = [c["diff"] for c in report["changes"]]
        self.assertTrue(any("-key value" in d and "+key value2" in d for d in diffs))
        self.assertTrue(any("-drugi plik" in d and "+drugi plik zmieniony" in d for d in diffs))
        self.assertEqual([c["rel_path"] for c in report["changes"]], ["a.ini", "b.txt"])

    def test_commit_creates_backup_manifest_and_atomic_replacement(self):
        changes = self._changes()
        backups = self.work / "backups"
        report = apply_changes(
            changes,
            backup_root=backups,
            base_dir=self.work,
            stamp="s2",
        )
        self.assertEqual(report["status"], "written")
        self.assertEqual(self.a.read_bytes(), b"key value2\r\n")
        self.assertEqual(self.b.read_bytes(), b"drugi plik zmieniony\r\n")
        tx = Path(report["backup_dir"])
        self.assertEqual(tx, backups / "s2")
        self.assertEqual((tx / "files" / "a.ini").read_bytes(), b"key value\r\n")
        self.assertEqual((tx / "files" / "b.txt").read_bytes(), b"drugi plik\r\n")
        manifest = json.loads((tx / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["stamp"], "s2")
        self.assertEqual(len(manifest["files"]), 2)
        by_rel = {f["rel_path"]: f for f in manifest["files"]}
        self.assertEqual(by_rel["a.ini"]["old_sha256"], sha256_hex(b"key value\r\n"))
        self.assertEqual(by_rel["a.ini"]["new_sha256"], sha256_hex(b"key value2\r\n"))
        self.assertEqual(list(self.work.rglob("*.tmp")), [])

    def test_conflict_aborts_without_writes_or_backup(self):
        changes = self._changes()
        # ktos zmienil b.txt po przygotowaniu planu
        self.b.write_bytes(b"obca zmiana\r\n")
        backups = self.work / "backups"
        with self.assertRaises(ConflictError):
            apply_changes(changes, backup_root=backups, base_dir=self.work, stamp="s3")
        self.assertEqual(self.a.read_bytes(), b"key value\r\n")
        self.assertEqual(self.b.read_bytes(), b"obca zmiana\r\n")
        self.assertFalse((backups / "s3").exists())

    def test_rollback_restores_first_file_when_second_replace_fails(self):
        changes = self._changes()
        backups = self.work / "backups"
        real_replace = safeio._replace_file
        calls = {"n": 0}

        def flaky(src: Path, dst: Path) -> None:
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("symulowany blad drugiej podmiany")
            real_replace(src, dst)

        with mock.patch.object(safeio, "_replace_file", side_effect=flaky):
            with self.assertRaises(WriteError) as ctx:
                apply_changes(
                    changes,
                    backup_root=backups,
                    base_dir=self.work,
                    stamp="s4",
                )
        self.assertIn("przywrocono", str(ctx.exception))
        self.assertEqual(self.a.read_bytes(), b"key value\r\n")
        self.assertEqual(self.b.read_bytes(), b"drugi plik\r\n")
        self.assertEqual(list(self.work.rglob("*.tmp")), [])
        tx = backups / "s4"
        self.assertEqual((tx / "files" / "a.ini").read_bytes(), b"key value\r\n")
        self.assertTrue((tx / "manifest.json").is_file())
        self.assertGreaterEqual(calls["n"], 3)

    def test_noop_change_is_unchanged_and_creates_no_backup(self):
        backups = self.work / "backups"
        change = Change(self.a, self.a.read_bytes(), self.a.read_bytes())
        report = apply_changes([change], backup_root=backups, stamp="s5")
        self.assertEqual(report["status"], "unchanged")
        self.assertEqual(report["unchanged"], 1)
        self.assertFalse(backups.exists())
        self.assertEqual(report["changes"][0]["diff"], "")

    def test_backup_root_required_for_write(self):
        with self.assertRaises(SafeIOError):
            apply_changes(self._changes(), backup_root=None, stamp="s6")

    def test_duplicate_path_rejected(self):
        c = self._changes()[0]
        with self.assertRaises(SafeIOError):
            apply_changes([c, c], backup_root=self.work / "b", stamp="s7")

    def test_write_atomic_and_no_temp_left(self):
        target = self.work / "x.bin"
        write_atomic(target, b"abc")
        self.assertEqual(target.read_bytes(), b"abc")
        write_atomic(target, b"def")
        self.assertEqual(target.read_bytes(), b"def")
        self.assertEqual(list(self.work.glob("*.tmp")), [])
        self.assertEqual(list(self.work.glob(".x.bin.*")), [])

    def test_make_diff_text_binary_and_identical(self):
        self.assertEqual(make_diff(b"a\r\n", b"a\r\n"), "")
        d = make_diff(b"a\r\n", b"b\r\n", "plik.ini")
        self.assertIn("--- a/plik.ini", d)
        self.assertIn("-a", d)
        self.assertIn("+b", d)
        db = make_diff(b"\x00abc", b"\x00abd", "plik.cif")
        self.assertIn("binarny", db)
        self.assertNotIn("\x00", db)

    def test_change_from_ini_and_apply(self):
        self.a.write_bytes(b"[s]\r\nkey old\r\n")
        ini = IniFile.from_bytes(b"[s]\r\nkey old\r\n", source=str(self.a))
        ini.set_value(ini.sections("s")[0], "key", "new")
        change = Change.from_ini(ini)
        report = apply_changes(
            [change],
            backup_root=self.work / "backups",
            base_dir=self.work,
            stamp="s8",
        )
        self.assertEqual(report["status"], "written")
        self.assertEqual(self.a.read_bytes(), b"[s]\r\nkey new\r\n")
        self.assertEqual(
            (Path(report["backup_dir"]) / "files" / "a.ini").read_bytes(),
            b"[s]\r\nkey old\r\n",
        )


if __name__ == "__main__":
    unittest.main()
