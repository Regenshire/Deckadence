"""Offline contract tests for Deck Analysis reference data."""
import gzip
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from db import analysis_catalog as catalog


def card(oid, qty=1, role="main", layout="normal"):
    return dict(oracleId=oid, quantity=qty, role=role, layout=layout)


def piece(oid, qty=1, commander=False):
    return dict(card=dict(oracleId=oid, name=oid.upper()), quantity=qty,
                mustBeCommander=commander, zoneLocations=["B"], battlefieldCardState="untapped")


def variant(key, *pieces, **updates):
    item = dict(id=key, status="OK", legalities={"commander": True}, uses=list(pieces),
                identity="WU", requires=[], description="Use the ability.\nRepeat.",
                manaNeeded="{W}", notablePrerequisites="Another card in hand.",
                produces=[{"feature": {"name": "Infinite life"}}])
    item.update(updates)
    return item


def combos(*rows):
    return BytesIO(gzip.compress(json.dumps(dict(variants=rows, aliases=[])).encode()))


def tags():
    roots = {name for names in catalog.ROLE_ROOTS.values() for name in names}
    tree = {
        "protection": ["protects-self", "protects-team"],
        "tutor": ["tutor-land", "tutor-to-hand", "tutor-from-opponent", "tutor-creature"],
        "tutor-land": ["fetch", "tutor-land-basic"],
        "removal": ["sweeper", "spot-removal"],
        "ramp": ["mana-rock"],
    }
    links = {"protects-self": ["stone"], "mana-rock": ["stone"], "protects-team": ["team"],
             "fetch": ["heath"], "tutor-land-basic": ["birth"], "tutor-to-hand": ["birth", "search"],
             "tutor-creature": ["search"], "tutor-from-opponent": ["steal"], "sweeper": ["wipe"],
             "removal": ["wipe"], "spot-removal": ["witch"]}
    roots.update(k for children in tree.values() for k in children)
    rows = [dict(type="oracle", slug=k, id=k, child_ids=tree.get(k, []),
                 taggings=[{"oracle_id": oid} for oid in links.get(k, [])]) for k in sorted(roots)]
    return BytesIO(gzip.compress("\n".join(map(json.dumps, rows)).encode()))


class AnalysisCatalogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        location = patch.object(catalog.paths, "DATA_ROOT_DIR", temp.name)
        location.start()
        self.addCleanup(location.stop)

    def index(self, name, data):
        path = catalog.index_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        with db:
            (catalog._combos if name == "spellbook" else catalog._tags)(db, data)
            db.execute("CREATE TABLE metadata (stamp TEXT)")
            db.execute("INSERT INTO metadata VALUES ('2026-12-20')")
        return db

    def test_oracle_tag_ancestry_and_exclusions(self):
        self.index("oracle-tags", tags())
        cards = [card(k) for k in ("stone", "team", "birth", "heath", "search", "steal", "wipe", "witch", "none")]
        snapshot = dict(isCommander=False, cards=cards + [dict(unknown=True)])
        catalog.enrich(snapshot)
        roles = {c["oracleId"]: c["roleTags"] for c in cards}
        self.assertEqual(roles["stone"], {"Ramp": ["mana-rock"]})
        self.assertEqual(roles["team"], {"Protection": ["protects-team"]})
        self.assertEqual(roles["birth"], {"Land search": ["tutor-land-basic"]})
        self.assertEqual(roles["heath"], {"Land search": ["fetch"]})
        self.assertIn("Tutors", roles["search"])
        self.assertEqual(roles["steal"], {})
        self.assertEqual(roles["wipe"], {"Board wipes": ["sweeper"]})
        self.assertEqual(roles["witch"], {"Interaction": ["spot-removal"]})
        self.assertEqual(roles["none"], {})
        self.assertNotIn("roleTags", snapshot["cards"][-1])
        self.assertNotIn("combos", snapshot)
        self.assertEqual(snapshot["tagsUpdated"], "2026-12-20")

    def test_combo_requirements_and_only_commander_legal_published_variants(self):
        pair = [piece("a"), piece("b")]
        self.index("spellbook", combos(
            variant("pair", *pair), variant("leader", piece("a", commander=True), piece("b")),
            variant("need", *pair, requires=[dict(template={"name": "A free spell"}, quantity=2)]),
            variant("third", *pair, piece("c")), variant("two-extra", *pair, piece("d", 2)),
            variant("other-colors", *pair, piece("e"), identity="R"),
            variant("lone", piece("a"), piece("c")),
            variant("invalid", *pair, legalities={"commander": False}),
            variant("unreleased", *pair, spoiler=True), variant("draft", *pair, status="DRAFT"),
            variant("unidentified", *pair, dict(card=dict(name="?", oracleId=None)))))
        snapshot = dict(isCommander=True, cards=[card("a"), card("b"), card("c", layout="token")], identity="WU")
        catalog.enrich(snapshot)
        found = snapshot["combos"]
        self.assertEqual(found["identified"], 2)
        self.assertEqual(found["includedCount"], 1)
        line = found["included"][0]
        self.assertEqual(line["id"], "pair")
        self.assertEqual(line["pieces"][0]["states"], ["untapped"])
        self.assertEqual(line["pieces"][1]["zones"], ["B"])
        self.assertEqual(line["mana"], "{W}")
        self.assertEqual(line["results"], ["Infinite life"])
        self.assertEqual(line["prerequisites"], ["Another card in hand."])
        self.assertEqual(found["conditionalCount"], 2)
        self.assertEqual(found["conditional"][0]["wrongZone"], ["A"])
        self.assertEqual(found["conditional"][1]["requires"][0]["quantity"], 2)
        self.assertEqual(found["missingCount"], 1)
        self.assertEqual(found["missing"][0]["missing"], {"c": 1})
        snapshot["cards"] = [card("a", role="partner"), card("b"), card("c"), card("d"), card("d")]
        catalog.enrich(snapshot)
        self.assertEqual({v["id"] for v in snapshot["combos"]["included"]},
                         {"pair", "leader", "third", "two-extra", "lone"})

    def test_two_card_setup_is_distinct_from_a_self_contained_pair(self):
        a,b = piece("a"),piece("b")
        for item in (a,b):
            item.pop("battlefieldCardState")
        db = self.index("spellbook", combos(
            variant("standalone",a,b,notablePrerequisites=""),
            variant("equipment",a,b,notablePrerequisites="A attached to B."),
            variant("starter",a,b,notablePrerequisites="You have a way to gain life."),
            variant("opponent",a,b,notablePrerequisites="An opponent controls a creature."),
            variant("zone",dict(a,zoneLocations=["G"]),b,notablePrerequisites=""),
            variant("extra",dict(a,quantity=2),b,notablePrerequisites="")))
        result = catalog._lookup_combos(db,[card("a",2),card("b")],"WU")
        self.assertEqual(result["pairCount"],1)
        self.assertEqual(result["pairs"], [{"ids": ["a", "b"], "variant": "standalone"}])
        self.assertEqual({v["id"]:v["pairType"] for v in result["included"]},
                         dict(standalone="pair",equipment="pair",starter=None,
                              opponent="opponent",zone="setup",extra=None))

        self.assertEqual(result["setupPairs"], [])
        self.assertEqual(result["opponentPairs"], [])

    def test_summary_classifies_each_pair_once_and_keeps_setup_beyond_display_limit(self):
        a, b, c, d = [piece(name) for name in "abcd"]
        for part in (a, b, c, d):
            part.pop("battlefieldCardState")
        db = self.index("spellbook", combos(
            *[variant("simple-%03d" % i, a, b, notablePrerequisites="") for i in range(151)],
            variant("other", c, a, notablePrerequisites="An opponent has a card in hand."),
            variant("needs-state", a, c, notablePrerequisites="The room is unlocked."),
            variant("needs-opponent", d, a, notablePrerequisites="An opponent controls a land."),
            variant("wrong-zone", dict(c, mustBeCommander=True), d, notablePrerequisites=""),
            variant("three", a, b, c, notablePrerequisites="")))
        result = catalog._lookup_combos(db, [card(v) for v in "abcd"], "WU")
        self.assertEqual(len(result["included"]), 150)
        self.assertEqual(result["pairCount"], 1)
        self.assertEqual(result["setupPairs"], [{"ids": ["a", "c"], "variant": "needs-state"}])
        self.assertEqual(result["opponentPairs"], [{"ids": ["a", "d"], "variant": "needs-opponent"}])
        self.assertEqual(result["conditionalCount"], 1)
        self.assertEqual(result["includedCount"], 155)

    def test_extra_spell_in_hand_never_qualifies_for_a_two_card_bracket(self):
        a, b = piece("a"), piece("b")
        db = self.index("spellbook", combos(
            variant("explicit", a, b, notablePrerequisites="You have an additional instant or sorcery card in hand with mana value 4 or less and valid targets as applicable."),
            variant("implicit", a, b, notablePrerequisites="You have an instant or sorcery card in hand with mana value 4 or less."),
            variant("another", a, b, notablePrerequisites="You have another spell.")))
        def spell(key, mv):
            return dict(card(key), role="main", type_line="Instant", mana_cost="{U}", mana_value=mv)
        named = [spell("a", 2), spell("b", 2)]
        empty = catalog._lookup_combos(db, named, "WU")
        self.assertEqual((empty["includedCount"], empty["conditionalCount"]), (0,3))
        more = [spell("c",4), spell("d",5), dict(spell("e",1), role="commander"),
                dict(spell("f",1), type_line="Land"), dict(spell("g",1),type_line="Creature")]
        found = catalog._lookup_combos(db, named + more, "WU")
        self.assertEqual(found["pairCount"], 0)
        self.assertFalse(found["setupPairs"])
        self.assertEqual(found["includedCount"], 3)
        for line in found["included"]:
            self.assertIsNone(line["pairType"])
            expected = ["c","d","g"] if line["id"] == "another" else ["c"]
            self.assertEqual(line["extraSpell"]["ids"], expected)

    def test_spell_history_is_separate_from_card_count(self):
        clauses = [
            ("You have cast at least three spells this turn.", "priorCasts", 3),
            ("Storm count at least 4.", "storm", 4),
            ("You have a storm count of at least two.", "storm", 2),
            ("You've cast an instant or sorcery spell with mana value 1 or greater this turn.", "priorCasts", 1),
            ("At least 3 other spells have already been cast this turn.", "priorCasts", 3),
            ("You have cast at least two instant and/or sorcery spells this turn.", "priorCasts", 2),
            ("You have cast at least three instants and/or sorceries this turn.", "priorCasts", 3),
            ("Untapped.\nYou have cast 6 spells this turn.", "priorCasts", 6),
            ("You have an additional castable sorcery.", "spell", None),
            ("There is an instant spell on the stack.", "spell", None),
            ("You control at least two other creatures.", "resource", None),
            ("You have a way to draw a card.", "resource", None),
            ("An unusual starter condition.", "unknown", None),
        ]
        db = self.index("spellbook", combos(*[
            variant(str(i), piece("a"), piece("b"),
                    **{("easyPrerequisites" if i%2 else "notablePrerequisites"):clause})
            for i,(clause,_,_) in enumerate(clauses)]))
        found = catalog._lookup_combos(db, [card("a"),card("b")], "WU")
        self.assertEqual(found["includedCount"], len(clauses))
        self.assertEqual(found["pairs"]+found["setupPairs"], [])
        for line in found["included"]:
            clause, kind, n = clauses[int(line["id"])]
            with self.subTest(clause=clause):
                self.assertIsNone(line["pairType"])
                self.assertEqual(line["setupRequirement"]["kind"], kind)
                self.assertEqual(line["setupRequirement"].get("count"), n)
                self.assertNotIn("extraSpell",line)

    def test_cast_conditions_do_not_shadow_independent_legal_pairs(self):
        a,b,c,d = (piece(x) for x in ("alpha","beta","gamma","delta"))
        db = self.index("spellbook", combos(
            variant("storm", a, b, notablePrerequisites="You have cast at least three spells this turn."),
            variant("ordinary", a, b, notablePrerequisites="You have enough mana to cast ALPHA."),
            variant("negative", b, c, notablePrerequisites="You have not cast an instant or sorcery spell this turn."),
            variant("compound", a, c, notablePrerequisites="You have enough mana to cast ALPHA and an additional spell."),
            variant("state", dict(c,battlefieldCardState="Storm count at least 4."),d,notablePrerequisites=""),
            variant("mana", a, d, notablePrerequisites="",manaNeeded="{U} plus enough mana to cast the additional instant or sorcery.")))
        found = catalog._lookup_combos(db,[card(x) for x in ("alpha","beta","gamma","delta")],"WU")
        self.assertEqual({v["variant"] for v in found["setupPairs"]}, {"ordinary","negative"})
        self.assertFalse(found["pairs"])
        self.assertEqual({v["id"] for v in found["included"] if v["setupRequirement"]},
                         {"state","storm","compound","mana"})

    def test_multiple_supporting_cards_are_physical_slots(self):
        db = self.index("spellbook", combos(
            variant("creatures", piece("a"),piece("b"),
                    notablePrerequisites="You have two creature cards in hand with mana value 4 or less and the mana to cast both of them."),
            variant("reveal",piece("a"),piece("b"),
                    notablePrerequisites="You have at least three artifact cards in hand.",
                    description="Reveal three artifact cards from your hand.")))
        # A named ingredient cannot count a second time. Independent
        # quantities can be in one row or split between two printings.
        main = [dict(card("a"),type_line="Artifact Creature",mana_cost="{1}",mana_value=1),card("b")]
        rock = dict(card("c"),type_line="Artifact Creature",mana_cost="{4}",mana_value=4)
        expensive = dict(rock,oracleId="d",mana_value=5,type_line="Creature")
        land = dict(card("l"),type_line="Artifact Land",mana_cost="",mana_value=0)
        partial = catalog._lookup_combos(db, main+[rock,expensive,land],"WU")
        self.assertEqual((partial["includedCount"],partial["conditionalCount"]),(0,2))
        for copies in ([rock,rock],[dict(rock,quantity=2)]):
            found = catalog._lookup_combos(db, main+copies+[land,expensive], "WU")
            self.assertEqual(found["pairs"]+found["setupPairs"],[])
            extra = {v["id"]:v["extraSpell"] for v in found["included"]}
            self.assertEqual(extra["creatures"]["ids"], ["c"])
            self.assertEqual(extra["creatures"]["quantity"], 2)
            self.assertEqual(extra["creatures"]["available"], 2)
            self.assertFalse(extra["creatures"]["inHandOnly"])
            self.assertTrue(extra["reveal"]["inHandOnly"])
            self.assertEqual(extra["reveal"]["quantity"],3)
            self.assertEqual(extra["reveal"]["ids"],["c","l"])
            self.assertEqual(extra["reveal"]["available"],3)

    def test_spell_in_hand_is_distinct_from_an_earlier_or_opposing_cast(self):
        def starter(text):
            return catalog.extra_spell(dict(prerequisites=[text]))
        for clause in ("An instant or sorcery spell in hand.",
                       "You have an additional instant and/or sorcery card in hand.",
                       "You have at least one other instant or sorcery card in hand that can be cast this turn."):
            self.assertEqual(starter(clause)["kind"], "instant or sorcery")
        for clause in ("You have an instant card in your graveyard.",
                       "An opponent has a spell in hand.",
                       "You have cast at least three spells this turn.",
                       "If desired, you have an additional instant in hand.",
                       "You have another spell on the stack.",
                       "You have a spell in hand with mana value equal to the number of counters.",
                       "You have an additional castable sorcery."):
            self.assertIsNone(starter(clause),clause)
        both = starter("You have an enchantment creature card in hand.")
        spell = dict(card("f"),type_line="Enchantment Creature",mana_cost="{W}",mana_value=1)
        self.assertTrue(catalog._starter_matches(spell,both))
        self.assertFalse(catalog._starter_matches(dict(spell,type_line="Enchantment"),both))

    def test_named_copy_needs_own_ability_and_legal_subject(self):
        c = dict(card("clone"),type_line="Creature",text="You may have this creature enter as a copy of any creature on the battlefield.")
        other = dict(card("other"),type_line="Creature")
        db = self.index("spellbook",combos(
            variant("general",piece("clone"),piece("other"),notablePrerequisites="CLONE is a copy of OTHER."),
            variant("state",dict(piece("clone"),battlefieldCardState="as a copy of OTHER"),piece("other"),notablePrerequisites=""),
            variant("extra",piece("clone"),piece("other"),notablePrerequisites="CLONE is a copy of OTHER.\nYou have cast another spell this turn.")))
        def matches(a,b):
            data = catalog._lookup_combos(db,[a,b],"WU")
            return {v["id"] for v in data["included"] if v["pairType"]}
        self.assertEqual(matches(c,other),{"general","state"})
        self.assertFalse(matches(c,dict(other,type_line="Artifact")))
        self.assertFalse(matches(c,dict(other,type_line="Legendary Creature")))
        self.assertFalse(matches(dict(c,text="Create a token that's a copy of target creature."),other))
        self.assertFalse(matches(dict(c,text="You may have this creature enter as a copy of any creature an opponent controls."),other))
        self.assertFalse(matches(dict(c,text=c["text"]+"\nAs an additional cost to cast this spell, sacrifice a land."),other))

    def test_aliases_cannot_hide_outside_setup(self):
        source = piece("partner")
        source["card"]["name"] = "Courier, Captain of the Guard"
        a=dict(card("partner"),type_line="Legendary Creature — Elf",power="2")
        b=dict(card("other"),type_line="Creature",text="Mutate {3}{G}")
        db = self.index("spellbook",combos(
            variant("ordinary",source,piece("other"),notablePrerequisites="Courier does not have summoning sickness."),
            variant("mutate",source,dict(piece("other"),battlefieldCardState="on top of Courier"),notablePrerequisites=""),
            variant("threshold",source,piece("other"),notablePrerequisites="Courier has power 4 or greater."),
            variant("third",source,piece("other"),notablePrerequisites="Courier attached to an additional creature."),
            variant("short",source,piece("other"),notablePrerequisites="You have a number of cards in hand that is above your maximum hand size.")))
        def matches(a,b):
            data=catalog._lookup_combos(db,[a,b],"WU")
            short=next(v for v in data["included"] if v["id"]=="short")
            self.assertEqual(short["setupRequirement"]["kind"],"resource")
            return {v["id"] for v in data["included"] if v["pairType"]}
        self.assertEqual(matches(a,b),{"ordinary","mutate"})
        self.assertEqual(matches(dict(a,type_line="Legendary Creature — Human"),b),{"ordinary"})
        self.assertEqual(matches(a,dict(b,text="Flying")),{"ordinary"})
        self.assertEqual(matches(dict(a,power="5"),b),{"ordinary","mutate","threshold"})
        self.assertEqual(matches(dict(a,type_line="Creature"),b),set())

    def test_choices_require_printed_ability_and_complete_clauses(self):
        db=self.index("spellbook",combos(
            variant("type",piece("source"),piece("other"),notablePrerequisites="Ally chosen with SOURCE."),
            variant("piece",dict(piece("source"),battlefieldCardState='with "Wizard" chosen'),piece("other"),notablePrerequisites=""),
            variant("third",piece("source"),piece("other"),notablePrerequisites="Ally chosen with SOURCE.\nYou have another castable creature."),
            variant("first",piece("source"),piece("other"),notablePrerequisites="You have not activated SOURCE's exhaust ability.")))
        def matches(text):
            src=dict(card("source"),text=text)
            data=catalog._lookup_combos(db,[src,card("other")],"WU")
            return {v["id"] for v in data["included"] if v["pairType"]}
        self.assertEqual(matches("As this enchantment enters, choose a creature type."),{"type","piece","first"})
        self.assertEqual(matches("Whenever a creature enters, draw a card."),{"first"})

    def test_quantities_and_empty_and_unknown_lists(self):
        db = self.index("spellbook", combos(variant("copies", piece("a", 2), piece("b"))))
        for cards in ([], [dict(unknown=True)], [card("a", 2)]):
            result = catalog._lookup_combos(db, cards, "WU")
            self.assertEqual(result["includedCount"] + result["missingCount"], 0)
        matched = catalog._lookup_combos(db, [card("a"), card("b")], "WU")
        self.assertEqual(matched["missing"][0]["missing"], {"a": 1})
        self.assertEqual(catalog._lookup_combos(db, [card("a", 2), card("b")], "WU")["includedCount"], 1)

    def test_streaming_and_truncation(self):
        item = variant("large", piece("a"), piece("b"), notes="a" * 300000)
        raw = json.dumps({"variants": [item, item], "aliases": {}})
        self.assertEqual(list(catalog.variants(StringIO(raw))), [item, item])
        for bad in ("{}", raw[:-2], raw[:300000]):
            with self.assertRaises(ValueError):
                list(catalog.variants(StringIO(bad)))

    def test_unavailable_index_and_incomplete_refresh(self):
        snapshot = dict(isCommander=True, identity="WU", cards=[card("a")])
        with patch.object(catalog.requests, "get", side_effect=AssertionError("unexpected upload")):
            catalog.enrich(snapshot)
        self.assertNotIn("combos", snapshot)
        self.assertNotIn("roleTags", snapshot["cards"][0])
        self.assertEqual(list(self.root.iterdir()), [])
        out = catalog.index_path("spellbook")
        out.parent.mkdir()
        out.write_bytes(b"previous cache")
        with self.assertRaises(ValueError):
            catalog.build_index("spellbook", combos(variant("small", piece("a"), piece("b"))), "new")
        self.assertEqual(out.read_bytes(), b"previous cache")
        self.assertEqual(list(out.parent.iterdir()), [out])
        self.index("oracle-tags", tags())
        with self.assertLogs(catalog.LOG, level="WARNING"):
            catalog.enrich(snapshot)
        self.assertIn("tagsUpdated", snapshot)
        self.assertNotIn("combos", snapshot)
