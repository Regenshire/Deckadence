"""Offline examples for the read-only Commander analysis panels."""
import os
import tempfile
import unittest
from unittest.mock import patch

from commander import brackets, diagnostics, guidance


def card(name, text="", types="Artifact", **fields):
    return dict(dict(oracleId=name, card_name=name, text=text, type_line=types, role="main",
                     legality="legal", quantity=1, produces=[], color_identity_json=[]), **fields)


def leader(name="Leader", text="", **fields):
    return card(name, text, "Legendary Creature", role="commander", **fields)


class ConstructionTests(unittest.TestCase):
    def test_construction_uses_identified_cards_and_actual_quantities(self):
        cards = [leader(color_identity_json=["U"]), card("A", legality="banned"),
                 card("B", legality="not_legal"), card("A", printing="another"),
                 card("Seven Dwarves", "A deck can have up to seven cards named Seven Dwarves.", quantity=7),
                 card("Island", types="Basic Land — Island", produces=["U"], quantity=32),
                 card("Plains", types="Basic Land — Plains", produces=["W"]),
                 card("Unlimited", "A deck can have any number of cards named Unlimited.", quantity=30),
                 card("B", oracleId=None, quantity=5), card("A", layout="token")]
        def findings():
            return {row["title"]:row["indices"] for row in diagnostics.construction(cards)}
        self.assertEqual(findings(), {"Banned in Commander":[1], "Outside Commander":[2],
                                      "Copy limits":[1,3], "Color identity":[6]})
        cards[4]["quantity"] = 8
        self.assertEqual(findings()["Copy limits"], [1,3,4])
        cards[0]["text"] = "Rulebreaker — A deck with this commander can have any land cards."
        self.assertNotIn("Color identity", findings())
        self.assertIn("Special construction", findings())

    def test_specific_pairs_and_combined_identity(self):
        a = leader("A", "Partner with B (Reminder.)", color_identity_json=["W"])
        b = card("B", "Partner with A", "Legendary Creature", role="partner", color_identity_json=["R"])
        self.assertEqual(diagnostics.construction([a,b,card("X",color_identity_json=["R","W"])]), [])
        for first, second, valid in [("Partner with B", "Partner", False), ("Partner", "Partner", True),
                                     ("Partner—Character select", "Partner—Friends forever", False),
                                     ("Partner—Father & son", "Partner—Father & son", True)]:
            a.update(text=first)
            b.update(text=second)
            self.assertEqual(not diagnostics.construction([a,b]), valid)
        a.update(text="Choose a Background")
        b.update(type_line="Legendary Enchantment — Background",text="")
        self.assertEqual(diagnostics.construction([a,b]), [])
        a.update(text="Doctor’s companion")
        b.update(type_line="Legendary Creature — Time Lord Doctor")
        self.assertEqual(diagnostics.construction([a,b]), [])
        b.update(type_line="Legendary Creature — Time Lord Doctor Wizard")
        self.assertEqual(diagnostics.construction([a,b])[0]["title"], "Commander pairing")

    def test_front_face_and_special_commanders(self):
        eligible = diagnostics._eligible
        self.assertFalse(eligible(card("Ship", types="Legendary Artifact — Spacecraft")))
        self.assertTrue(eligible(card("Ship", types="Legendary Artifact — Spacecraft",power="4",toughness="3")))
        self.assertTrue(eligible(card("Vehicle", types="Legendary Artifact — Vehicle")))
        self.assertTrue(eligible(card("Walker", "Walker can be your commander.")))
        self.assertFalse(eligible(card("Flip", faces_json=[dict(type_line="Land",oracle_text=""),
                                                           dict(type_line="Legendary Creature")])))

    def test_companion_restriction_does_not_ban_lutri_in_the_deck(self):
        otter = card("Lutri", oracleId="158a6225-a246-4fd6-aa57-0df8067b4383")
        self.assertEqual(diagnostics.construction([leader(),otter]), [])
        self.assertIn("banned as a companion",diagnostics.companion_notes(otter,[leader()],[])[0])


