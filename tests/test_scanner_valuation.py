"""An older original and a later printing with the same visible identifying text."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import cv2 as cv
import numpy as np

from scanner.camera import HEIGHT, WIDTH
from scanner.camera_benchmark import outcome
from scanner.ocr import CameraReader, legacy_list_mark
from scanner.retrieval import PrintingIndex
from scanner.staging import Batch
from scanner.tracking import Event
from scanner.valuation import load_quotes, lower_value_default


COPYRIGHT = "TM & 1993-2011 Wizards of the Coast, Inc. 1/155"
UNKNOWN = np.full((HEIGHT, WIDTH, 3), 120, dtype=np.uint8)


def view(mark):
    frame = UNKNOWN.copy()
    frame[:, :33] = 8
    if mark:
        cv.circle(frame, (34, 891), 19, (8, 8, 8), -1)
        for x in (26, 30, 34, 38, 42):
            cv.line(frame, (x, 878 + abs(x-34)), (x, 893), (248, 248, 248), 2)
        cv.fillConvexPoly(frame, np.int32([(24, 893), (44, 893), (34, 906)]), (248, 248, 248))
        frame = cv.GaussianBlur(frame, (5, 5), 1.3)
    return frame


def readings(credit=COPYRIGHT, score=.98):
    return [[("Accorder Paladin", .99), ("", .3), ("", .3)], [("", .1)] * 3,
            [(credit, score), (credit, .95)]]


class ValuationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE sets(set_code TEXT, set_type TEXT, release_date TEXT);
            INSERT INTO sets VALUES('MBS','expansion','2011-02-04');
            CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                face_name,front_face_name,back_face_name,scryfall_id,layout,type_line,
                frame_version,border_color,scryfall_illustration_id,rarity,frame_effects_json,
                is_full_art,is_textless,promo_types_json,security_stamp);
            INSERT INTO chaos_cards VALUES
                ('a','Accorder Paladin','MBS','1',NULL,NULL,NULL,'s1','normal','Creature',
                 '2003','black','art','uncommon','[]',0,0,'[]',''),
                ('b','Accorder Paladin','PLST','MBS-1',NULL,NULL,NULL,'s2','normal','Creature',
                 '2003','black','art','uncommon','[]',0,0,'[]','');
            CREATE TABLE scryfall_default_cards(scryfall_id,oracle_id,set_code,lang,games);
            INSERT INTO scryfall_default_cards VALUES
                ('s1','oracle','MBS','en','["paper"]'),('s2','oracle','PLST','en','["paper"]');
            CREATE TABLE card_prices(card_uuid,price_date,currency,tcgplayer_normal_price);
            INSERT INTO card_prices VALUES('a','2026-12-15','USD',.25),('b','2026-12-15','USD',.13);
        """)
        self.extras = {"s1": (("nonfoil", "foil"), ()), "s2": (("nonfoil",), ())}

    def reader(self, lines=None, art=None):
        index = PrintingIndex(self.db, legacy_sets={("2011", 155): ("MBS",)},
                              extras=self.extras, quotes=load_quotes(self.db))
        return CameraReader(index, reader=Mock(side_effect=lines or readings() * 2), art=art)

    def test_price_can_favor_either_printing_and_does_not_assign_a_finish(self):
        for amount, expected in ((.13, "b"), (.61, "a")):
            self.db.execute("UPDATE card_prices SET tcgplayer_normal_price=? WHERE card_uuid='b'", (amount,))
            result = self.reader().identify(UNKNOWN)
            self.assertEqual(result["status"], "provisional")
            self.assertEqual(result["reason"], "lower_value_printing")
            self.assertEqual(result["price_comparison"], dict(source="TCGplayer", currency="USD",
                             date="2026-12-15", price_basis="nonfoil", prices={"a": .25, "b": amount}))
            self.assertEqual(result["candidates"][0]["card_uuid"], expected)
            self.assertEqual(result["finish"]["status"], "unknown")
            self.assertEqual(outcome(result, expected), "provisional_correct")
            self.assertEqual(outcome(result, "other"), "provisional_wrong")

    def test_unusable_or_inconsistent_price_never_counts_as_zero(self):
        for amount in (.25, None, 0, -2, "bad", "inf", "NaN"):
            self.db.execute("UPDATE card_prices SET tcgplayer_normal_price=? WHERE card_uuid='b'", (amount,))
            self.assertEqual(self.reader().identify(UNKNOWN)["status"], "review")
        self.db.execute("UPDATE card_prices SET tcgplayer_normal_price=.13 WHERE card_uuid='b'")
        for field, value in (("currency", "CAD"), ("price_date", "2026-12-14"), ("price_date", "bad")):
            with self.subTest(field=field):
                self.db.execute("SAVEPOINT compare")
                self.db.execute(f"UPDATE card_prices SET {field}=? WHERE card_uuid='b'", (value,))
                self.assertEqual(self.reader().identify(UNKNOWN)["status"], "review")
                self.db.execute("ROLLBACK TO compare")
                self.db.execute("RELEASE compare")
        self.db.execute("DROP TABLE card_prices")
        self.assertEqual(self.reader().identify(UNKNOWN)["status"], "review")

    def test_different_art_treatment_or_identity_stays_in_review(self):
        for table, changes in (
            ("chaos_cards", ["frame_version='2015'", "border_color='white'", "is_full_art=1",
                             "is_textless=1", "scryfall_illustration_id='other'", "scryfall_illustration_id=NULL",
                             "security_stamp='oval'", "frame_effects_json='[\"other\"]'",
                             "promo_types_json='[\"gameday\"]'"]),
            ("scryfall_default_cards", ["lang='ja'", "oracle_id='other'", "games=NULL"]),
        ):
            for update in changes:
                with self.subTest(update=update):
                    self.db.execute("SAVEPOINT compare")
                    self.db.execute(f"UPDATE {table} SET {update} WHERE scryfall_id='s2'")
                    self.assertEqual(self.reader().identify(UNKNOWN)["status"], "review")
                    self.db.execute("ROLLBACK TO compare")
                    self.db.execute("RELEASE compare")

    def test_weak_text_different_number_and_conflicting_symbol_block_default(self):
        result = self.reader(readings(score=.77)).identify(UNKNOWN)
        self.assertEqual(result["reason"], "weak_ocr")
        result = self.reader(readings() + readings(COPYRIGHT.replace("1/155", "2/155"))).identify_pair(UNKNOWN, UNKNOWN)
        self.assertEqual(result["reason"], "conflicting_readings")
        reader = self.reader()
        reader.symbols = Mock()
        reader.symbols.compare.return_value = [dict(similarity=.96, codes=("ARB",))]
        self.assertEqual(reader.identify(UNKNOWN)["reason"], "conflicting_evidence")

    def test_mark_and_intact_frame_override_both_prices_in_either_view(self):
        self.assertIsNone(legacy_list_mark(UNKNOWN))
        from scanner.ocr import _LEGACY_MARK
        shifted = np.roll(view(True), -8, axis=1)
        self.assertIsNone(legacy_list_mark(shifted))  # weak and off-center
        shifted[873:910, 12:41] = _LEGACY_MARK[:, :, None]
        self.assertIs(legacy_list_mark(shifted), True)
        self.assertIsNone(legacy_list_mark(np.zeros_like(UNKNOWN)))
        for marked, expected in ((True, "b"), (False, "a")):
            frame = view(marked)
            self.assertIs(legacy_list_mark(frame), marked)
            self.db.execute("UPDATE card_prices SET tcgplayer_normal_price=? WHERE card_uuid='b'",
                            (1.02 if marked else .11,))
            for a, b in ((frame, UNKNOWN), (UNKNOWN, frame)):
                result = self.reader().identify_pair(a, b)
                self.assertEqual(result["status"], "matched")
                self.assertEqual(result["candidates"][0]["card_uuid"], expected)
                self.assertNotIn("price_comparison", result)
        result = self.reader().identify_pair(view(False), view(True))
        self.assertEqual(result["reason"], "conflicting_readings")
        self.assertEqual(result["finish"]["status"], "unknown")

    def test_dim_continuous_edge_crosses_the_mark_but_a_partial_edge_does_not(self):
        low = np.full_like(UNKNOWN, 22)
        low[820:900, 33:35] = 31
        self.assertIs(legacy_list_mark(low), False)
        # These are dark gaps across the whole band and a partial sleeve
        # covering the area that can otherwise imitate a straight edge.
        low[871:887, :46] = 22
        self.assertIsNone(legacy_list_mark(low))
        covered = np.full_like(UNKNOWN, 22)
        covered[864:910, 34:68] = 88
        self.assertIsNone(legacy_list_mark(covered))
        covered[830:910, 34:68] = 88
        covered[869:893, :31] = 68
        self.assertIsNone(legacy_list_mark(covered))

    def test_straight_cover_leaving_only_right_spikes_cannot_prove_an_original(self):
        from scanner.ocr import _LEGACY_MARK
        for cx in range(26, 41):
            for edge in range(30, 42):
                frame = np.full_like(UNKNOWN, 18)
                frame[816:903, 32:] = 124
                cv.circle(frame, (cx, 890), 19, (18, 18, 18), -1)
                frame[872:909, cx-14:cx+15] = np.maximum(18, _LEGACY_MARK[:, :, None])
                frame[864:920, :edge] = 18
                self.assertIsNot(legacy_list_mark(frame), False, (cx, edge))

    def test_motion_and_glare_do_not_count_as_an_intact_frame(self):
        mark = view(True)
        motion = cv.blur(mark, (17, 1))
        self.assertIsNot(legacy_list_mark(motion), False)
        washed = mark.copy()
        washed[861:916, 8:55] = 245
        self.assertIsNone(legacy_list_mark(washed))
        result = self.reader().identify_pair(washed, mark)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["candidates"][0]["card_uuid"], "b")

    def test_weak_copyright_with_conflicting_mark_vetoes_recovery(self):
        reader = self.reader(readings(score=.78) + readings())
        result = reader.identify_pair(view(False), view(True))
        self.assertEqual(result["status"], "review")
        self.assertNotIn("price_comparison", result)

    def test_border_only_orders_title_suggestions_without_promoting_a_printing(self):
        self.db.execute("UPDATE chaos_cards SET border_color='white' WHERE card_uuid='b'")
        title = [[("Accorder Paladin", .98), ("", .1), ("", .1)], [("", .1)] * 3, [("", .1)] * 2]
        for value, expected, uid in ((237, "white", "b"), (14, "black", "a"), (120, None, "a")):
            result = self.reader(title).identify(np.full_like(UNKNOWN, value))
            self.assertEqual(result["status"], "review")
            self.assertEqual(result.get("border_hint"), expected)
            self.assertEqual(result["candidates"][0]["card_uuid"], uid)
            self.assertEqual(len(result["candidates"]), 2)
            self.assertNotIn("price_comparison", result)

    def test_no_guess_from_incomplete_shortlist_or_finish_evidence(self):
        reader = self.reader()
        current = reader._read_crop(UNKNOWN)
        for changes in (dict(candidate_count=3), dict(list_mark=True), dict(stamp_year="2011"),
                        dict(silver_stamp=True), dict(finish=dict(status="suggested", finish="foil")),
                        dict(finish=dict(status="review"))):
            self.assertEqual(lower_value_default(dict(current, **changes), reader.index.quotes)["status"], "review")
        for allowed in (("foil",), ()):
            self.extras["s1"] = (allowed, ())
            self.assertEqual(self.reader().identify(UNKNOWN)["status"], "review")

    def test_art_only_supplies_hints_even_if_only_the_costlier_image_is_cached(self):
        for hints in ({}, {"a": .98}, {"a": .99, "b": .97}):
            art = Mock()
            art.compare.return_value = hints
            result = self.reader(art=art).identify_pair(UNKNOWN, UNKNOWN)
            self.assertEqual(result["status"], "provisional")
            self.assertEqual(result.get("art_support", {}), hints)
            self.assertEqual(result["candidates"][0]["card_uuid"], "b")
            art.prepare.assert_not_called()

    def test_confirm_or_correct_is_durable_and_never_recounts_the_card(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "test.scan.sqlite3"
            batch = Batch(path)
            self.assertTrue(batch.stage(Event("captured", "id", UNKNOWN, UNKNOWN)))
            self.assertFalse(batch.choose_printing("id", "a", expected_uuid="b"))
            self.assertTrue(batch.process_next(self.reader()))
            self.assertFalse(batch.choose_printing("id", "unrelated", expected_uuid="b"))
            self.assertTrue(batch.choose_printing("id", "a", expected_uuid="b"))
            self.assertFalse(batch.choose_printing("id", "b", expected_uuid="b"))
            batch = Batch(path)
            row, = batch.results()
            self.assertEqual(row["status"], "confirmed")
            result = row["result"]
            self.assertEqual(result["candidates"][0]["card_uuid"], "a")
            self.assertEqual(result["provisional_card_uuid"], "b")
            self.assertEqual(result["price_comparison"]["prices"]["a"], .25)
            self.assertEqual(result["finish"]["status"], "unknown")
            self.assertEqual(batch.locked_id, "id")
            self.assertTrue(batch.choose_printing("id", "b", expected_uuid="a"))
            self.assertEqual(batch.results()[0]["result"]["finish"]["finish"], "nonfoil")
            self.assertTrue(batch.undo("id"))
            self.assertFalse(batch.choose_printing("id", "b", expected_uuid="b"))
            self.assertEqual(batch.results(), [])

    def test_queue_preserves_both_printings_and_provisional_status_on_reopen(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "test.scan.sqlite3"
            batch = Batch(path)
            self.assertTrue(batch.stage(Event("captured", "id", UNKNOWN, UNKNOWN)))
            self.assertTrue(batch.process_next(self.reader()))
            batch = Batch(path)
            row, = batch.results()
            self.assertEqual(row["status"], "provisional")
            self.assertEqual([c["card_uuid"] for c in row["result"]["candidates"]], ["b", "a"])
            self.assertEqual(batch.locked_id, "id")
            self.assertFalse(batch.stage(Event("captured", "id", UNKNOWN)))
            self.assertTrue(batch.undo("id"))
            self.assertEqual(batch.results(), [])


if __name__ == "__main__":
    unittest.main()
