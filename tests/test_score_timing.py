"""Independent enumeration checks for the optional Deck Analysis turn projections."""
from collections import Counter
from itertools import combinations
from math import comb
from unittest import TestCase

from commander import score_timing as timing


class TimingTests(TestCase):
    def test_mana_matches_sequenced_draws_with_shared_costs(self):
        # Four lands, two identical one-mana spells, a two, a three and two blanks.
        deck = [None]*4 + [1, 1, 2, 3, 99, 99]
        costs = ((1, 2), (2, 1), (3, 1))
        for turn in (2, 3, 4):
            for prior in (True, False):
                for need in (0, 1, 2):
                    hits = total = 0
                    for hand in combinations(range(len(deck)), 2+turn):
                        for last in hand:
                            total += 1
                            lands = sum(deck[i] is None for i in hand)
                            spells = sorted(deck[i] for i in hand if deck[i] is not None)
                            earlier = min(turn-1, lands - (deck[last] is None))
                            if (earlier if prior else min(lands, turn)) < 2:
                                continue
                            if len(spells) < need or any(v == 99 for v in spells[:need]):
                                continue
                            if sum(spells[:need]) + (0 if prior else 2) <= min(turn, lands):
                                hits += 1
                    self.assertAlmostEqual(hits/total,
                        timing._mana(10, 4, turn, 2, costs, need, prior, opening=2))

    def test_no_double_use_of_spell_and_no_missing_lands(self):
        self.assertEqual(timing._hands(7, 6, ((1, 1),), 5, 2), 0)
        self.assertEqual(timing._hands(7, 7, ((2, 2),), 3, 2), 0)
        self.assertEqual(timing._hands(7, 7, ((2, 2),), 4, 2), 1)
        self.assertEqual(timing._mana(99, 0, 5, 1), 0)
        self.assertEqual(timing._mana(99, 37, 4, 4, prior=True), 0)
        self.assertAlmostEqual(timing._mana(99, 37, 5, 4, prior=True),
                               timing._mana(99, 37, 4, 4))

    def test_all_pieces_including_repeated_copies(self):
        for draws in range(11):
            actual = 0
            for hand in combinations("AAABBCDEFG", draws):
                n = Counter(hand)
                actual += n["A"] >= 2 and n["B"] >= 1
            self.assertAlmostEqual(timing._pieces(10, ((3, 2), (2, 1)), draws), actual/comb(10, draws))
        self.assertAlmostEqual(timing._pieces(99, ((1, 1), (1, 1)), 14), 14*13/(99*98))
        self.assertEqual(timing._pieces(99, ((1, 2),), 14), 0)

    def test_combo_skips_opponent_and_missing_and_counts_commander_once(self):
        leader = dict(oracleId="c", quantity=1)
        part = dict(oracleId="x", quantity=1)
        line = dict(pieces=[leader, part])
        s = dict(combos=dict(included=[dict(line, pairType="opponent"), dict(line, missing={"x":1}),
                                       dict(line, wrongZone=["c"]), line, line]))
        found = timing._combos(s, [part, dict(oracleId="filler", quantity=98)], [leader])
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["index"], found[0]["inZone"]), (3, 1))
        self.assertAlmostEqual(found[0]["chances"][-1], 15/99)

    def test_three_piece_line_requires_a_distinct_eligible_starter(self):
        a, b, c, d = [dict(oracleId=k, quantity=1) for k in "abcd"]
        line = dict(pieces=[a,b], extraSpell=dict(ids=["a","c","d","d"]))
        snapshot = dict(combos=dict(included=[line]))
        rows = timing._combos(snapshot, [a,b,c,d,dict(oracleId="x",quantity=95)], [])
        self.assertEqual(rows[0]["count"], 3)
        self.assertAlmostEqual(rows[0]["chances"][0], (comb(97,7)-comb(95,7))/comb(99,9))
        self.assertFalse(timing._combos(snapshot, [a,b], []))

    def test_two_names_do_not_estimate_completion_with_a_storm_threshold(self):
        a,b = [dict(oracleId=k, quantity=1) for k in ("a","b")]
        one = dict(pieces=[a,b],setupRequirement=dict(kind="priorCasts",count=3))
        library = [a,b,dict(oracleId="x",quantity=97)]
        snap = dict(combos=dict(included=[one]))
        self.assertEqual(timing._combos(snap,library,[]), [])
        snap["combos"]["included"].append(dict(pieces=[a,b],pairType="pair"))
        self.assertEqual([v["index"] for v in timing._combos(snap,library,[])],[1])

    def test_combo_probabilities_count_every_additional_physical_slot(self):
        a,b = [dict(oracleId=k,quantity=1) for k in ("a","b")]
        library=[a,b,dict(oracleId="c",quantity=2),dict(oracleId="d",quantity=1),dict(oracleId="x",quantity=94)]
        lines=[dict(pieces=[a,b],extraSpell=dict(ids=["b","c","c","d"],quantity=q)) for q in (1,2,3,4)]
        rows=timing._combos(dict(combos=dict(included=lines)),library,[])
        self.assertEqual([v["count"] for v in rows],[3,4,5])
        for q,row in enumerate(rows,1):
            expected=sum(comb(3,k)*comb(94,9-2-k) for k in range(q,4))/comb(99,9)
            self.assertAlmostEqual(row["chances"][0],expected)

    def test_unsupported_and_front_face_costs(self):
        self.assertIsNone(timing._cost(dict(mana_value=3, mana_cost="{X}{3}")))
        self.assertIsNone(timing._cost(dict(mana_value=0, mana_cost="")))
        self.assertEqual(timing._cost(dict(mana_value=6, faces_json=[dict(mana_value=2, mana_cost="{1}{U}")])), 2)
        self.assertIsNone(timing.timeline(dict(cards=[]), {}))
        self.assertIsNone(timing.timeline(dict(cards=[dict(role="main", quantity=100)]), {}))

    def test_haste_and_reserve_use_the_right_timing(self):
        leader = dict(oracleId="cmd", card_name="Leader", role="commander", quantity=1, type_line="Legendary Creature",
                      mana_value=3, mana_cost="{3}", text="Haste\nWhenever you cast your second spell each turn, draw a card.")
        spell = dict(oracleId="one", card_name="One", role="main", quantity=1, type_line="Enchantment",
                     mana_value=1, mana_cost="{W}", text="Flash\nEnchant creature", keywords=["Flash"])
        s = dict(cards=[leader, spell, dict(spell, oracleId="two", keywords=[], type_line="Instant"),
                        dict(spell, quantity=97, oracleId="l", type_line="Basic Land")], combos={})
        evidence = dict(evidence={"stack":["two"], "protect":["one"]})
        def rows():
            return {r["kind"]: r for r in timing.timeline(s,evidence)["sections"][0]["rows"]}
        a = rows()
        self.assertEqual(a["cast"]["chances"], a["attack"]["chances"])
        self.assertEqual(a["reserve"]["count"], 2)
        self.assertEqual(a["reserve"]["chances"][1], 0)
        self.assertGreater(a["reserve"]["chances"][2], 0)
        self.assertEqual(a["double"]["chances"][1], 0)
        self.assertGreater(a["double"]["chances"][2], 0)
        leader["text"] = "Other creatures you control have haste."
        self.assertEqual(rows()["attack"]["chances"][1], 0)
