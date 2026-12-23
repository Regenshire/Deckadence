"""Exercise local what-if scoring with a synthetic card catalog and real model."""
from contextlib import closing
from copy import deepcopy
import sqlite3
from unittest import TestCase
from unittest.mock import patch

from commander import diagnostics, score_trial
from test_local_scoring import fixture


class ScoreTrialTests(TestCase):
    def setUp(self):
        self.deck = fixture()
        self.deck["commander"] = "Sample 0"
        for c in self.deck["cards"]:
            c.update(printing=c["oracleId"], color_identity_json=["U"])
        for i in (0, 1, 2):
            self.deck["cards"][i]["type_line"] = "Legendary Creature"
        self.deck["cards"][2]["color_identity_json"] = []
        self.rows = [{key: c[key] for key in ("printing", "quantity", "role")}
                     for c in self.deck["cards"]]

    def test_search_legal_cards_and_one_printing_per_name(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE card_gameplay(oracle_id, card_name, mana_value, type_line,
                    color_identity_json, has_paper_printing, commander_legality);
                CREATE TABLE card_gameplay_printings(oracle_id, scryfall_id);
                CREATE TABLE chaos_cards(card_uuid, scryfall_id);
                INSERT INTO card_gameplay VALUES
                    ('1','Counterspell',2,'Instant','["U"]',1,'legal'),
                    ('2','Old Counterspell',2,'Instant','[]',1,'banned'),
                    ('3','New Counterspell',2,'Instant','[]',0,'legal');
                INSERT INTO card_gameplay_printings VALUES
                    ('1','a'),('1','b'),('2','c'),('3','d');
                INSERT INTO chaos_cards VALUES ('4','A'),('1','b'),('2','c'),('3','d');
                PRAGMA query_only=ON;
            """)
            hits = score_trial.find_cards(db, "  COUNTER  ")
            self.assertEqual([(c["uuid"], c["identity"]) for c in hits], [("1", ["U"])])
            self.assertEqual(score_trial.find_cards(db, "%%"), [])
            for invalid in [None, " ", "a", "a"*121, []]:
                with self.assertRaises(ValueError):
                    score_trial.find_cards(db, invalid)

    def test_validate_rows_before_resolving_any_card(self):
        with patch.object(score_trial.analysis, "snapshot") as resolve:
            for bad in (None, [], self.rows[:-1], self.rows*2, ["card"]*100,
                        *[[dict(self.rows[0], **change)] + self.rows[1:] for change in
                          ({"quantity":True}, {"quantity":0}, {"quantity":2}, {"role":"extra"},
                           {"printing":""}, {"printing":42})]):
                with self.assertRaises(ValueError):
                    score_trial.compare(None, 7, dict(cards=bad, remove=0))
            for bad in (None, -1, 100, False, "0"):
                with self.assertRaises(ValueError):
                    score_trial.compare(None, 7, dict(cards=self.rows, remove=bad))
            resolve.assert_not_called()

    def test_card_swap_uses_catalog_not_submitted_attributes(self):
        new = deepcopy(self.deck)
        new["cards"][7].update(printing="replacement", oracleId="counter", card_name="Counterspell",
                               text="Counter target spell.", type_line="Instant", mana_value=2,
                               roleTags={"Interaction":["counter"]})
        self.rows[7].update(text="Counter target spell.", power=10)
        submitted = deepcopy(self.rows)
        calls = []

        def resolve(db, deck_id, payload):
            calls.append(deepcopy(payload["entries"]))
            return (self.deck, new)[len(calls)-1]

        with patch.object(score_trial.analysis, "snapshot", side_effect=resolve):
            result = score_trial.compare(None, 7, dict(cards=self.rows, remove=7, add="replacement"))
        self.assertEqual(self.rows, submitted)
        self.assertEqual([i for i in range(100) if calls[0][i]!=calls[1][i]], [7])
        self.assertEqual(calls[0][7], dict(cardUuid="7", role="main", filtered=False))
        self.assertEqual(calls[1][7]["cardUuid"], "replacement")
        self.assertGreater(result["after"]["interaction"], result["before"]["interaction"])
        self.assertEqual(result["after"]["name"], "Counterspell")

    def test_legal_commander_exchange_preserves_all_cards(self):
        self.assertEqual(score_trial.commander_choices(self.deck["cards"]), {"0":[1]})
        trial = deepcopy(self.deck)
        trial["cards"][0]["role"] = "main"
        trial["cards"][1]["role"] = "commander"
        trial["commander"] = "Sample 1"
        with patch.object(score_trial.analysis, "snapshot", side_effect=[self.deck, trial]) as build:
            result = score_trial.compare(None, 7, dict(cards=self.rows, remove=0, promote=1))
            entries = build.call_args.args[2]["entries"]
        self.assertEqual([r["cardUuid"] for r in entries], [c["printing"] for c in self.rows])
        self.assertEqual([r["role"] for r in entries], [c["role"] for c in trial["cards"]])
        self.assertEqual(result["after"]["commander"], "Sample 1")
        self.assertEqual(self.deck["cards"][0]["role"], "commander")
        for invalid in (0, 2, 3, True, -1):
            with patch.object(score_trial.analysis, "snapshot", return_value=self.deck):
                with self.assertRaisesRegex(ValueError, "eligible commander"):
                    score_trial.compare(None, 7, dict(cards=self.rows, remove=0, promote=invalid))

    def test_response_includes_stack_targets_and_weight(self):
        after = deepcopy(self.deck)
        after["cards"][4].update(printing="other", oracleId="new", type_line="Instant",
            text="Counter target spell, activated ability, or triggered ability.")
        with patch.object(score_trial.analysis, "snapshot", side_effect=[self.deck, after]):
            result = score_trial.compare(None, 7, dict(cards=self.rows, remove=4, add="other"))
        self.assertIsNone(result["before"]["response"])
        response = result["after"]["response"]
        self.assertTrue(response["abilities"])
        self.assertEqual(response["weight"], result["after"]["weight"])
        self.assertEqual(response["method"], "counter")

    def test_reject_illegal_same_or_stale_cards(self):
        for edits, message in [({}, "same card"), (dict(oracleId="other", color_identity_json=["G"]),
                                                   "Color identity")]:
            after = deepcopy(self.deck)
            after["cards"][4].update(printing="other", **edits)
            after["construction"] = diagnostics.construction(after["cards"])
            with patch.object(score_trial.analysis, "snapshot", side_effect=[self.deck, after]):
                with self.assertRaisesRegex(ValueError, message):
                    score_trial.compare(None, 7, dict(cards=self.rows, remove=4, add="other"))
        self.rows[4]["printing"] = "no longer present"
        with patch.object(score_trial.analysis, "snapshot", return_value=self.deck):
            with self.assertRaisesRegex(ValueError, "data changed"):
                score_trial.compare(None, 7, dict(cards=self.rows, remove=4, add="other"))
