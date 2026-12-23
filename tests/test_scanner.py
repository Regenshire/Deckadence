"""No live library, artwork cache, network services or camera required."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

from scanner.recognition import identify, parse_footer
from scanner.retrieval import PrintingIndex, Reading
from scanner.symbols import SymbolIndex


SCHEMA = """
CREATE TABLE chaos_cards (
    card_uuid TEXT PRIMARY KEY, card_name TEXT, set_code TEXT, collector_number TEXT,
    face_name TEXT, front_face_name TEXT, back_face_name TEXT, scryfall_id TEXT,
    layout TEXT, type_line TEXT
);
CREATE TABLE scryfall_default_cards (scryfall_id TEXT PRIMARY KEY, set_code TEXT, games TEXT);
CREATE TABLE sets (set_code TEXT, local_icon_svg_path TEXT);
"""


def populate(db):
    db.executescript(SCHEMA)

    def add(uid, name, code, number, *, sid=None, layout="normal", face=None, front=None, back=None):
        db.execute("INSERT INTO chaos_cards VALUES (?,?,?,?,?,?,?,?,?,?)", (
            uid, name, code, number, face, front, back, sid or uid, layout, ""))

    add("soa", "Stock Up", "SOA", "24")
    add("alt", "Stock Up", "SOA", "154")
    add("base", "Stock Up", "DFT", "67")
    add("list", "Stock Up", "PLST", "DFT-67")
    add("card", "Angel of Sanctions", "AKH", "1")
    add("token", "Angel of Sanctions", "AKH", "1", layout="token")
    add("sol", "Sol Ring", "2ED", "270")
    add("star", "Ancestor’s Chosen", "10E", "1★")
    add("normal", "Ancestor’s Chosen", "10E", "1")
    add("suffix", "Æther Burst", "ABC", "123a")
    add("basic-a", "Island", "ONE", "45")
    add("basic-b", "Island", "TWO", "45")
    add("digital", "Stock Up", "DIG", "24")
    add("unlisted", "Unlisted", "CUSTOM", "")
    add("other", "Landmark", "ABC", "1")
    add("other-padded", "Landmark", "ABC", "001")
    for side in ("back", "front"):
        add(side, "Day // Night", "DAY", "11", sid="common", layout="transform",
            face="Night" if side == "back" else "Day",
            front="Day" if side == "front" else None, back="Night" if side == "front" else None)
    db.executemany("INSERT INTO scryfall_default_cards VALUES (?,?,?)", [
        ("digital", "dig", '["arena","mtgo"]'), ("token", "takh", '["paper"]'),
        ("soa", "soa", "broken"), ("alt", "soa", "[]")])


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db = sqlite3.connect(":memory:")
        populate(db)
        cls.index = PrintingIndex(db)
        db.close()

    def result(self, name="", code="", number="", **kw):
        return self.index.lookup(Reading(name, code, number, **kw))

    def matched(self, result, uid):
        self.assertEqual(result["status"], "matched", result)
        self.assertEqual(result["candidates"][0]["card_uuid"], uid)


    def test_verified_silver_stamp_resolves_only_matching_promos(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        db.execute("ALTER TABLE chaos_cards ADD COLUMN promo_types_json TEXT")
        for uid, number, tag in (("dated", "24s", "datestamped"),
                                 ("silver", "24p", "planeswalkerstamped")):
            db.execute("""INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number,promo_types_json)
                          VALUES (?,?,?,?,?)""", (uid, "Stock Up", "PSOA", number, json.dumps([tag])))
        index = PrintingIndex(db)
        result = index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True))
        self.assertEqual(result["status"], "review")
        chosen = index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True, silver_stamp=True))
        self.matched(chosen, "silver")
        self.assertIn("silver_stamp", chosen["candidates"][0]["matches"])
        # A stamp with no matching metadata must not silently select a regular copy.
        conflict = index.lookup(Reading("Stock Up", "SOA", "154", printed_footer=True, silver_stamp=True))
        self.assertEqual(conflict["status"], "review")

    def test_date_stamp_requires_verified_release_year_and_promo_type(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        db.execute("ALTER TABLE chaos_cards ADD COLUMN promo_types_json TEXT")
        db.execute("ALTER TABLE sets ADD COLUMN release_date TEXT")
        db.execute("INSERT INTO sets(set_code, release_date) VALUES('PSOA', '2026-04-20')")
        db.execute("""INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number,promo_types_json)
                      VALUES('dated','Stock Up','PSOA','24s','["datestamped"]')""")
        index = PrintingIndex(db)
        self.matched(index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True,
                                          stamp_year="2026")), "dated")
        mismatch = index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True,
                                        stamp_year="2025"))
        self.assertEqual(mismatch["status"], "review")
        db.execute("UPDATE chaos_cards SET promo_types_json=NULL")
        unknown = PrintingIndex(db).lookup(Reading("Stock Up", "SOA", "24", printed_footer=True,
                                                    stamp_year="2026"))
        self.assertEqual(unknown["status"], "review")

    def test_camera_keeps_unprinted_variant_suffixes(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        for uid, code, number in (("stamped", "PSOA", "24p"), ("dated", "PSOA", "24s"),
                                  ("promo", "PSOA", "24"), ("layout", "SOA", "24a"),
                                  ("finish", "SOA", "24★")):
            db.execute("INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number) VALUES(?,?,?,?)",
                       (uid, "Stock Up", code, number))
        index = PrintingIndex(db)
        result = index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True), limit=10)
        self.assertEqual(result["reason"], "variant_evidence_required")
        self.assertEqual({row["card_uuid"] for row in result["candidates"]},
                         {"soa", "stamped", "dated", "promo", "layout", "finish"})
        # A literal database lookup is still distinct from OCR.
        self.matched(index.lookup(Reading("Stock Up", "SOA", "24")), "soa")

    def test_promo_with_unrelated_code_can_reuse_a_block_footer(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        db.execute("ALTER TABLE sets ADD COLUMN set_block TEXT")
        db.execute("ALTER TABLE sets ADD COLUMN set_type TEXT")
        db.execute("ALTER TABLE chaos_cards ADD COLUMN promo_types_json TEXT")
        db.executemany("INSERT INTO sets(set_code,set_block,set_type) VALUES(?,?,?)",
                       [("FRF", "Khans", "expansion"), ("UGIN", "Khans", "promo"),
                        ("M21", "Core", "core")])
        for code in ("FRF", "UGIN", "M21"):
            db.execute("""INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number,promo_types_json)
                          VALUES(?,?,?,?,?)""", (code, "Ugin", code, "1", '["setpromo"]' if code == "UGIN" else None))
        index = PrintingIndex(db)
        for code, symbols in (("FRF", ()), ("", ("FRF",))):
            result = index.lookup(Reading("Ugin", code, "001/185", symbol_codes=symbols, printed_footer=True))
            self.assertEqual(result["reason"], "variant_evidence_required")
            self.assertEqual({row["set_code"] for row in result["candidates"]}, {"UGIN", "FRF"})
        self.matched(index.lookup(Reading("Ugin", "M21", "001", printed_footer=True)), "M21")
        self.matched(index.lookup(Reading("Ugin", "FRF", "001")), "FRF")

    def test_promo_with_multiple_suffixes_requires_separate_evidence(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        db.execute("ALTER TABLE chaos_cards ADD COLUMN promo_types_json TEXT")
        db.execute("ALTER TABLE sets ADD COLUMN release_date TEXT")
        db.execute("INSERT INTO sets(set_code,release_date) VALUES('PSOA','2026-04-01')")
        for number in ("24s", "24s★", "24a"):
            db.execute("""INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number,promo_types_json)
                          VALUES(?,?,?,?,?)""", (number, "Stock Up", "PSOA", number,
                                               '["datestamped"]' if "s" in number else None))
        index = PrintingIndex(db)
        reading = Reading("Stock Up", "SOA", "0024", printed_footer=True)
        self.assertEqual(index.lookup(reading)["candidate_count"], 4)
        with_year = index.lookup(Reading("Stock Up", "SOA", "24", printed_footer=True, stamp_year="2026"))
        self.assertEqual(with_year["reason"], "variant_evidence_required")
        self.assertEqual({row["card_uuid"] for row in with_year["candidates"] if not row["conflicts"]},
                         {"24s", "24s★"})
        self.matched(index.lookup(Reading("Stock Up", "PSOA", "24s★")), "24s★")

    def test_suffix_only_siblings_share_physical_number_but_never_auto_choose(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        for suffix in "abcdef":
            db.execute("INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number) VALUES(?,?,?,?)",
                       ("variant-" + suffix, "Knight of the Kitchen Sink", "UST", "12" + suffix))
        index = PrintingIndex(db)
        result = index.lookup(Reading("Knight of the Kitchen Sink", "UST", "012/216", printed_footer=True), limit=1)
        self.assertEqual(result["reason"], "variant_evidence_required")
        self.assertEqual(result["candidate_count"], 6)
        self.assertEqual(result["candidates"][0]["conflicts"], [])
        self.matched(index.lookup(Reading("Knight of the Kitchen Sink", "UST", "12a")), "variant-a")

    def test_local_printed_name_resolves_to_original_uuid(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        extras = {"soa": (("foil", "nonfoil"), ("Printed Title",))}
        enriched = PrintingIndex(db, extras=extras)
        hit = enriched.lookup(Reading("Printed Title", "SOA", "24"))
        self.matched(hit, "soa")
        self.assertEqual(hit["candidates"][0]["name"], "Stock Up")
        self.assertEqual(hit["candidates"][0]["finishes"], ("foil", "nonfoil"))
        self.assertNotEqual(self.index.lookup(Reading("Printed Title", "SOA", "24"))["status"], "matched")

    def test_title_padded_and_casefolded_fields(self):
        self.matched(self.result(" STock  Up ", "soa", "#0024/127"), "soa")

    def test_no_image_or_network_dependency(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.db"
            db = sqlite3.connect(path)
            populate(db)
            db.commit()
            db.close()
            before = path.read_bytes()
            with patch("socket.socket", side_effect=AssertionError), patch("PIL.Image.open", side_effect=AssertionError):
                index = PrintingIndex.open(path)
                self.matched(index.lookup(Reading("Stock Up", "SOA", 24)), "soa")
            self.assertEqual(before, path.read_bytes())

    def test_card_and_token_ambiguous_even_with_only_one_result_displayed(self):
        result = self.index.lookup(Reading("Angel of Sanctions", "AKH", "1"), limit=1)
        self.assertEqual(result["reason"], "ambiguous_printing")
        self.assertEqual(result["candidate_count"], 2)
        self.assertEqual(len(result["candidates"]), 1)
        self.matched(self.result("Angel of Sanctions", "AKH", "1", is_token=True), "token")
        self.matched(self.result("Angel of Sanctions", "AKH", "1", is_token=False), "card")
        self.matched(self.result("Angel of Sanctions", "TAKH", "1"), "token")

    def test_list_reprint_stays_in_play(self):
        result = self.result("Stock Up", "DFT", "67")
        self.assertEqual(result["reason"], "ambiguous_printing")
        self.assertEqual({c["card_uuid"] for c in result["candidates"]}, {"list", "base"})
        self.matched(self.result("Stock Up", "DFT", "67", list_mark=True), "list")
        self.matched(self.result("Stock Up", "DFT", "67", list_mark=False), "base")
        self.matched(self.result("Stock Up", "PLST", "DFT-67"), "list")

    def test_symbols_keep_all_shared_set_codes(self):
        self.matched(self.result("Stock Up", "", "24", symbol_codes=("SOA",)), "soa")
        self.assertEqual(self.result("Island", "", "45", symbol_codes=("ONE", "TWO"))["status"], "review")
        self.matched(self.result("Island", "ONE", "45", symbol_codes=("ONE", "TWO")), "basic-a")

    def test_conflicts_and_missing_keys(self):
        for r in (self.result("Stock Up", "SOA", "24", symbol_codes=("DFT",)),
                  self.result("Sol Ring", "SOA", "24"), self.result("Stock Up", "XXX", "24"),
                  self.result("Stock Up", "SOA", ""), self.result("Unlisted"),
                  self.result("", "SOA", "24"), self.result("Stock Up", "", "24")):
            self.assertEqual(r["status"], "review", r)
        self.assertEqual(self.result()["status"], "unresolved")
        self.assertEqual(self.result("Zzzzzzzz")["status"], "unresolved")

    def test_fuzzy_guesses_never_auto_match(self):
        for result in (self.result("St0ck Up", "SOA", "24"), self.result("Stock Up", "SOA", "O24")):
            self.assertEqual(result["status"], "review")
            self.assertTrue(result["candidates"][0]["uncertain"])
            self.assertEqual(result["candidates"][0]["card_uuid"], "soa")

    def test_preserve_variant_characters(self):
        self.matched(self.result("Ancestor's Chosen", "10e", "1★"), "star")
        self.matched(self.result("Ancestor's Chosen", "10e", "1"), "normal")
        self.matched(self.result("Æther Burst", "ABC", "0123a"), "suffix")
        self.assertEqual(self.result("Landmark", "ABC", "001")["status"], "review")

    def test_back_face_resolves_to_front(self):
        for name in ("Day", "Night", "Day // Night"):
            result = self.result(name, "DAY", "11")
            self.matched(result, "front")
            self.assertEqual(result["candidate_count"], 1)

    def test_digital_only_excluded_unknown_games_eligible(self):
        self.assertNotIn("digital", {c["card_uuid"] for c in self.result("Stock Up")["candidates"]})
        self.matched(self.result("Stock Up", "SOA", "154"), "alt")

    def test_optional_data_tables_can_be_missing(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        db.execute("DROP TABLE scryfall_default_cards")
        self.matched(PrintingIndex(db).lookup(Reading("Sol Ring", "2ED", "270")), "sol")

    def test_footer_signals_separate_from_identity(self):
        result = identify(self.index, Reading("Stock Up", collector_number="24"),
                          footer="U 0024\nSOA ★ EN   A. Artist\n© 2026")
        self.matched(result, "soa")
        self.assertTrue(result["footer"]["premium_marker"])
        self.assertFalse(parse_footer("234/310 R\nSET • DE")["premium_marker"])
        self.assertIsNone(parse_footer("SOA EN")["premium_marker"])
        self.assertEqual(json.loads(json.dumps(result))["footer"]["language"], "EN")

    def test_conflicting_crops_flagged(self):
        for text in ("U 0024\nDFT • EN", "SOA • EN\nDFT • EN", "SOA • EN\nSOA ★ EN"):
            result = identify(self.index, Reading("Stock Up", "SOA", "24"), footer=text)
            self.assertEqual(result["reason"], "conflicting_readings")


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><path d="M10 90L50 5 90 90Z"/></svg>'


class IconTests(unittest.TestCase):
    def test_unreadable_or_external_symbols_are_skipped(self):
        with patch("socket.socket", side_effect=AssertionError):
            index = SymbolIndex([("BAD", b"bad svg"), ("REF", b'<svg><image href="https://invalid"/></svg>')])
        self.assertEqual(len(index), 0)
        self.assertEqual(index.suggest(Image.new("RGB", (28, 28))), ())

    def test_lookup_with_missing_symbol_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.db"
            db = sqlite3.connect(path)
            populate(db)
            db.execute("INSERT INTO sets VALUES ('SOA','missing.svg')")
            db.commit()
            db.close()
            self.assertEqual(len(SymbolIndex.open(path, [folder])), 0)

    def test_degraded_symbol_with_multiple_codes(self):
        try:
            import cairosvg
        except (ImportError, OSError):
            self.skipTest("Cairo unavailable")
        index = SymbolIndex([("SOA", SVG), ("ALT", SVG)])
        self.assertEqual(len(index), 1)
        self.assertEqual(index.suggest(Image.new("RGB", (45, 45), "white")), ())
        image = Image.new("RGB", (45, 45), "#eee4d8")
        ImageDraw.Draw(image).polygon(((5, 39), (22, 2), (40, 39)), fill="#232323")
        crop = image.filter(ImageFilter.GaussianBlur(.45))
        self.assertEqual(index.suggest(crop), ("ALT", "SOA"))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        populate(db)
        result = identify(PrintingIndex(db), Reading("Stock Up", collector_number="24"),
                          symbol_index=index, symbol_crop=crop)
        self.assertEqual(result["reason"], "symbol_and_text")
        self.assertEqual(result["candidates"][0]["card_uuid"], "soa")



class ConfirmationTests(unittest.TestCase):
    def test_partial_cache_does_not_break_tie_or_download(self):
        from scanner.confirmation import ArtConfirmation
        with tempfile.TemporaryDirectory() as folder:
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            populate(db)
            uid = "00112233-4455-6677-8899-aabbccddeeff"
            db.execute("UPDATE chaos_cards SET card_uuid=? WHERE card_uuid='base'", (uid,))
            result = PrintingIndex(db).lookup(Reading("Stock Up", "DFT", "67"))
            before = json.dumps(result)
            cache = ArtConfirmation(folder)
            card = Image.new("RGB", (240, 340), "#ddd")
            ImageDraw.Draw(card).ellipse((45, 40, 136, 153), fill="#102030")
            self.assertEqual(cache.compare(result, card), {})
            card.save(Path(folder) / f"{uid}_back_ignored.png")
            path = Path(folder) / f"{uid}_single_original.png"
            path.write_bytes(b"invalid")
            cache.discover()
            cache.prepare(result)
            self.assertEqual(cache.compare(result, card), {})
            card.save(path)
            cache.register(path.name)
            with patch("socket.socket", side_effect=AssertionError):
                cache.prepare(result)
            with patch("PIL.Image.open", side_effect=AssertionError):
                self.assertIn(uid, cache.compare(result, card))
                self.assertEqual(cache.compare(result, Image.new("RGB", card.size)), {})
            self.assertEqual(result["reason"], "ambiguous_printing")
            self.assertEqual(before, json.dumps(result))

if __name__ == "__main__":
    unittest.main()
