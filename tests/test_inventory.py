"""Testy inwentarza na prawdziwych danych z instalacji gry.

Uruchomienie (z katalogu repo):
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.inventory import build_report, build_table_detail  # noqa: E402

CONFIG = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
GAME_DIR = Path(os.environ.get("CNMX_GAME_DIR") or CONFIG["game_dir"])
LANG = CONFIG.get("lang", "pol")
CACHE_DIR = REPO_ROOT / ".cache"


@unittest.skipUnless(GAME_DIR.is_dir(), f"brak katalogu gry: {GAME_DIR}")
class InventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = build_report(GAME_DIR, LANG, CACHE_DIR)
        cls.goods = cls.report["tables"]["goods"]

    def test_core_tables_present(self):
        for name in ("goods", "houses", "jobs"):
            self.assertEqual(self.report["tables"][name]["status"], "ok", name)

    def test_goods_range(self):
        self.assertEqual(self.goods["max_id"], 126)
        self.assertEqual(self.goods["effective_limit"], 127)
        self.assertGreaterEqual(self.goods["unique_ids"], 60)

    def test_coal_and_tar_exist(self):
        ids = {
            row["id"]
            for row in build_table_detail(GAME_DIR, "goods", LANG, CACHE_DIR)["rows"]
            if row["id"] is not None
        }
        self.assertIn(66, ids)
        self.assertIn(67, ids)

    def test_known_duplicates(self):
        duplicates = set(self.goods["duplicates"])
        self.assertIn("27", duplicates)
        self.assertIn("49", duplicates)

    def test_names(self):
        detail = build_table_detail(GAME_DIR, "goods", LANG, CACHE_DIR)
        names = {row["id"]: row["name"] for row in detail["rows"]}
        self.assertEqual(names.get(66), "Węgiel")
        self.assertEqual(names.get(67), "Smoła")

    def test_free_ids_include_gaps(self):
        free = set(self.goods["free_ids"])
        self.assertIn(50, free)
        self.assertIn(51, free)

    def test_tar_has_no_graphic(self):
        self.assertIn(67, self.goods["graphics"]["missing"])

    def test_houses_reference_coal_and_tar(self):
        refs = self.report["crossrefs"]
        self.assertIn(66, refs["house_stock_goods"])
        self.assertIn(67, refs["house_stock_goods"])

    def test_detail_rows_match_records(self):
        detail = build_table_detail(GAME_DIR, "goods", LANG, CACHE_DIR)
        self.assertEqual(len(detail["rows"]), self.goods["records"])
        self.assertTrue(all("fields" in row for row in detail["rows"]))


if __name__ == "__main__":
    unittest.main()