class OracleEvidenceTests(unittest.TestCase):
    def test_land_denial_examples_and_unrelated_effects(self):
        hits = ["Destroy all lands.", "Destroy all artifacts, creatures, and lands.",
                "Return all lands to their owners' hands.", "Nonbasic lands are Mountains.",
                "Players can't untap more than one land during their untap steps.",
                "Whenever an opponent taps a land for mana, that land doesn't untap during its controller's next untap step.",
                "Each player sacrifices four lands of their choice."]
        misses = ["Destroy target land.", "Destroy all nonland permanents.",
                  "Return all land cards from your graveyard to the battlefield.",
                  "Destroy all permanents except for artifacts and lands.",
                  "This land doesn't untap during your untap step.",
                  "Exile all other permanents you control.", "Destroy all Swamps you control.",
                  "Tap target land. That land doesn't untap during its controller's next untap step.",
                  "Lands are Forests in addition to their other types."]
        result = diagnostics.patterns([card(str(i),s) for i,s in enumerate(hits+misses)])
        self.assertEqual([(r["kind"],r["rule"]) for r in result], [("land",s) for s in hits])

    def test_conditional_and_opponent_turns(self):
        examples = ["Take an extra turn after this one.", "−7: Take two extra turns after this one.",
                    "Whenever you attack, you may take an extra turn after this one.",
                    "Each opponent takes an extra turn.", "If a player would take an extra turn, skip it instead.",
                    "There is an additional combat phase.", "Skip your next turn.",
                    "You control target opponent during that player's next turn. After that turn, that player takes an extra turn."]
        result = diagnostics.patterns([card(str(i),s) for i,s in enumerate(examples)])
        self.assertEqual([(r["index"],r["kind"],r["conditional"]) for r in result],
                         [(0,"turn",False), (1,"turn",True), (2,"turn",True)])


class RulesTests(unittest.TestCase):
    def test_pinned_limits_and_delayed_catalog(self):
        expected = {oid:k for oid,(_,k) in brackets.GAME_CHANGERS.items() if k}
        self.assertEqual(len(expected),59)
        self.assertEqual(sum(old for old,_ in brackets.GAME_CHANGERS.values()),53)
        cards = [card("Tomb",oracleId="23467047-6dba-4498-b783-1ebc4f74b8c2"),
                 card("Biorhythm",oracleId="447de961-106c-4189-83ce-ca63d487e1cd"),
                 card("Drain",oracleId="74d3277a-38e5-4732-afed-084a56148f20")]
        result = brackets.compare(cards,expected,{})
        self.assertFalse(result["catalogChanged"])
        self.assertEqual(result["added"],[2])
        self.assertEqual(result["removed"],[1])
        self.assertEqual(result["fast"],[0])
        self.assertEqual(result["previous"]["over"],[1,2])
        self.assertEqual(result["current"]["over"],[1,2,3])
        # A later category move in the card feed cannot rewrite either edition.
        expected[cards[0]["oracleId"]] = "advantage"
        result["catalogChanged"] = True
        self.assertEqual(brackets.compare(cards,expected,{}),result)
        for category,count,above in [("fastmana",3,3),("fastmana",4,4),("tutor",3,2),
                                     ("tutor",4,3),("tutor",6,3),("tutor",7,4)]:
            oid = next(k for k,v in expected.items() if v==category)
            edition = brackets.compare([card(oid,quantity=count)],expected,{})["current"]
            self.assertEqual(edition["over"],list(range(1,above+1)))

    def test_update_monitor_ignores_navigation_and_keeps_last_success(self):
        section = "Commander Brackets Overview " + "Game Changers "*30
        page = "<div>"+section+"</div>Latest Products"
        news = "/en/news/announcements/commander-brackets-beta-update-december-14-2026"
        later = "/en/news/announcements/commander-brackets-beta-update-march-8-2027"
        self.assertEqual(guidance.fingerprint(page),guidance.fingerprint("New menu"+page+"footer"))
        with tempfile.TemporaryDirectory() as root, patch.object(guidance.paths,"DATA_ROOT_DIR",root), \
                patch.object(guidance,"BASELINE",guidance.fingerprint(page)), \
                patch.object(guidance,"_read",side_effect=[news,page,later,page.replace("Game","Changed Game"),news,"incomplete"]) as read:
            guidance.refresh("test")
            self.assertFalse(guidance.status()["changed"])
            guidance.refresh("test")
            self.assertEqual(read.call_count,2)
            os.utime(guidance._path(),(0,0))
            guidance.refresh("test")
            last = guidance.status()
            self.assertTrue(last["changed"])
            self.assertEqual(last["published"],"2027-03-08")
            os.utime(guidance._path(),(0,0))
            with self.assertRaises(ValueError):
                guidance.refresh("test")
            self.assertEqual(guidance.status(),last)
