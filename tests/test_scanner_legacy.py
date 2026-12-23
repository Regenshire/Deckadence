"""Older printed identifiers using an isolated in-memory printing library."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import numpy as np

from scanner.camera import HEIGHT, WIDTH
from scanner.legacy import load_sets, read_footer
from scanner.ocr import CameraReader
from scanner.retrieval import PrintingIndex, Reading


LINE = "TM & 1993-2014 Wizards of the Coast, Inc. 59/165"
FRAME = np.zeros((HEIGHT, WIDTH, 3), np.uint8)


class LegacyTests(unittest.TestCase):
    def setUp(self):
        self.sets = {("2014", 165): ("BNG", "JOU")}
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE sets(set_code TEXT, set_type TEXT, release_date TEXT);
            INSERT INTO sets VALUES('JOU', 'expansion', '2014-05-02'), ('BNG', 'expansion', '2014-02-07');
            CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                                     face_name,front_face_name,back_face_name,scryfall_id,layout,type_line);
            INSERT INTO chaos_cards VALUES('a','Agent of Erebos','JOU','59',NULL,NULL,NULL,NULL,NULL,NULL);
            INSERT INTO chaos_cards VALUES('b','Other','BNG','59',NULL,NULL,NULL,NULL,NULL,NULL);
        """)

    def reader(self, second=LINE, score=.94, inverted=False):
        title = [("Agentof Erebos", .97), ("", .42), ("", .5)]
        blank = [("", .1)] * 3
        orientations = [blank, title] if inverted else [title, blank]
        lines = Mock(side_effect=[*orientations, [(LINE, .96), (second, score)]])
        return CameraReader(PrintingIndex(self.db, legacy_sets=self.sets), reader=lines)

    def test_set_list_is_optional_and_groups_matching_print_totals(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "SetList.json"
            self.assertEqual(load_sets(path), {})
            path.write_text("not json")
            self.assertEqual(load_sets(path), {})
            path.write_text(json.dumps({"data": [
                dict(code=code, releaseDate="2014-05-02", baseSetSize=165, totalSetSize=310,
                     isOnlineOnly=code == "DIG") for code in ("JOU", "BNG", "DIG")
            ]}))
            self.assertEqual(load_sets(path), self.sets)

    def test_verified_legacy_fraction_and_inverted_title(self):
        result = self.reader(inverted=True).identify(FRAME)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["rotation"], 180)
        self.assertEqual(result["footer"]["set_code"], "")
        self.assertEqual(result["footer"]["copyright_year"], "2014")
        self.assertEqual(result["footer"]["printed_total"], 165)
        self.assertEqual(result["candidates"][0]["card_uuid"], "a")
        self.assertIn("year_and_size", result["candidates"][0]["matches"])
        self.assertNotIn("symbol", result["candidates"][0]["matches"])

    def test_centered_and_left_credits_use_separate_regions(self):
        image = FRAME.copy()
        image[870:883, 185:505:2] = 255
        lines = Mock(return_value=[(LINE, .96)] * 2)
        self.assertTrue(read_footer(image, lines, self.sets).centered)
        self.assertEqual(lines.call_args.args[0][0].shape[:2], (23, 395))
        image[887:900, 70:390:2] = 255
        self.assertFalse(read_footer(image, lines, self.sets).centered)
        self.assertEqual(lines.call_args.args[0][0].shape[:2], (23, 422))

    def test_copyright_alone_or_rules_text_cannot_form_a_footer(self):
        for text in ("2014 Wizards of the Coast", "1993-2014 59/165", "Wizards of the Coast 59/165",
                     "2014 Wizards of the Coast 59/16", "2014 Wizards of the Coast 181/165"):
            lines = Mock(return_value=[(text, .96)] * 2)
            self.assertIsNone(read_footer(FRAME, lines, self.sets))

    def test_conflict_weak_read_and_missing_corroboration_prevent_auto_selection(self):
        for second in (LINE.replace("59/", "51/"), LINE.replace("2014", "2015")):
            result = self.reader(second).identify(FRAME)
            self.assertEqual(result["reason"], "conflicting_readings")
        for reader in (self.reader(score=.79), self.reader(second="")):
            self.assertEqual(reader.identify(FRAME)["reason"], "weak_ocr")
        self.db.execute("UPDATE sets SET release_date='2013-05-03' WHERE set_code='JOU'")
        self.assertEqual(self.reader().identify(FRAME)["reason"], "variant_evidence_required")

    def test_only_an_unambiguous_missing_slash_can_corroborate_a_full_fraction(self):
        joined = LINE.replace("59/165", "59165")
        self.assertEqual(self.reader(second=joined).identify(FRAME)["status"], "matched")
        lines = Mock(return_value=[(joined, .98)] * 2)
        self.assertIsNone(read_footer(FRAME, lines, self.sets))
        for text in (joined.replace("59165", "59166"), joined.replace("2014", "2012"),
                     "TM & 2014 artist 59165", "59165"):
            self.assertEqual(self.reader(second=text).identify(FRAME)["reason"], "weak_ocr")
        self.sets[("2014", 9165)] = ("OTHER",)
        self.assertEqual(self.reader(second=joined).identify(FRAME)["reason"], "weak_ocr")

    def test_shared_set_total_hidden_reprints_and_inconsistent_symbols(self):
        index = PrintingIndex(self.db, legacy_sets=self.sets)
        result = index.lookup(Reading("Agent of Erebos", collector_number="59",
                                      legacy_codes=("JOU", "BNG"), symbol_codes=("BNG",)))
        self.assertEqual(result["reason"], "conflicting_evidence")
        self.db.execute("INSERT INTO chaos_cards VALUES('c','Agent of Erebos','WC14','ab59',NULL,NULL,NULL,NULL,NULL,NULL)")
        self.assertEqual(self.reader().identify(FRAME)["reason"], "variant_evidence_required")
        self.db.execute("UPDATE chaos_cards SET card_name='Different' WHERE card_uuid='c'")
        self.db.execute("UPDATE chaos_cards SET card_name='Agent of Erebos' WHERE card_uuid='b'")
        self.assertEqual(self.reader().identify(FRAME)["reason"], "ambiguous_printing")

    def test_championship_sideboard_code_stays_in_the_shortlist(self):
        self.db.execute("INSERT INTO chaos_cards VALUES('wc','Agent of Erebos','WC14','bk59sb',NULL,NULL,NULL,NULL,NULL,NULL)")
        result = self.reader().identify(FRAME)
        self.assertEqual(result["reason"], "variant_evidence_required")
        self.assertEqual({row["card_uuid"] for row in result["candidates"]}, {"a", "wc"})
        special = next(row for row in result["candidates"] if row["card_uuid"] == "wc")
        self.assertIn("possible_reprint", special["uncertain"])

    def test_list_reprint_needs_separate_evidence(self):
        self.db.execute("INSERT INTO chaos_cards VALUES('p','Agent of Erebos','PLST','JOU-59',NULL,NULL,NULL,NULL,NULL,NULL)")
        result = self.reader().identify(FRAME)
        self.assertEqual(result["status"], "review")
        self.assertEqual({row["card_uuid"] for row in result["candidates"]}, {"p", "a"})


if __name__ == "__main__":
    unittest.main()
