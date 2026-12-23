"""Review-only credits from synthetic, unnumbered camera inputs."""
import sqlite3
import unittest
from unittest.mock import Mock

import numpy as np

from scanner.camera import HEIGHT, WIDTH
from scanner.legacy import read_credits
from scanner.ocr import CameraReader
from scanner.retrieval import PrintingIndex, Reading


FRAME = np.full((HEIGHT, WIDTH, 3), 18, np.uint8)
EMPTY = ("", 0.)
CREDIT = [("Illus. Jane Artist", .93), EMPTY, ("© 1995 Wizards of the Coast", .96)]


class CreditTests(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE sets(set_code TEXT, release_date TEXT, set_type TEXT);
            CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                face_name,front_face_name,back_face_name,scryfall_id,layout,type_line,border_color);
        """)
        artists = {}
        for i in range(7):
            code = f"X{i}Y"
            year = 1995 if i == 6 else 1993
            uid = f"print{i}"
            artists[uid] = "Jane Artist" if i == 6 else "Another Artist"
            db.execute("INSERT INTO sets VALUES(?,?,'core')", (code, f"{year}-05-01"))
            db.execute("""INSERT INTO chaos_cards VALUES(?,'Many Versions',?,?,NULL,NULL,NULL,?,
                       'normal','Creature','black')""", (uid, code, str(i+1), uid))
        self.index = PrintingIndex(db, artists=artists)

    def test_credit_orders_beyond_first_page_without_selecting(self):
        title = [("ManyVersions", .96), EMPTY, EMPTY]
        lines = Mock(side_effect=[title, [EMPTY] * 3, CREDIT])
        result = CameraReader(self.index, reader=lines).identify(FRAME)
        self.assertEqual(result["reason"], "early_printing_review")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["candidate_count"], 7)
        self.assertEqual(result["candidates"][0]["card_uuid"], "print6")
        self.assertEqual(set(result["candidates"][0]["matches"]), {"artist", "release_year", "name", "border"})
        self.assertEqual(result["finish"]["status"], "unknown")
        self.assertNotIn("price_comparison", result)
        self.assertEqual(self.index.lookup(Reading("Jane Artist"))["status"], "unresolved")

    def test_reusing_old_art_keeps_later_printings_in_the_shortlist(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE sets(set_code, release_date);
            CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                face_name,front_face_name,back_face_name,scryfall_id,layout,type_line,border_color);
        """)
        artists = {}
        for i in range(8):
            code = f"Y{i}Z"
            year = "2022" if i == 0 else "1994"
            uid = f"variant{i}"
            artists[uid] = "Same Artist"
            db.execute("INSERT INTO sets VALUES(?,?)", (code, year + "-01-01"))
            db.execute("""INSERT INTO chaos_cards VALUES(?,'Shared Art',?,?,NULL,NULL,NULL,?,
                       'normal','Creature','black')""", (uid, code, str(i+1), uid))
        extras = {"variant0": (("nonfoil",), ("Art partagé",))}
        index = PrintingIndex(db, artists=artists, extras=extras)
        self.assertEqual(index.early_title("Artpartagé"), "Art partagé")
        before = index.lookup(Reading("Shared Art"))
        after = index.lookup(Reading("Shared Art", review_artists=("sameartist",)))
        self.assertEqual([r["card_uuid"] for r in after["candidates"]],
                         [r["card_uuid"] for r in before["candidates"]])
        self.assertEqual(after["status"], "review")
        self.assertIn("artist", after["candidates"][0]["matches"])

    def test_tighter_crops_recover_a_name_only_for_review(self):
        frame = FRAME.copy()
        frame[44:65, 60:120:2] = 240
        for rotation in (0, 180):
            crop = frame if rotation == 0 else frame[::-1, ::-1]
            lines = Mock(side_effect=[[EMPTY]*3, [EMPTY]*3, [("Many Versions", .92), ("ManyVersions", .91)], CREDIT])
            result = CameraReader(self.index, reader=lines).identify(crop)
            self.assertEqual(result["reason"], "early_printing_review")
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["credit_review"]["rotation"], rotation)
            self.assertEqual(result["credit_review"]["title"]["title_reads"], 2)
            self.assertEqual(result["candidates"][0]["card_uuid"], "print6")
            self.assertNotIn("price_comparison", result)
            self.assertEqual([len(c.args[0]) for c in lines.call_args_list], [3, 3, 2, 3])

    def test_retries_require_corroboration_and_reject_truncated_names(self):
        frame = FRAME.copy()
        frame[44:65, 60:120:2] = 240
        for other, evidence in [(EMPTY, [EMPTY, EMPTY, CREDIT[2]]),
                                (("Many Versions Extended", .90), CREDIT)]:
            lines = Mock(side_effect=[[EMPTY]*3, [EMPTY]*3, [("Many Versions", .92), other], evidence])
            result = CameraReader(self.index, reader=lines).identify(frame)
            self.assertNotIn("credit_review", result)
            self.assertEqual(result["status"], "unresolved")
        lines = Mock(side_effect=[[EMPTY]*3, [EMPTY]*3, [("Many Versions", .92), EMPTY], CREDIT])
        result = CameraReader(self.index, reader=lines).identify(frame)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["credit_review"]["title"]["title_reads"], 1)

    def test_conflicting_orientation_and_low_latency_skip_title_recovery(self):
        frame = FRAME.copy()
        frame[44:65, 60:120:2] = 240
        frame[-65:-44, -120:-60:2] = 240
        for enabled in (True, False):
            lines = Mock(side_effect=[[EMPTY]*3, [EMPTY]*3, [("Many Versions", .97)]*4])
            result = CameraReader(self.index, reader=lines, review_credits=enabled).identify(frame)
            self.assertEqual(result["status"], "unresolved")
            self.assertEqual(lines.call_count, 3 if enabled else 2)

    def test_noise_in_the_other_orientation_cannot_supply_a_number(self):
        title = [("Many Versions", .93), EMPTY, EMPTY]
        noise = [("7", .12), ("88", .86), EMPTY]
        result = CameraReader(self.index, reader=Mock(side_effect=[noise, title, CREDIT])).identify(FRAME)
        self.assertEqual(result["credit_review"]["rotation"], 180)
        self.assertEqual(result["candidates"][0]["card_uuid"], "print6")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["footer"]["collector_number"], "88")

    def test_credit_year_is_not_a_collector_number(self):
        title = [("Many Versions", .96), ("1995", .93), EMPTY]
        result = CameraReader(self.index, reader=Mock(side_effect=[title, [EMPTY] * 3, CREDIT])).identify(FRAME)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["credit_review"]["year"], "1995")
        self.assertNotIn("number", result["candidates"][0]["matches"])

    def test_printed_fields_take_priority(self):
        for code in (EMPTY, ("X0Y•EN", .98)):
            title = [("Many Versions", .96), ("1", .97), code]
            lines = Mock(side_effect=[title, [EMPTY] * 3])
            result = CameraReader(self.index, reader=lines).identify(FRAME)
            self.assertNotIn("credit_review", result)
            self.assertEqual(result["candidates"][0]["card_uuid"], "print0")
            self.assertEqual(result["status"], "matched" if code[0] else "review")

    def test_no_year_from_unrelated_digits_numbered_modern_or_conflicting_lines(self):
        for rows in ([("1994", .99)], [("1995 Wizards", .46)], [("1993-2020 Wizards", .96)],
                     [("1995 Wizards", .92), ("1996 Wizards", .99)], [("1996 Wizards 1/90", .93)]):
            year, _, _ = read_credits(FRAME, Mock(return_value=rows))
            self.assertEqual(year, "")
        year, _, _ = read_credits(FRAME, Mock(return_value=[("© 1993-1997 Wizards", .94)]))
        self.assertEqual(year, "1997")

    def test_low_latency_mode_skips_review_ocr_but_keeps_border_hints(self):
        title = [("Many Versions", .95), EMPTY, EMPTY]
        lines = Mock(side_effect=[title, [EMPTY] * 3])
        result = CameraReader(self.index, reader=lines, review_credits=False).identify(FRAME)
        self.assertEqual(result["reason"], "partial_evidence")
        self.assertEqual(result["border_hint"], "black")
        self.assertEqual(lines.call_count, 2)

    def test_year_and_credit_alone_are_never_enough(self):
        lines = Mock(side_effect=[[EMPTY] * 3, [EMPTY] * 3])
        result = CameraReader(self.index, reader=lines).identify(FRAME)
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(lines.call_count, 2)


if __name__ == "__main__":
    unittest.main()
