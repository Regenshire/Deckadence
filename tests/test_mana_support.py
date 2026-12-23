"""Local payment and conditional-access checks, with independent hand enumeration."""
from itertools import combinations
from math import comb
from unittest import TestCase

from commander import local_scoring as score
from commander.mana_support import can_help, classify, funded_hands, payment, usable
from commander.strategy_support import land_access
from test_local_scoring import fixture


def rock(text, mv=2):
    return classify(text.lower(), "artifact", mv, "{2}")


def example():
    data = fixture()
    leader, source, spell = data["cards"][:3]
    leader.update(mana_value=4, mana_cost="{3}{U}", type_line="Legendary Creature", colors=["U"])
    source.update(mana_value=2, mana_cost="{U}{R}", type_line="Creature",
                  text="Instant and sorcery spells you cast cost {1} less to cast.",
                  roleTags={"Ramp":["cost-reducer-instant-sorcery"]})
    spell.update(mana_value=4, mana_cost="{3}{U}", type_line="Instant", colors=["U"])
    return data, leader, source, spell


class ManaSourceTests(TestCase):
    def test_net_positive_and_fast(self):
        self.assertEqual(rock("{1}, {T}: Add {W}{U}.").budget, 2)
        self.assertIsNone(rock("{1}, {T}: Add one mana of any color.").budget)
        self.assertFalse(rock("{1}, {T}: Add {W}{U}.").fast)
        self.assertTrue(rock("{T}: Add {C}{C}.", 1).fast)
        self.assertTrue(rock("Add {B}{B}{B}.", 1).fast)
        self.assertFalse(rock("This artifact enters tapped.\n{T}: Add {C}{C}.", 1).fast)
        self.assertFalse(rock("Whenever an opponent discards a land card, add {B}{B}.", 1).fast)
        self.assertFalse(rock("{T}: Add {G}. If you control a creature, add {G}{G} instead.", 1).fast)

    def test_land_search_activation_kicker_and_variable_cost(self):
        self.assertEqual(rock("{2}, {T}, Sacrifice this artifact: Search your library for a basic land card, put it onto the battlefield tapped.", 1).budget, 2)
        self.assertIsNone(rock("Search your library for a basic land card and put it into your hand.").budget)
        self.assertIsNone(rock("Search your library for a nonland card, put it onto the battlefield.").budget)
        self.assertEqual(rock("Multikicker {2}\nThis enters with a charge counter for each kick.\n{T}: Add {C} for each charge counter.", 0).budget, 2)
        self.assertIsNone(classify("{t}: add {c}.", "artifact", 0, "{X}").budget)

    def test_search_needs_a_legal_land(self):
        data, _, source, _ = example()
        source.update(text="Search your library for a Forest card, put it onto the battlefield, then shuffle.")
        cards = data["cards"]
        self.assertEqual(payment(cards, 1, 99).coverage, 0.)
        cards[-1]["type_line"] = "Land \u2014 Forest Island"
        self.assertEqual(payment(cards, 1, 99).ability.budget, 2)
        source["text"] = "Search your library for a basic Forest card, put it onto the battlefield."
        self.assertIsNone(payment(cards, 1, 99).ability.budget)
        cards[-1]["type_line"] = "Basic Land \u2014 Forest"
        self.assertEqual(payment(cards, 1, 99).ability.budget, 2)

    def test_storage_recursion_filter_and_opponent_land_dont_ramp(self):
        data, _, src, _ = example()
        for text in ("You don't lose unspent red mana as steps and phases end.",
                     "Return target permanent card with mana value 3 or less from your graveyard to the battlefield.",
                     "{1}, {T}: Add one mana of any color."):
            src["text"] = text
            self.assertFalse(score._ramp(src))
        src.update(text="Exile target creature. Its controller may search their library for a basic land card.",
                   roleTags={"Ramp":["land-ramp"],"Interaction":["spot-removal"]})
        self.assertFalse(score._ramp(src))
        self.assertIn("1", score.evaluate(data)["evidence"]["spot"])

    def test_setup_and_other_modes(self):
        for text in ("Whenever this creature attacks, add {R}{R}.",
                     "You may play an additional land this turn.",
                     "Whenever you discard a card, create a Treasure token. (It has \"{T}: Add {U}.\")",
                     "{T}: Add {G} for each +1/+1 counter on this creature.",
                     "{T}: Add {W}. Spend this mana only to cast an Angel spell."):
            self.assertIsNone(rock(text).budget)
        self.assertEqual(rock("{T}: Add {C}.\n{T}: Add {W}. Spend this mana only to cast an Angel spell.").budget,2)

    def test_reducer_covers_real_spells_and_no_self_payment(self):
        data, leader, src, spell = example()
        cards = data["cards"]
        pay = payment(cards, 1, 99)
        self.assertEqual(pay.targets, {"2"})
        self.assertAlmostEqual(pay.coverage, 13/98)
        self.assertEqual(usable(cards, {1:pay}, 1, leader, 1, 4), 0)
        self.assertEqual(usable(cards, {1:pay}, 2, leader, 3, 4), 1)
        self.assertEqual(usable(cards, {1:pay}, 2, leader, 4, 4), 0)
        self.assertEqual(usable(cards, {1:pay}, 2, leader, 5, 4), 0)
        spell["mana_cost"] = "{U}{U}{U}{U}"
        self.assertEqual(payment(cards, 1, 99).coverage, 0.)
        src["text"] = "Green spells you cast cost {1} less to cast."
        spell.update(mana_cost="{3}{U}", color_identity_json=["U","G"])
        self.assertEqual(payment(cards, 1, 99).coverage, 0.)
        src["text"] = "Blue spells you cast cost {1} less to cast."
        pay = payment(cards, 1, 99)
        self.assertTrue(can_help(pay,leader,spell,4,4))
        self.assertEqual(pay.coverage, 1.)
        self.assertEqual(pay.leaders, (leader["card_name"],))
        self.assertIn(spell["oracleId"], pay.targets)

    def test_one_treasure_cannot_pay_both_shortfalls(self):
        data, leader, src, spell = example()
        src["text"] = "When this creature enters, create a Treasure token."
        pay = payment(data["cards"], 1, 99)
        self.assertTrue(can_help(pay,leader,spell,4,3))
        self.assertFalse(can_help(pay,leader,spell,4,4))

    def test_restricted_producer_targets_and_command_zone(self):
        data, leader, src, spell = example()
        src["text"] = "{1}, {T}: Add two mana in any combination of colors. Spend this mana only to cast Dragon spells or activate abilities of Dragons."
        cards = data["cards"]
        leader.update(type_line="Legendary Creature \u2014 Dragon")
        pay = payment(cards, 1, 99)
        self.assertTrue(can_help(pay,leader,spell,4,-1))
        self.assertFalse(can_help(pay,leader,spell,4,4))
        self.assertFalse(pay.accepts(spell))
        src.update(role="commander")
        self.assertEqual(usable(cards, {1:pay}, 2, leader, 4, 2), 0)

    def test_weight_and_commander_support_follow_actual_spell_type(self):
        data, leader, src, spell = example()
        leader.update(text="Whenever you cast your second spell each turn, draw a card.")
        spell.update(text="You may cast it without paying its mana cost.")
        first = score.evaluate(data)
        self.assertAlmostEqual(first["rampSources"]["1"]["weight"], 13/98, places=6)
        self.assertEqual(first["rampSources"]["1"]["matches"], 1)
        self.assertAlmostEqual(first["commanderSupport"]["2"]["access"], land_access(99,37,4,0), places=4)
        leader.update(mana_value=3, mana_cost="{2}{U}")
        second = score.evaluate(data)
        self.assertAlmostEqual(second["commanderSupport"]["2"]["access"], land_access(99,37,4,1), places=4)
        spell.update(type_line="Creature")
        third = score.evaluate(data)
        self.assertEqual(third["rampSources"]["1"]["weight"], 0.)
        self.assertEqual(third["roleWeights"]["1"], 1.)
        self.assertLess(third["speed"], second["speed"])


class FundingProbabilityTests(TestCase):
    def test_joint_hands_match_independent_enumeration(self):
        # Three payoffs, four restricted producers, an unrestricted rock and two blanks.
        masks = (0b011, 0b110, 0b001, 0b011)
        for available in (1, 3, 5, 7):
            for n in range(11):
                exact = 0
                for hand in combinations(range(10), n):
                    hits = sum(1 << i for i in hand if i < 3) & available
                    if hits and (7 in hand or any(hits & masks[i-3] for i in hand if 3 <= i < 7)):
                        exact += 1
                self.assertEqual(funded_hands(10,n,available,1,masks), exact)

    def test_pressure_includes_compatible_pairs_once(self):
        # With seven lands in play only an eight-mana payoff with the right
        # producer works. Exactly one compatible source and payoff must appear.
        expected = sum(comb(37,n)*comb(60,12-n) for n in range(7,13))/comb(99,14)
        self.assertAlmostEqual(score._pressure_access(99,37,[8,8],[],restricted=[(2,1)]),expected)
        self.assertEqual(score._pressure_access(99,37,[8,8],[],restricted=[(2,0)]),0)
        self.assertEqual(score._pressure_access(99,37,[8,8],[],restricted=[(7,1)]),0)
