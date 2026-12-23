"""Offline coverage of the real Deck Builder import, report and PDF boundaries."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from flask import Flask
from PIL import Image

from commander import arcmind, credentials, edh, library, profile, printing, scrycheck
from commander.browser import BrowserUnavailable
from commander.routes import register_commander_routes
from db import analysis_catalog, database, deckdb, externaldeckdb
from external_decks.core import ExternalDeck, ExternalDeckCard, ExternalDeckSearchPage, ExternalDeckSummary


REPORT = """100 total cards imported
Deck Overview
Power Level
0.86 / 10
Efficiency
8.82 / 10
Score
215 / 1000
Tipping Point
2
Average Playability
100.0%
Your Bracket: 1
Your Bracket Details"""
OWNER = "ExamplePlayer"
PROFILE = "https://moxfield.com/users/" + OWNER
URL = "/deck-builder/commander"
LEADER = "Thalia, Guardian of Thraben"
MAIN = "1 Vryn Wingmare\n98 Plains"
ARC_LABELS = ["Power Level 2.4 / 10", "Bracket 4 of 5", "Bracket 1", "Bracket 4",
              "Overall power level: 2.4. Speed: 5.0 / 10; Consistency: 1.0 / 10; "
              "Interaction: 1.0 / 10; Resilience: 1.0 / 10; Win Condition: 1.0 / 10"]
ARC_DETAILS = "SCORE\nB1\nRESTRICTIONS\nB4\nINTENTION\nHigh-Power"


def summary(index, fmt="commander"):
    return ExternalDeckSummary("moxfield", f"public-{index}", f"https://moxfield.com/decks/public-{index}",
                               f"Deck {index}", fmt, author=OWNER)


def scry_result(**fields):
    data = dict(deckHash="1234567812345678", deckUrl="https://scrycheck.com/deck/1234567812345678",
                commanders=[LEADER], totalCardCount=99, uniqueCardCount=2, incomplete=False, importWarnings=[],
                powerLevel=dict(level=2.7, interval=dict(low=2.4, high=3.0)), scoringVersion="test",
                bracket=dict(number=4, basis=dict(explanation="Test restriction.")),
                vectors=dict(velocity=35, consistency=30, interaction=25, efficiency=60, lethality=20),
                winSpeed=dict(display="Typical T10"))
    return dict(data, **fields)


class SourceTests(unittest.TestCase):
    def test_bracket_notes_only_show_provider_marked_reasons(self):
        self.assertEqual(arcmind.violations(
            "1 RULE VIOLATED\n🚫\nNo mass land denial!\nArmageddon\n✅\nNo game changer cards"),
            ["No mass land denial · Armageddon"])
        self.assertEqual(arcmind.violations("No explicit restrictions\n✅\nNo game changer cards"), [])
        details = edh.bracket_details([
            ("STRONG", "Recommended Bracket: 4\nMinimum Bracket: 3"),
            ("STRONG", "⚠️ Example restriction"), ("LI", "Example card"), ("STRONG", "Other"), ("LI", "unrelated")])
        self.assertEqual(details, dict(recommendedBracket=4, minimumBracket=3,
                                       restrictions=["Example restriction · Example card"]))
        self.assertEqual(edh.bracket_details([("STRONG", "Your bracket is 3")]), {})

    def test_analysis_links_only_accept_verified_provider_addresses(self):
        arc = "https://arcmind.cards/analysis?d=123456abcdef"
        sc = scry_result()["deckUrl"]
        for provider, good, other in (("arcmind", arc, sc), ("scrycheck", sc, arc)):
            def link(url, checked=True):
                return library.analysis_url(dict(provider=provider, scores=dict(deckUrl=url, checked=checked)))
            self.assertEqual(link(good), good)
            self.assertFalse(link(good, False))
            for invalid in (other, None, "javascript:alert(1)", good + "&next=https://elsewhere.example",
                            good.replace(".com/", ".com.example/").replace(".cards/", ".cards.example/")):
                self.assertFalse(link(invalid))

    def test_scrycheck_requires_complete_provider_report_for_these_cards(self):
        def extract(**fields):
            return scrycheck.extract(scry_result(**fields), [LEADER], edh.card_counts(LEADER, MAIN))
        report = extract()
        self.assertEqual((report["power"], report["bracket"], report["lethality"], report["high"],
                          report["winSpeed"], report["explanation"]), (2.7, 4, 20, 3, "Typical T10", "Test restriction."))
        self.assertNotIn("deckUrl", extract(deckUrl="https://other.example/"))
        for invalid in (dict(incomplete=True), dict(importWarnings=["skipped"]), dict(totalCardCount=98),
                        dict(uniqueCardCount=3), dict(commanders=["Other"]), dict(bracket={"number":6}),
                        dict(vectors={}), dict(powerLevel=dict(level=11)), dict(deckHash="../other")):
            with self.subTest(invalid=invalid), self.assertRaises(edh.ReportError):
                extract(**invalid)

    @patch.dict(os.environ, SCRYCHECK_API_KEY="fixture-key")
    @patch.object(scrycheck.requests, "request")
    def test_scrycheck_bearer_and_cached_results(self, request):
        request.return_value.status_code = 200
        data = scry_result(freshness=dict(scoringVersionCurrent=True))
        request.return_value.json.return_value = dict(success=True, data=data)
        result = scrycheck.analyze(LEADER, MAIN)
        self.assertEqual(request.call_args.args, ("POST", scrycheck.API + "/analyze"))
        self.assertEqual(request.call_args.kwargs["json"], dict(commanders=[LEADER], deckList=MAIN))
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer fixture-key")
        self.assertFalse(request.call_args.kwargs["allow_redirects"])
        self.assertNotIn("fixture-key", json.dumps(result))
        self.assertEqual(scrycheck.analyze(LEADER, MAIN, previous=result)["bracket"], 4)
        self.assertEqual(request.call_args.args, ("GET", scrycheck.API + "/decks/" + result["deckHash"]))
        scrycheck.analyze(LEADER, MAIN, previous=result, force=True)
        self.assertTrue(request.call_args.kwargs["json"]["forceRefresh"])

    @patch.dict(os.environ, SCRYCHECK_API_KEY="fixture-key")
    @patch.object(scrycheck, "_retry_at", 0)
    @patch.object(scrycheck.requests, "request")
    def test_scrycheck_cooldown_and_denied_key(self, request):
        request.return_value.status_code = 401
        with self.assertRaisesRegex(edh.ReportError, "Settings"):
            scrycheck.analyze(LEADER, MAIN)
        request.return_value.status_code = 429
        request.return_value.headers = {"Retry-After":"20"}
        for _ in range(2):
            with self.assertRaisesRegex(edh.ReportError, "paused"):
                scrycheck.analyze(LEADER, MAIN)
        self.assertEqual(request.call_count, 2)

    def test_arcmind_reads_final_bracket_and_requires_complete_axes(self):
        report = arcmind.extract(ARC_LABELS, ARC_DETAILS)
        self.assertEqual((report["power"], report["bracket"], report["scoreBracket"],
                          report["restrictionBracket"], report["winCondition"]), (2.4, 4, 1, 4, 1.0))
        for invalid in (ARC_LABELS[1:], ARC_LABELS[:-1], ARC_LABELS + ["Bracket 3 of 5"],
                        ["Power Level 3.2 / 10", *ARC_LABELS[1:]], [s.replace("5.0", "11.0") for s in ARC_LABELS],
                        [s.replace("Bracket 4 of 5", "Bracket 6 of 5") for s in ARC_LABELS]):
            with self.assertRaises(edh.ReportError):
                arcmind.extract(invalid, ARC_DETAILS)

    def test_arcmind_matches_quantity_and_partner_and_detects_dropped_cards(self):
        partner = "Thrasios, Triton Hero"
        leader = "Tymna the Weaver"
        cards = "97 Plains\n1 Sejiri Shelter // Sejiri Glacier"
        counts = edh.card_counts(leader, cards, partner)
        text = arcmind.deck_text(leader, cards, partner)
        heading = f"Commander: {leader} & {partner}"
        names = [leader, partner, "Sejiri Shelter", "Plains"]
        arcmind.verify(leader, partner, counts, heading, names, text)
        for title, table, returned in ((heading, names[1:], text), (heading, names, text.replace("97", "96")),
                                      ("Commander: " + leader, names, text), (heading, names + [leader], text)):
            with self.assertRaises(edh.ReportError):
                arcmind.verify(leader, partner, counts, title, table, returned)

    def test_only_explicit_provider_values(self):
        values = edh.extract(REPORT)
        self.assertTrue(values.pop("checked"))
        self.assertEqual(values, dict(power=.86, efficiency=8.82, score=215, tipping=2, playable=100, bracket=1))
        self.assertEqual(edh.extract(REPORT.replace("0.86", "9.8"))["bracket"], 1)
        for field in ("100 total", "Power Level", "Your Bracket:", "Score", "Tipping Point", "Efficiency", "100.0%"):
            with self.subTest(field=field), self.assertRaises(edh.ReportError):
                edh.extract(REPORT.replace(field, "NaN%"))

    def test_profile_pagination_and_owner(self):
        provider = Mock(dates={})
        provider.search_decks.side_effect = [
            ExternalDeckSearchPage(tuple(summary(i) for i in range(100)), 1, 100, 2, 101),
            ExternalDeckSearchPage((summary(100, "none"),), 2, 100, 2, 101),
        ]
        result = profile.discover(provider, profile.username(PROFILE + "/?view=decks"))
        self.assertEqual(len(result), 101)
        self.assertEqual(result[-1]["format"], "none")
        self.assertEqual(provider.search_decks.call_args.args[0].author_usernames, (OWNER,))
        provider.get_deck.return_value = ExternalDeck(summary(1), ())
        with self.assertRaises(ValueError):
            profile.fetch_deck(provider, "SomeoneElse", "public-1")
        for link in ("https://example.org/users/foo", "moxfield.com/users/../", "moxfield.com/decks/foo"):
            with self.assertRaises(ValueError):
                profile.username(link)

    def test_moxfield_link_uses_only_a_valid_public_deck_id(self):
        self.assertEqual(profile.deck_url("public-1"), "https://moxfield.com/decks/public-1")
        for value in (None, "", "../unrelated", "https://other.example/deck", "public-1?profile=other"):
            self.assertEqual(profile.deck_url(value), "")


class CommanderTests(unittest.TestCase):
    def setUp(self):
        self.vault = Mock()
        self.vault.get_password.return_value = None
        for p in (patch.dict(os.environ, SCRYCHECK_API_KEY=""), patch.object(credentials, "_vault", return_value=self.vault)):
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cache = patch.object(analysis_catalog.paths, "DATA_ROOT_DIR", tmp.name)
        cache.start()
        self.addCleanup(cache.stop)
        for key, value in {"DATABASE_PATH": str(Path(tmp.name)/"test.db"), "RUNTIME_BASE_DIR": tmp.name,
                           "ALTERNATE_SOURCE_DIR": str(Path(tmp.name)/"art")}.items():
            p = patch.object(database, key, value)
            p.start()
            self.addCleanup(p.stop)
        for func in (deckdb.ensure_deck_schema, externaldeckdb.ensure_external_deck_schema):
            func.cache_clear()
            self.addCleanup(func.cache_clear)
        database.initialize_database()
        library.ensure_schema()
        with closing(database.get_db_connection()) as db, db:
            for i, name in enumerate(("Thalia, Guardian of Thraben", "Plains", "Vryn Wingmare", "The Kami War // O-Kagachi Made Manifest")):
                db.execute("""INSERT INTO chaos_cards(card_uuid,card_name,set_code,collector_number,color_identity_json)
                              VALUES(?,?,'TST',?,'["W"]')""", (str(i+1), name, str(i+1)))
        self.app = Flask(__name__)
        self.app.testing = True
        self.set_overrides = Mock()
        self.compose = Mock()
        self.begin_progress, self.update_progress = Mock(), Mock()
        register_commander_routes(self.app, database.get_config, Mock(), self.set_overrides, self.compose, lambda pdf, name:pdf.getvalue(),
                                  self.begin_progress, self.update_progress)
        self.client = self.app.test_client()
        self.provider = Mock(dates={"public-1":"2025-04-22T12:00:00Z"}, hubs=["Taxes"])
        self.provider.get_deck.return_value = ExternalDeck(summary(1), (
            ExternalDeckCard("Thalia, Guardian of Thraben", 1, "commanders"),
            ExternalDeckCard("Plains", 98, "mainboard"), ExternalDeckCard("Vryn Wingmare", 1, "mainboard"),
            ExternalDeckCard("The Kami War", 1, "sideboard"),
        ), description="Slow down noncreature spells.")
        for p in (patch.object(profile, "ProfileProvider", return_value=self.provider),
                  patch.object(library.Reports, "_worker", lambda self: None)):
            p.start()
            self.addCleanup(p.stop)

    def enable_scorers(self, *providers):
        database.update_config_values({"commander_"+key+"_enabled":"1" for key in providers})

    def test_optional_scorers_require_independent_opt_in_and_local_fallback(self):
        index = self.app.jinja_env.globals["commander_scorers"]
        self.assertEqual(index(), {"local":"Deckadence"})
        initial = self.client.post(URL+"/library", json={}).json
        self.assertEqual(initial["provider"], "local")
        deck = self.client.post(URL+"/paste", json=dict(name="Local", commander=LEADER, text=MAIN)).json["deck"]
        self.assertEqual(deck["provider"], "local")
        path = URL+"/"+deck["id"]
        edh_link = path+"/edh/"+deck["version"]
        self.assertEqual(self.client.get(edh_link).status_code, 403)
        for provider in ("arcmind", "edh"):
            for route in (URL+"/library", path, URL+"/print"):
                response = self.client.post(route, json=dict(provider=provider, refresh=True))
                self.assertEqual(response.status_code, 400)
                self.assertIn("Card Scoring", response.json["error"])
            invalid = dict(action="create", name="Blocked", defaultProvider=provider)
            self.assertEqual(self.client.post(URL+"/lists", json=invalid).status_code, 400)
        self.enable_scorers("arcmind")
        self.assertEqual(list(index()), ["local", "arcmind"])
        data = dict(action="create", name="Saved", defaultProvider="arcmind")
        lid = self.client.post(URL+"/lists", json=data).json["id"]
        self.assertEqual(self.client.post(URL+"/library", json=dict(list=lid)).json["provider"], "arcmind")
        with patch.object(arcmind, "analyze", return_value=arcmind.extract(ARC_LABELS, ARC_DETAILS)):
            library.scan(library.read(deck["id"], provider="arcmind"))
        database.set_config_value("commander_arcmind_enabled", "0")
        self.enable_scorers("edh")
        self.assertEqual(list(index()), ["local", "edh"])
        self.assertEqual(self.client.get(edh_link).status_code, 302)
        opened = self.client.post(URL+"/library", json=dict(list=lid, useListDefault=True, refresh=True)).json
        self.assertEqual(opened["provider"], "local")
        self.assertEqual(opened["lists"][0]["defaultProvider"], "local")
        self.assertNotIn("arcmind", opened["decks"][0]["comparison"])
        self.assertNotIn("arcmind", self.client.post(path+"/analysis",json={}).json["providers"])
        self.assertIn("arcmind", library.read(deck["id"])["reports"])

    def import_deck(self, lid=""):
        result = self.client.post(URL+"/moxfield/deck", json={"url":PROFILE, "publicId":"public-1","list":lid})
        self.assertEqual(result.status_code, 200, result.json)
        return result.json

    def test_analysis_uses_printing_and_oracle_data_without_name_matching(self):
        did = self.import_deck()["id"]
        path = f"{URL}/{did}/analysis"
        # Synthetic category and text make it clear that the snapshot uses this database.
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE chaos_cards SET scryfall_id='test-printing' WHERE card_uuid IN ('1','3')")
            db.execute("UPDATE chaos_cards SET type_line='Basic Land' WHERE card_uuid IN ('2','3')")
            db.execute("""INSERT INTO card_gameplay(oracle_id,card_name,layout,type_line,mana_cost,
                          mana_value,oracle_text,colors_json,color_identity_json,keywords_json,
                          produced_mana_json,legalities_json,commander_legality,has_paper_printing)
                          VALUES ('test-oracle',?,'normal','Legendary Creature — Human','{1}{W}',
                          2,'{T}: Add {W}.','["W"]','["W"]','["First strike"]','["W"]','{}','legal',1)""",
                       (LEADER,))
            db.execute("INSERT INTO card_gameplay_printings VALUES ('test-printing','test-oracle')")
            db.execute("INSERT INTO card_game_changers VALUES ('test-oracle','fastmana')")
            db.execute("""INSERT INTO custom_cards(card_uuid,source_type,local_image_path,created_at_utc)
                          VALUES ('3','local','image','2026')""")
            db.execute("""INSERT INTO deck_cards(deck_id,card_uuid,card_name,deck_zone,quantity,created_at_utc)
                          VALUES (?,'4','The Kami War','sideboard',1,'2026')""", (did,))
        response = self.client.post(path, json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.cache_control.no_store)
        snapshot = response.json
        self.assertEqual(snapshot["identity"], "W")
        self.assertEqual(sum(c["quantity"] for c in snapshot["cards"]), 100)
        leader = snapshot["cards"][0]
        self.assertEqual((leader["role"], leader["category"], leader["text"], leader["produces"]),
                         ("commander", "fastmana", "{T}: Add {W}.", ["W"]))
        custom = next(c for c in snapshot["cards"] if c["printing"] == "3")
        self.assertTrue(custom["unknown"])
        self.assertTrue(custom["custom"])
        self.assertNotIn("category", custom)
        self.assertNotIn("chart", custom)
        basic = next(c for c in snapshot["cards"] if c["printing"] == "2")
        self.assertTrue(basic["unknown"])
        self.assertEqual(basic["chart"]["type_line"], "Basic Land")
        edited = self.client.post(path, json=dict(entries=[
            dict(cardUuid="missing", cardName=LEADER, filtered=False),
            dict(cardUuid="missing", cardName=LEADER, filtered=False),
        ])).json
        self.assertTrue(edited["edited"])
        card, = edited["cards"]
        self.assertEqual((card["quantity"], card["filtered"], card["printingMissing"]), (2, False, True))
        self.assertNotIn("category", card)
        self.assertEqual(self.client.post(path, json={}).json, snapshot)

    def test_companion_candidates_stay_outside_saved_and_unsaved_decks(self):
        did = self.import_deck()["id"]
        path = f"{URL}/{did}/analysis"
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE chaos_cards SET scryfall_id='alt' WHERE card_uuid='4'")
            db.execute("""INSERT INTO card_gameplay(oracle_id,card_name,layout,type_line,
                          oracle_text,color_identity_json,keywords_json,produced_mana_json,
                          legalities_json,commander_legality,has_paper_printing)
                          VALUES ('candidate','Canonical','normal','Legendary Creature',
                          'Companion — Example','[]','["Companion"]','[]','{}','legal',1)""")
            db.execute("INSERT INTO card_gameplay_printings VALUES ('alt','candidate')")
            db.execute("""INSERT INTO deck_cards(deck_id,card_uuid,card_name,deck_zone,quantity,created_at_utc)
                          VALUES (?,'4','Alternate name','sideboard',1,'2026')""",(did,))
        saved = self.client.post(path,json={}).json
        self.assertEqual(saved["companions"][0]["printedName"],"Alternate name")
        self.assertEqual(saved["companions"][0]["card_name"],"Canonical")
        self.assertEqual(sum(c["quantity"] for c in saved["cards"]),100)
        self.assertFalse(saved["edited"])
        unsaved = self.client.post(path,json=dict(entries=[],sideboard=[dict(cardUuid="4")]*2)).json
        self.assertEqual(unsaved["cards"],[])
        self.assertEqual(len(unsaved["companions"]),1)
        self.assertEqual(self.client.post(path,json=dict(entries=[],sideboard=[])).json["companions"],[])
        self.assertEqual(self.client.post(path,json={}).json,saved)

    def test_analysis_only_compares_current_cached_reports_and_preserves_override(self):
        self.enable_scorers("arcmind", "edh")
        did = self.import_deck()["id"]
        path = f"{URL}/{did}/analysis"
        scores = json.dumps(dict(edh=dict(scores=edh.extract(REPORT)),
                                 arcmind=dict(scores=arcmind.extract(ARC_LABELS, ARC_DETAILS)),
                                 scrycheck=dict(scores=scrycheck.extract(scry_result(), [LEADER],
                                                                         edh.card_counts(LEADER, MAIN)))))
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE deck_commander_reports SET scores=?,bracket_override=3 WHERE deck_id=?", (scores, did))
        with patch.object(library.Reports, "public", side_effect=AssertionError("Cannot enqueue a score")):
            saved = self.client.post(path, json={}).json
            self.assertEqual(set(saved["providers"]), {"edh", "arcmind"})
            self.assertEqual(saved["providers"]["arcmind"]["bracket"], 4)
            self.assertEqual(saved["bracketOverride"], 3)
            with patch.dict(os.environ, SCRYCHECK_API_KEY="fixture-key"):
                self.assertIn("scrycheck", self.client.post(path, json={}).json["providers"])
            entries = [dict(cardUuid=c["printing"], cardName=c["card_name"], role=c["role"], filtered=False)
                       for c in saved["cards"] for _ in range(c["quantity"])]
            builder = self.client.post(path, json=dict(entries=entries[::-1])).json
            self.assertFalse(builder["edited"])
            self.assertEqual(builder["providers"], saved["providers"])
            modified = self.client.post(path, json=dict(entries=entries[:-1])).json
            self.assertEqual(modified["providers"], {})
            self.assertEqual(modified["bracketOverride"], 3)
        # The saved deck itself changes before normal report refresh.
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE deck_cards SET quantity=97 WHERE deck_id=? AND card_name='Plains'", (did,))
        self.assertEqual(self.client.post(path, json={}).json["providers"], {})
        with closing(database.get_db_connection()) as db:
            self.assertEqual(db.execute("SELECT scores FROM deck_commander_reports WHERE deck_id=?",
                                        (did,)).fetchone()[0], scores)

    def test_score_trial_is_local_and_read_only(self):
        did = self.import_deck()["id"]
        path = f"{URL}/{did}/score-test"

        def assert_readonly(db, *args):
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            return []

        with patch.object(library, "ensure_schema") as schema, \
                patch.object(library, "analyze") as external, \
                patch("commander.score_trial.find_cards", side_effect=assert_readonly) as search, \
                patch("commander.score_trial.compare", side_effect=assert_readonly) as compare:
            self.assertEqual(self.client.post(path, json=[], headers={}).status_code, 400)
            self.assertEqual(self.client.post(path, json={"query":"ab"},
                             headers={"Sec-Fetch-Site":"cross-site"}).status_code, 403)
            result = self.client.post(path, json={"query":"ab"})
            self.assertEqual(result.json, {"cards":[]})
            self.assertTrue(result.cache_control.no_store)
            search.assert_called_once()
            self.assertEqual(self.client.post(path, json={"cards":[]}).status_code, 200)
            compare.assert_called_once()
            compare.side_effect = ValueError("Invalid card.")
            self.assertEqual(self.client.post(path, json={}).status_code, 400)
            search.side_effect = sqlite3.OperationalError("no such table")
            error = self.client.post(path, json={"query":"ab"})
            self.assertEqual(error.status_code, 503)
            self.assertIn("catalog", error.json["error"])
            schema.assert_not_called()
            external.assert_not_called()

    def test_local_list_default_offline_cache_and_builder_preview(self):
        self.enable_scorers("edh")
        lid = self.client.post(URL+"/lists", json=dict(action="create", name="Local",
                                                       defaultProvider="local")).json["id"]
        did = self.import_deck(lid)["id"]
        path = f"{URL}/{did}/analysis"
        result = self.client.post(URL+"/library", json=dict(list=lid, useListDefault=True)).json
        self.assertEqual(result["provider"], "local")
        with patch.object(library, "analyze", return_value=edh.extract(REPORT)):
            library.scan(library.read(did, provider="edh"))

        def score(snapshot):
            return dict(power=5.1 if snapshot["edited"] else 6.7, bracket=3,
                        modelVersion=library.local_scoring.VERSION, checked="2026-12-21")

        with patch.object(library.local_scoring, "evaluate", side_effect=score), \
                patch.object(library, "analyze") as edh_service, \
                patch.object(arcmind, "analyze") as arc_service, \
                patch.object(scrycheck, "analyze") as scry_service:
            library.scan(library.read(did, provider="local"))
            saved = library.read(did, provider="local")
            self.assertEqual(saved["scores"]["power"], 6.7)
            self.assertEqual(set(saved["reports"]), {"local", "edh"})
            report = self.client.post(path, json={}).json
            self.assertEqual(set(report["providers"]), {"local", "edh"})
            edits = [dict(cardUuid=c["printing"], cardName=c["card_name"], role=c["role"], filtered=False)
                     for c in report["cards"] for _ in range(c["quantity"])]
            preview = self.client.post(path, json=dict(entries=edits[:-1])).json
            self.assertTrue(preview["edited"])
            self.assertEqual(set(preview["providers"]), {"local"})
            self.assertEqual(preview["providers"]["local"]["power"], 5.1)
            self.assertEqual(library.read(did, provider="local")["reports"], saved["reports"])
            for service in (edh_service, arc_service, scry_service):
                service.assert_not_called()
        with patch.object(library.local_scoring, "evaluate", return_value=None):
            self.assertEqual(set(self.client.post(path, json={}).json["providers"]), {"edh"})
        with patch.object(library.local_scoring, "VERSION", -1):
            self.assertEqual(set(library.read(did, provider="local")["reports"]), {"edh"})

    def test_analysis_empty_and_invalid_requests(self):
        path = f"{URL}/{self.import_deck()['id']}/analysis"
        empty = self.client.post(path, json=dict(entries=[], format="Standard")).json
        self.assertEqual(empty["cards"], [])
        self.assertFalse(empty["isCommander"])
        self.assertEqual(empty["providers"], {})
        standard = self.client.post(path, json=dict(format="Standard")).json
        self.assertFalse(standard["commander"])
        self.assertTrue(all(c["role"] == "main" for c in standard["cards"]))
        self.assertEqual(self.client.post(URL+"/0/analysis", json={}).status_code, 404)
        self.assertEqual(self.client.post(path, json={}, headers={"Sec-Fetch-Site":"cross-site"}).status_code, 403)
        for invalid in ("cards", [dict(role="sideboard")], [1], [dict(cardUuid=["bad"])]):
            self.assertEqual(self.client.post(path, json=dict(entries=invalid)).status_code, 400)

    @patch.dict(os.environ, SCRYCHECK_API_KEY="fixture-key")
    def test_multiple_providers_preserve_old_report_and_invalidate_together(self):
        self.enable_scorers("arcmind", "edh")
        did = self.import_deck()["id"]
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE deck_commander_reports SET scores=?,last_attempt=1234 WHERE deck_id=?",
                       (json.dumps(edh.extract(REPORT)), did))
        self.assertEqual(library.read(did, provider="edh")["attempted"], 1234)
        saved = library.read(did, provider="arcmind")
        self.assertEqual(saved["scores"], {})
        sc = library.read(did, provider="scrycheck")
        result = scrycheck.extract(scry_result(), [LEADER], edh.card_counts(LEADER, MAIN))
        with patch.object(scrycheck, "analyze", return_value=result):
            library.scan(sc)
        with patch.object(arcmind, "analyze", return_value=arcmind.extract(ARC_LABELS, ARC_DETAILS)) as arc:
            library.scan(saved)
            self.assertNotIn("Kami", arc.call_args.args[1])
        with patch.object(arcmind, "analyze", side_effect=edh.ReportError("Unavailable")):
            library.scan(saved)
        path = URL+"/"+str(did)
        deck = self.client.post(path, json={"provider":"arcmind"}).json["deck"]
        self.assertEqual(deck["error"], "Unavailable")
        self.assertEqual(deck["scores"]["power"], 2.4)
        self.assertEqual({name:s["power"] for name,s in deck["comparison"].items()},
                         {"edh": .86, "arcmind": 2.4, "scrycheck": 2.7})
        self.assertNotIn("cards", deck)
        self.assertNotIn("reports", deck)
        self.assertEqual(library.read(did, provider="edh")["error"], "")
        self.assertEqual(library.read(did, provider="edh")["scores"]["power"], .86)
        self.assertEqual(library.read(did, edit=("New", "Plan"), provider="scrycheck")["scores"]["power"], 2.7)
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE deck_cards SET quantity=97 WHERE card_name='Plains'")
        with patch.object(arcmind, "analyze", return_value=arcmind.extract(ARC_LABELS, ARC_DETAILS)):
            library.scan(saved)
        for provider in library.PROVIDERS:
            deck = self.client.post(path, json={"provider":provider}).json["deck"]
            self.assertEqual((deck["scores"], deck["comparison"]), ({}, {}))

    def test_queue_uses_provider_and_list_and_skips_unconfigured_scrycheck(self):
        self.enable_scorers("arcmind")
        lid = self.client.post(URL+"/lists",json=dict(action="create",name="One")).json["id"]
        target = self.import_deck(lid)["deck"]["id"]
        second_list = self.client.post(URL+"/lists", json=dict(action="create",name="Two")).json["id"]
        other = self.import_deck(second_list)["deck"]["id"]
        body = dict(refresh=True, provider="arcmind", list=str(lid))
        data = self.client.post(URL+"/library",json=body).json
        self.assertEqual({d["id"]: d["pending"] for d in data["decks"]}, {target:True, other:False})
        for route in ("/library", "/print", "/"+target, "/"+target+"/sync"):
            self.assertEqual(self.client.post(URL+route,json={"provider":"unknown"}).status_code,400)
            self.assertEqual(self.client.post(URL+route,json={"provider":"scrycheck"}).status_code,400)

    def test_provider_link_for_old_score_only_refreshes_that_version(self):
        self.enable_scorers("arcmind")
        first = self.import_deck()["deck"]
        second = self.client.post(URL+"/paste", json=dict(name="Second", commander=LEADER, text=MAIN)).json["deck"]
        path = URL+"/"+first["id"]
        data = dict(provider="arcmind", linkVersion=first["version"], refresh=True)
        result = self.client.post(path, json=data).json["deck"]
        self.assertTrue(result["pending"])
        self.assertFalse(self.client.post(URL+"/"+second["id"], json=dict(provider="arcmind")).json["deck"]["pending"])
        self.assertEqual(self.client.post(path, json=dict(data, linkVersion="stale")).status_code, 409)
        report = dict(arcmind.extract(ARC_LABELS, ARC_DETAILS), deckUrl="https://arcmind.cards/analysis?d=123456abcdef")
        with patch.object(arcmind, "analyze", return_value=report):
            library.scan(library.read(first["id"], provider="arcmind"))
        self.assertEqual(self.client.post(path, json=data).json["deck"]["analysisUrl"], report["deckUrl"])
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE deck_cards SET quantity=97 WHERE card_name='Plains' AND deck_id=?", (first["id"],))
        self.assertEqual(self.client.post(path, json=data).status_code, 409)
        self.assertFalse(self.client.post(path, json=dict(provider="arcmind")).json["deck"]["analysisUrl"])

    def test_edh_link_uses_current_main_deck_only_and_rejects_stale_links(self):
        self.enable_scorers("edh")
        deck = self.import_deck()["deck"]
        path = URL+"/"+deck["id"]+"/edh/"+deck["version"]
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, edh.deck_url(LEADER, library.read(deck["id"])["cards"]))
        self.assertIn("Vryn+Wingmare", response.location)
        self.assertNotIn("Kami", response.location)
        self.assertNotIn(OWNER, response.location)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(self.client.get(path+"stale").status_code, 409)

    @patch.dict(os.environ, SCRYCHECK_API_KEY="fixture-key")
    def test_direct_report_queues_only_one_deck_and_does_not_expose_key(self):
        first = self.import_deck()["deck"]["id"]
        body = dict(name="Other deck", commander=LEADER, text=MAIN)
        second = self.client.post(URL+"/paste", json=body).json["deck"]["id"]
        payload = dict(provider="scrycheck", refresh=True, onlyCurrent=True, current=first)
        response = self.client.post(URL+"/library", json=payload)
        self.assertNotIn(b"fixture-key", response.data)
        self.assertEqual({d["id"]:d["pending"] for d in response.json["decks"]}, {first:True, second:False})
        self.assertEqual(self.client.post(URL+"/"+first,json=payload).json["deck"]["provider"], "scrycheck")

    def test_save_replace_remove_key_and_default_without_disclosing_key(self):
        path = URL + "/scoring-key"
        store = {}
        self.vault.set_password.side_effect = lambda svc, account, key: store.update({(svc, account): key})
        self.vault.get_password.side_effect = lambda svc, account: store.get((svc, account))
        self.vault.delete_password.side_effect = lambda svc, account: store.pop((svc, account))
        for key in ("sc_live_example", "sc_live_replacement"):
            result = self.client.post(path, json=dict(action="save", key=" "+key+" "))
            self.assertEqual(result.json, {"keySource":"vault"})
            self.assertEqual(result.headers["Cache-Control"], "no-store")
            self.assertEqual(credentials.read(), key)
            self.assertNotIn(key.encode(), result.data)
        lid = self.client.post(URL+"/lists", json=dict(action="create",name="Test",defaultProvider="scrycheck")).json["id"]
        response = self.client.post(URL+"/library", json={"list":lid})
        self.assertEqual(response.json["provider"], "scrycheck")
        self.assertNotIn(b"sc_live_", response.data)
        self.assertEqual(self.client.post(path,json={"action":"remove"}).json, {"keySource":""})
        self.assertFalse(store)
        self.assertEqual(self.client.post(URL+"/library", json={"list":lid}).json["provider"], "local")
        self.assertFalse(scrycheck.configured())

    def test_key_is_local_only_and_does_not_leak_on_failure(self):
        path = URL + "/scoring-key"
        data = dict(action="save", key="sc_live_fixture")
        for extra in (dict(headers={"Origin":"https://example.com"}), dict(base_url="http://example.com"),
                      dict(environ_overrides={"REMOTE_ADDR":"192.0.2.42"})):
            self.assertEqual(self.client.post(path, json=data, **extra).status_code, 403)
        for invalid in ("", "wrong", "sc_live_bad key", {}):
            self.assertEqual(self.client.post(path, json=dict(action="save",key=invalid)).status_code, 400)
        with patch.dict(os.environ, SCRYCHECK_API_KEY="managed"):
            self.assertEqual(credentials.source(), "environment")
            self.assertEqual(self.client.post(path, json=data).status_code, 400)
        self.vault.set_password.assert_not_called()
        self.vault.set_password.side_effect = RuntimeError(data["key"])
        result = self.client.post(path, json=data)
        self.assertEqual(result.status_code, 400)
        self.assertNotIn(data["key"].encode(), result.data)
        self.assertFalse(scrycheck.configured())

    def test_meld_faces_keep_deck_identity_and_separate_names(self):
        did = self.import_deck()["id"]
        with closing(database.get_db_connection()) as db, db:
            db.execute("UPDATE chaos_cards SET layout='meld' WHERE card_name='Vryn Wingmare'")
            db.execute("UPDATE deck_cards SET card_name='Bruna, the Fading Light // Brisela, Voice of Nightmares' "
                       "WHERE card_name='Vryn Wingmare'")
        original = library.read(did, provider="edh")
        arc = library.read(did,provider="arcmind")
        self.assertIn("Brisela",original["cards"])
        self.assertIn("Bruna, the Fading Light",arc["cards"])
        self.assertNotIn("Brisela",arc["cards"])
        self.assertEqual(arc["key"],original["key"])

    def test_import_linked_and_editable_no_duplicates(self):
        result = self.import_deck()
        self.assertTrue(result["created"])
        deck = result["deck"]
        self.assertTrue(deck["pending"])
        self.assertEqual(deck["identity"], "W")
        self.assertEqual(deck["updatedOn"], library.display_date("2025-04-22T12:00:00Z"))
        self.assertEqual(deck["count"], 100)
        self.assertEqual(deck["type"], "Taxes")
        self.assertEqual(deckdb.get_deck_by_id(result["id"])["deck_name"], "Deck 1")
        self.assertEqual(self.client.post(URL+"/"+deck["id"], json={"strategy":"Tempo","plan":"Attack."}).status_code, 200)
        again = self.import_deck()
        self.assertFalse(again["created"])
        self.assertEqual(again["deck"]["type"], "Tempo")
        self.assertEqual(self.provider.get_deck.call_count, 2)
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(len(library.all_decks()), 1)

    def test_list_default_is_applied_before_scoring_and_survives_comparisons(self):
        self.enable_scorers("arcmind", "edh")
        endpoint = URL + "/lists"
        a = self.client.post(endpoint, json=dict(action="create", name="A", defaultProvider="arcmind")).json["id"]
        b = self.client.post(endpoint, json=dict(action="create", name="B", defaultProvider="edh")).json["id"]
        target = self.client.post(URL+"/paste", json=dict(name="First", commander=LEADER, text=MAIN,
                                                         list=a, provider="arcmind")).json["deck"]["id"]
        def open_list(lid, **kwargs):
            return self.client.post(URL+"/library", json=dict(list=lid, **kwargs)).json

        result = open_list(a, provider="edh", useListDefault=True, refresh=True)
        self.assertEqual(result["provider"], "arcmind")
        self.assertEqual(result["decks"][0]["provider"], "arcmind")
        temporary = open_list(a, provider="edh")
        self.assertEqual(temporary["provider"], "edh")
        self.assertFalse(temporary["decks"][0]["pending"])
        self.assertEqual(open_list(b, provider="arcmind", useListDefault=True)["provider"], "edh")
        self.assertEqual(open_list(a)["provider"], "arcmind")
        self.client.post(endpoint, json=dict(action="rename", list=a, name="Renamed"))
        current = open_list(a)["lists"][1]
        self.assertEqual((current["defaultProvider"], current["members"]), ("arcmind", [target]))
        self.client.post(endpoint, json=dict(action="rename",list=a,name="Renamed",defaultProvider="edh"))
        self.assertEqual(open_list(a)["provider"], "edh")
        self.client.post(endpoint, json=dict(action="rename",list=a,name="Renamed",defaultProvider=""))
        self.assertEqual(open_list(a, provider="arcmind", useListDefault=True)["provider"], "arcmind")

    @patch.dict(os.environ, SCRYCHECK_API_KEY="")
    def test_notes_and_manual_bracket_survive_lookups_and_restore_automatic(self):
        self.enable_scorers("arcmind", "edh")
        original = self.import_deck()["deck"]
        path = URL+"/"+original["id"]
        pending = library.read(original["id"], provider="arcmind")
        notes = "Try a swap\n<Keep this reminder local> & test"
        saved = self.client.post(path, json=dict(notes=notes, bracketOverride=3)).json["deck"]
        self.assertEqual((saved["bracket"], saved["scores"]), (3, {}))
        self.assertEqual((saved["updatedOn"], saved["version"]), (original["updatedOn"], original["version"]))
        with patch.object(arcmind, "analyze", return_value=arcmind.extract(ARC_LABELS, ARC_DETAILS)) as analyze:
            library.scan(pending)
            self.assertNotIn(notes, str(analyze.call_args))
        with patch.object(library, "analyze", return_value=edh.extract(REPORT)) as analyze:
            library.scan(library.read(original["id"], provider="edh"))
            self.assertNotIn(notes, str(analyze.call_args))
        for provider, bracket in (("arcmind", 4), ("edh", 1)):
            row = self.client.post(URL+"/library", json=dict(provider=provider)).json["decks"][0]
            self.assertEqual((row["notes"], row["bracket"], row["bracketOverride"]), (notes, 3, 3))
            self.assertEqual(row["scores"]["bracket"], bracket)
            self.assertEqual(row["comparison"][provider]["bracket"], bracket)
        auto = self.client.post(path, json=dict(bracketOverride=None, provider="arcmind")).json["deck"]
        self.assertEqual((auto["notes"], auto["bracket"], auto["bracketOverride"]), (notes, 4, None))
        cleared = self.client.post(path, json=dict(notes="", provider="edh")).json["deck"]
        self.assertEqual((cleared["notes"], cleared["bracket"]), ("", 1))

    def test_free_text_report_tag_is_local_and_independent_of_deck_revision(self):
        original = self.import_deck()["deck"]
        path = URL+"/"+original["id"]
        self.assertEqual(original["tag"], "")
        tag = 'Kitchen table <V2> & "Friends"'
        saved = self.client.post(path, json=dict(tag="  "+tag+"  ")).json["deck"]
        self.assertEqual(saved["tag"], tag)
        for key in ("type", "plan", "updatedOn", "version", "scores"):
            self.assertEqual(saved[key], original[key])
        with patch.object(library, "analyze", return_value=edh.extract(REPORT)) as analyze:
            library.scan(library.read(original["id"], provider="edh"))
            self.assertNotIn(tag, str(analyze.call_args))
        row = self.client.post(URL+"/library", json={}).json["decks"][0]
        self.assertEqual(row["tag"], tag)
        cleared = self.client.post(path, json=dict(tag="  ")).json["deck"]
        self.assertEqual(cleared["tag"], "")
        self.assertEqual(cleared["scores"], row["scores"])

    def test_annotations_migrate_existing_reports_and_validate_before_writing(self):
        original = self.import_deck()["deck"]
        path = URL+"/"+original["id"]
        with closing(database.get_db_connection()) as db, db:
            db.execute("ALTER TABLE deck_commander_reports DROP COLUMN bracket_override")
            db.execute("ALTER TABLE deck_commander_reports DROP COLUMN report_tag")
        for invalid in (None, 1, ["Precon"], "x"*41):
            result = self.client.post(path, json=dict(tag=invalid, bracketOverride=4))
            self.assertEqual(result.status_code, 400)
        for invalid in (0, 6, True, False, 2.5, "3", [], {}):
            result = self.client.post(path, json=dict(notes="Invalid", bracketOverride=invalid))
            self.assertEqual(result.status_code, 400)
        for invalid in (None, 1, "x"*4001):
            result = self.client.post(path, json=dict(notes=invalid, bracketOverride=4))
            self.assertEqual(result.status_code, 400)
        migrated = self.client.post(path, json={}).json["deck"]
        self.assertEqual(migrated["tag"], "")
        self.assertEqual((migrated["notes"], migrated["bracketOverride"], migrated["version"]),
                         ("", None, original["version"]))
        self.assertEqual(self.client.post(URL+"/999", json=dict(notes="Missing")).status_code, 404)

    def test_list_default_validation_and_migration(self):
        with closing(database.get_db_connection()) as db, db:
            db.execute("ALTER TABLE deck_commander_lists DROP COLUMN default_provider")
            db.execute("INSERT INTO deck_commander_lists(name) VALUES('Older list')")
        path = URL+"/lists"
        for invalid in ("unknown", [], "scrycheck"):
            r = self.client.post(path, json=dict(action="rename", list="1", name="New", defaultProvider=invalid))
            self.assertEqual(r.status_code, 400)
        original = self.client.post(URL+"/library", json={}).json["lists"][0]
        self.assertEqual((original["name"], original["defaultProvider"]), ("Older list", ""))

    def test_import_into_named_lists_and_refresh_in_place(self):
        def create(name):
            return self.client.post(URL+"/lists",json=dict(action="create",name=name)).json["id"]
        a, b = create("Friday"), create("Saturday")
        first = self.import_deck(a)
        deck_id = first["id"]
        with patch.object(library,"analyze",return_value=edh.extract(REPORT)):
            library.scan(library.read(deck_id))
        library.read(deck_id,edit=("Tempo","My notes"))
        source = self.provider.get_deck.return_value
        self.provider.get_deck.return_value = ExternalDeck(
            replace(source.summary,name="New name"),(source.cards[0],ExternalDeckCard("Plains",99,"mainboard")))
        second = self.import_deck(a)
        self.assertEqual((second["id"],second["status"]),(deck_id,"updated"))
        self.assertEqual(second["deck"]["name"],"New name")
        self.assertEqual(second["deck"]["count"],100)
        self.assertEqual(second["deck"]["plan"],"My notes")
        self.assertEqual(second["deck"]["scores"],{})
        self.assertEqual(self.import_deck(a)["status"],"unchanged")
        self.provider.get_deck.return_value = ExternalDeck(summary(1),(ExternalDeckCard("Missing!",1,"mainboard"),))
        bad = self.client.post(URL+"/moxfield/deck",json={"list":a,"url":PROFILE,"publicId":"public-1"})
        self.assertEqual(bad.status_code,400)
        self.assertEqual(library.read(deck_id)["count"],100)
        self.assertEqual(library.read(deck_id)["name"],"New name")
        data = self.client.post(URL+"/library",json={}).json
        self.assertEqual(data["lists"],[dict(id=a,name="Friday",profiles=[OWNER],members=[str(deck_id)],defaultProvider=""),
                                        dict(id=b,name="Saturday",profiles=[],members=[],defaultProvider="")])
        self.client.post(URL+"/lists",json={"list":a,"action":"delete"})
        self.assertTrue(library.read(deck_id))

    def test_single_sync_uses_exact_linked_deck_even_when_two_copies_exist(self):
        a, b = [self.client.post(URL+"/lists",json=dict(action="create",name=name)).json["id"]
                for name in ("A", "B")]
        other = self.import_deck(a)["id"]
        target = self.import_deck(b)["id"]
        self.assertNotEqual(other, target)
        self.assertTrue(self.client.post(URL+f"/{target}",json={}).json["deck"]["moxfieldLinked"])
        library.read(target,edit=("Local strategy","My notes"))
        self.client.post(URL+f"/{target}",json=dict(notes="Try a swap",bracketOverride=5,tag="Upgraded"))
        source = self.provider.get_deck.return_value
        self.provider.get_deck.return_value = ExternalDeck(
            replace(source.summary,name="Renamed deck"),(source.cards[0],ExternalDeckCard("Plains",99,"mainboard")))
        self.provider.dates["public-1"]="2026-04-01T12:00:00Z"
        with self.app.test_request_context():
            from flask import url_for
            path=url_for("commander.moxfield",operation="deck",deck_id=target)
        self.assertEqual(path, URL+f"/{target}/sync")
        response=self.client.post(path,json={})
        self.assertEqual(response.status_code,200,response.json)
        self.provider.get_deck.assert_called_with("public-1")
        self.provider.search_decks.assert_not_called()
        synced=response.json["deck"]
        self.assertEqual(synced["moxfieldUrl"],"https://moxfield.com/decks/public-1")
        self.assertEqual(response.json["id"],target)
        self.assertEqual(synced["name"],"Renamed deck")
        self.assertEqual(synced["plan"],"My notes")
        self.assertEqual(synced["tag"], "Upgraded")
        self.assertEqual(library.read(other)["tag"], "")
        self.assertEqual((synced["notes"], synced["bracketOverride"], synced["bracket"]), ("Try a swap", 5, 5))
        self.assertEqual(synced["updatedOn"],library.display_date("2026-04-01T12:00:00Z"))
        self.assertEqual(library.read(target)["cards"],"99 Plains")
        self.assertTrue(synced["pending"])
        self.assertEqual(library.read(other)["name"],"Deck 1")
        self.assertEqual((library.read(other)["notes"], library.read(other)["bracketOverride"]), ("", None))
        self.assertEqual(self.client.post(path,json={}).json["status"],"unchanged")
        self.assertEqual(len(library.all_decks()),2)

    def test_single_sync_rejects_missing_and_mismatched_sources(self):
        from external_decks.core import ExternalDeckError
        self.assertEqual(self.client.post(URL+"/999/sync",json={}).status_code,400)
        self.provider.get_deck.assert_not_called()
        deck_id=self.import_deck()["id"]
        path=URL+f"/{deck_id}/sync"
        self.provider.get_deck.return_value=ExternalDeck(summary(2),())
        self.assertEqual(self.client.post(path,json={}).status_code,400)
        self.provider.get_deck.side_effect=ExternalDeckError("Offline")
        self.assertEqual(self.client.post(path,json={}).status_code,502)
        self.assertEqual(library.read(deck_id)["name"],"Deck 1")
        self.assertEqual(library.read(deck_id)["count"],100)
        self.assertEqual(len(library.all_decks()),1)

    def test_text_list_updates_by_title(self):
        lid = self.client.post(URL+"/lists",json=dict(action="create",name="Text")).json["id"]
        data = dict(name="Taxes",commander="Thalia, Guardian of Thraben",text="96 Plains",list=lid)
        first = self.client.post(URL+"/paste",json=data).json
        self.assertFalse(first["deck"]["moxfieldLinked"])
        self.assertEqual(first["deck"]["moxfieldUrl"],"")
        second = self.client.post(URL+"/paste",json=dict(data,text="98 Plains")).json
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["deck"]["count"], 99)

    def test_invalidate_on_deck_change_and_discard_racing_response(self):
        deck_id = self.import_deck()["id"]
        deck = library.read(deck_id, provider="edh")
        with patch.object(library, "analyze", return_value=edh.extract(REPORT)) as fetch:
            library.scan(deck)
            self.assertNotIn("Kami", fetch.call_args.args[1])
            self.assertEqual(library.read(deck_id)["updatedOn"], deck["updatedOn"])
            self.assertEqual(library.read(deck_id, edit=("New","Plan"), provider="edh")["scores"]["power"], .86)
            with closing(database.get_db_connection()) as db, db:
                db.execute("UPDATE deck_cards SET quantity=97 WHERE card_name='Plains'")
            library.scan(deck)
            changed = library.read(deck_id, provider="edh")
            self.assertFalse(changed["eligible"])
            self.assertFalse(changed["scores"])

    def test_non_commander_preserved_and_missing_cards_fail_atomically(self):
        self.provider.get_deck.return_value = ExternalDeck(summary(1,"none"),(ExternalDeckCard("Plains",3,"mainboard"),))
        result = self.import_deck()
        self.assertIsNone(result["deck"])
        self.assertTrue(deckdb.get_deck_by_id(result["id"]))
        self.assertFalse(library.all_decks())
        response = self.client.post(URL+"/paste",json=dict(name="Missing",commander="Thalia, Guardian of Thraben",text="1 Unknown card"))
        self.assertEqual(response.status_code,400)
        self.assertFalse(library.all_decks())

    def test_shared_modal_keeps_order_and_passes_standard_print_settings_and_progress(self):
        self.enable_scorers("arcmind")
        first = self.import_deck()["deck"]["id"]
        second = self.client.post(URL+"/paste", json=dict(name="New", commander=LEADER, text=MAIN)).json["deck"]["id"]
        form = dict(ids=[second, first], provider="arcmind", layout="draw", print_template="us-letter-vertical-9",
                    pdf_cutting_guides=["0","1"], print_card_backs=["0","1"], pdf_render_resolution="high",
                    print_export_progress_id="test-progress", print_export_action="print")
        headers = {"X-Requested-With":"XMLHttpRequest"}
        with patch.object(printing, "render", return_value=BytesIO(b"pdf")) as render:
            response = self.client.post(URL+"/print", data=form, headers=headers)
            self.assertEqual(response.data, b"pdf")
            self.assertEqual([d["id"] for d in render.call_args.args[1]], [second, first])
            self.assertEqual(render.call_args.args[2], "draw")
            self.assertIs(render.call_args.kwargs["progress"], self.update_progress)
            settings = self.set_overrides.call_args.args[0]
            self.assertEqual(settings.getlist("print_card_backs"), ["0","1"])
            self.assertEqual(settings.getlist("pdf_cutting_guides"), ["0","1"])
            self.assertEqual(settings["print_export_progress_id"], "test-progress")
            self.assertEqual(settings["pdf_render_resolution"], "high")
            self.assertTrue(self.set_overrides.call_args.kwargs["card_layout_only"])
            self.client.post(URL+"/print", data=dict(form,layout="back"), headers=headers)
            self.assertEqual(self.set_overrides.call_args.args[0].getlist("print_card_backs"), ["0"])
            self.client.post(URL+"/print", data=dict(form,layout="roster"), headers=headers)
            self.assertEqual(self.begin_progress.call_args.args[0]["print_export_progress_id"], "test-progress")
            error = self.client.post(URL+"/print", data=dict(form,print_template="missing"), headers=headers)
            self.assertEqual((error.status_code, error.mimetype), (400, "text/plain"))
            self.assertEqual(self.client.post(URL+"/print", data=form).status_code, 400)

    @patch.object(printing, "browser_session")
    def test_generated_card_sources_use_existing_real_bleed_compositor(self, session):
        browser = session.return_value.__enter__.return_value
        for layout in ("report", "draw", "back"):
            printing.render(Path(__file__).resolve().parents[1]/"static", [dict(name="Test",art="")],
                            layout, "letter", self.compose, progress=self.update_progress)
            self.assertEqual(browser.new_page.call_args.kwargs["viewport"], {"width":1380,"height":1880})
            self.assertEqual(self.compose.call_args.kwargs["prepared_bleed_mm"], 3)
            self.assertEqual(len(self.compose.call_args.kwargs["prepared_card_paths"]), 1)
            self.assertIn("1 of 1", self.update_progress.call_args.args[2])

    def test_gold_frame_and_top_of_portrait_survive_trim(self):
        # The green strip is at the very top of a tall illustration. A centered
        # cover crop loses it, as does positioning the original art in the bleed.
        with tempfile.TemporaryDirectory() as folder:
            art = Path(folder) / "headroom.svg"
            art.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="670">'
                           '<rect width="600" height="670" fill="#102030"/>'
                           '<rect width="600" height="24" fill="#00ff00"/>'
                           '<rect x="18" y="60" width="12" height="90" fill="red"/>'
                           '<rect x="570" y="60" width="12" height="90" fill="red"/></svg>')
            deck = dict(name="Sample", commander=LEADER, identity="W", image=art.as_uri(),
                        art="", type="", plan="", scores={}, provider="edh")

            def check_card(*args, prepared_card_paths, **kwargs):
                with Image.open(prepared_card_paths[0]) as source:
                    self.assertEqual(source.size, (1380, 1880))
                    card = source.crop((60, 60, 1320, 1820)).convert("RGB")
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    x, y = 630 + dx * 630, 880 + dy * 880
                    line = [card.getpixel((x-dx*i, y-dy*i)) for i in range(1, 50)]
                    self.assertIn((232, 199, 140), line[30:44])
                    self.assertNotIn((232, 199, 140), line[:25])
                self.assertGreater(card.getpixel((630, 78))[1], 220)
                # Narrow color bars must stay sharp immediately inside all three
                # gold lines, without blending into the soft background.
                self.assertGreater(card.getpixel((630, 43))[1], 220)
                for edge, inside in ((43, 55), (1216, 1204)):
                    red = card.getpixel((edge, 240))[0]
                    self.assertGreater(red, 140)
                    self.assertAlmostEqual(red, card.getpixel((inside, 240))[0], delta=10)

            try:
                printing.render(Path(__file__).resolve().parents[1]/"static", [deck], "report", "letter", check_card)
            except BrowserUnavailable as exc:
                self.skipTest(str(exc))

    def test_print_uses_template_and_current_database_content(self):
        self.enable_scorers("arcmind")
        deck = self.import_deck()["deck"]
        with patch.object(printing, "render",return_value=BytesIO(b"pdf")) as render:
            data = dict(ids=[deck["id"]],layout="report",template="us-letter-vertical-9",guides=True)
            response = self.client.post(URL+"/print",json=data)
            self.assertEqual(response.data,b"pdf")
            overrides = self.set_overrides.call_args.args[0]
            self.assertEqual(overrides["print_template"],data["template"])
            self.assertEqual(overrides["pdf_cutting_guides"],"1")
            self.assertEqual(render.call_args.args[1][0]["name"],"Deck 1")
            with patch.object(arcmind, "analyze", return_value=arcmind.extract(ARC_LABELS, ARC_DETAILS)):
                library.scan(library.read(deck["id"], provider="arcmind"))
            self.client.post(URL+"/"+deck["id"], json=dict(notes="Reminder", bracketOverride=2, tag="Custom build"))
            self.client.post(URL+"/print",json=dict(data,provider="arcmind"))
            printed = render.call_args.args[1][0]
            self.assertEqual((printed["provider"], printed["scores"]["power"]), ("arcmind", 2.4))
            self.assertEqual((printed["bracket"], printed["bracketOverride"], printed["scores"]["bracket"]), (2, 2, 4))
            self.assertNotIn("notes", printed)
            self.assertEqual(printed["tag"], "Custom build")
            self.assertNotIn("playable",printed["scores"])
            self.assertEqual(printing.templates()[data["template"]]["trim"],[63,88])
            self.assertEqual(self.client.post(URL+"/print",json=dict(data,template="invalid")).status_code,400)
            self.assertEqual(self.client.post(URL+"/print",json=dict(data,ids=[999])).status_code,400)
