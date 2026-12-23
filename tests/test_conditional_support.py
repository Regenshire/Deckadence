"""Offline tests for commander abilities with more than one requirement."""
from copy import deepcopy
from itertools import combinations
from math import comb
from unittest import TestCase

from commander import conditional_support as rules, local_scoring, score_timing
from test_local_scoring import fixture


EXCHANGE = ("+2: Discard up to two cards, then draw that many cards.\n"
            "-2: Sacrifice an artifact. If you do, return target artifact card "
            "from your graveyard to the battlefield.")
LOSS = ("At the beginning of your end step, create a 3/3 artifact creature token "
        "if an opponent lost 3 or more life this turn.")
GOAD = ("Whenever this creature attacks, suspect target creature. Then goad all suspected creatures.\n"
        "Whenever one or more creatures an opponent controls deal combat damage "
        "to one or more of your opponents, draw a card.")


def list_with(text):
    data = fixture()
    leader = data["cards"][0]
    leader.update(text=text, mana_value=4, mana_cost="{4}")
    return data


def card(data, i, text, cost=3, power="3", line="Creature"):
    data["cards"][i].update(text=text, mana_value=cost, mana_cost="{%s}" % cost, power=power, type_line=line)


def matches(data):
    return rules.conditional(data["cards"], [data["cards"][0]])


class ConditionalSupportTests(TestCase):
    def test_exchange_needs_two_sides_and_a_discard_outlet(self):
        data = list_with(EXCHANGE)
        card(data, 1, "When this artifact enters, draw a card.", line="Artifact")
        card(data, 2, "{T}, Sacrifice this artifact: Draw a card.", line="Artifact")
        self.assertFalse(matches(data))
        self.assertNotIn("1", local_scoring.evaluate(data)["commanderSupport"])
        card(data, 3, "Flying", 6, "5", "Artifact Creature")
        got = matches(data)
        self.assertEqual(set(got), {1, 3})
        self.assertFalse(got[1].pressure)
        self.assertTrue(got[3].pressure)
        self.assertTrue(0 < got[3].exchange < got[3].access < 1)
        report = local_scoring.evaluate(data)
        self.assertNotIn("2", report["commanderSupport"])
        setup = score_timing.timeline(data, report)["sections"][0]["rows"]
        exchange = next(r for r in setup if r["kind"] == "exchange")
        self.assertEqual(exchange["targets"], [3])
        self.assertEqual(exchange["chances"][:3], [0, 0, 0])
        self.assertAlmostEqual(exchange["chances"][5], got[3].exchange)
        self.assertEqual(exchange["chances"], sorted(exchange["chances"]))
        self.assertIn("separate discard target", report["details"]["winCondition"])
        before = got[3].access
        card(data, 4, "When this creature dies, draw a card.", line="Artifact Creature")
        self.assertGreater(matches(data)[3].access, before)
        data["cards"][0]["text"] = EXCHANGE.split("\n")[1]
        self.assertFalse(matches(data))

    def test_exchange_probability_matches_exhaustive_hands(self):
        deck = "LLLLLLFFTTXXXXX"
        hits = sum(hand.count("L") >= 4 and "F" in hand and "T" in hand
                   for hand in combinations(deck, 13))
        self.assertAlmostEqual(rules.exchange_ready(15, 6, 4, 2, 2), hits/comb(15, 13))
        self.assertEqual(rules.exchange_ready(15, 6, 4, 0, 2), 0)
        self.assertEqual(rules.exchange_ready(99, 37, 7, 10, 7), 0)

    def test_threshold_is_for_the_opponent_with_no_random_or_optional_credit(self):
        data = list_with(LOSS)
        for i, text in enumerate(("Each opponent loses 3 life.", "Each opponent loses 2 life.",
                                  "You lose 5 life.", "Choose one at random. Each opponent loses 4 life.",
                                  "Each opponent faces a villainous choice. Each opponent loses 4 life.",
                                  "This spell deals 4 damage to target creature.",
                                  "Each opponent loses 3 life unless they discard a card."), 1):
            card(data, i, text, line="Sorcery")
        self.assertEqual(set(matches(data)), {1})
        self.assertIn("1", local_scoring.evaluate(data)["evidence"]["conditional"])
        data["cards"][0]["text"] = LOSS.replace("3 or more", "4 or more")
        self.assertFalse(matches(data))

    def test_combat_needs_a_way_to_connect_and_time_to_attack(self):
        data = list_with(LOSS)
        card(data, 1, "Flying", 4)
        card(data, 2, "Flying, haste", 4)
        card(data, 3, "Flying", power="2")
        card(data, 4, "Other creatures have flying.")
        card(data, 5, "Flying, defender")
        card(data, 6, "Artifact creatures you control have afflict 3.")
        card(data, 7, "Artifact creatures you control have afflict 2.")
        card(data, 8, "Flying", 7)
        got = matches(data)
        self.assertEqual(set(got), {1, 2, 6})
        self.assertLess(got[1].access, got[2].access)
        self.assertIn("connects", got[1].reason)
        other = deepcopy(data)
        other["cards"][0]["text"] = "Flying"
        self.assertFalse(matches(other))

    def test_directed_combat_separates_attack_incentives_and_attack_taxes(self):
        data = list_with(GOAD)
        for i, text in enumerate(("Goad target creature.", "Goad all creatures you don't control.",
                                  "Goad target creature you control.", "Creatures can't attack you unless their controller pays {2}.",
                                  "Whenever an opponent attacks you, draw a card.",
                                  "Suspect target creature an opponent controls."), 1):
            card(data, i, text)
        got = matches(data)
        self.assertEqual(set(got), {1, 2, 6})
        self.assertTrue(got[2].pressure)
        self.assertFalse(got[1].pressure)
        self.assertFalse(got[6].pressure)
        result = local_scoring.evaluate(data)
        self.assertEqual(result["evidence"]["conditional"], ["2"])
        self.assertNotIn("2", result["evidence"].get("combo", []))

    def test_aura_requires_attack_synergy_and_front_face(self):
        data = list_with("Whenever one or more creatures that are enchanted by an Aura you control attack, draw a card.")
        for i, text in enumerate(("Enchant creature\nEnchanted creature is goaded.",
                                  "Enchant creature\nEnchanted creature can't attack and is goaded.",
                                  "Enchant creature card in a graveyard\nEnchanted creature is goaded.",
                                  "Enchant creature\nWhenever enchanted creature attacks, draw a card."), 1):
            card(data, i, text, line="Enchantment - Aura")
        data["cards"][4]["faces_json"] = [dict(type_line="Creature", mana_value=2, oracle_text="Flying")]
        self.assertEqual(set(matches(data)), {1})
