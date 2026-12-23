"""Regression checks for resource setup, pressure and commander access."""
from itertools import combinations
from collections import Counter
import unittest

from commander import finish_windows, local_scoring as model, resource_roles as r


def card(text, line="Artifact", cost=3, **kw):
    return dict(mana_value=cost, mana_cost="{%d}" % cost, text=text,
                type_line=line, role="main", quantity=1, **kw)


class ResourceTest(unittest.TestCase):
    def test_trigger_is_not_outlet(self):
        text = "whenever you sacrifice a land, draw a card."
        self.assertTrue(r.land_reward(text))
        self.assertFalse(r.land_outlet(text))
        self.assertTrue(r.land_outlet("as an additional cost to cast this spell, sacrifice a land."))
        self.assertFalse(r.land_outlet("target opponent sacrifices a land."))
        self.assertTrue(r.land_outlet("2+ | {1}, {t}, sacrifice a land: draw two cards."))

    def test_land_reuse_not_any_recursion(self):
        self.assertTrue(r.land_reuse("return all land cards from your graveyard to the battlefield tapped."))
        self.assertTrue(r.land_reuse("you may play lands from your graveyard."))
        self.assertFalse(r.land_reuse("return target nonland card from your graveyard to your hand."))
        self.assertFalse(r.land_reuse("return a land you control to its owner's hand."))
        self.assertFalse(r.extra_land("return all land cards from your graveyard to your hand."))
        self.assertFalse(r.land_reward("the number of nonland cards in your graveyard."))

    def test_land_pressure_needs_both_halves(self):
        commander = "{1}, {t}, sacrifice a land: draw two cards."
        for result in ("create a 4/4 green beast creature token.", "put a +1/+1 counter on this creature."):
            text = "whenever you sacrifice a permanent, "+result
            self.assertTrue(r.land_pressure(text, commander))
            self.assertFalse(r.land_pressure(text, "whenever you sacrifice a land, draw a card."))
        for result in ("draw a card.", "create a treasure token."):
            self.assertFalse(r.land_pressure("whenever you sacrifice a land, "+result, commander))
        self.assertFalse(r.land_pressure("whenever you sacrifice a creature, create a 2/2 creature token.", commander))

    def test_landfall_needs_extra_land(self):
        trigger = "landfall — whenever a land you control enters, create a 1/1 green insect creature token."
        self.assertTrue(r.land_pressure(trigger, "you may play an additional land this turn."))
        self.assertFalse(r.land_pressure(trigger, "return a land to its owner's hand."))

    def test_station_levels(self):
        self.assertEqual(r.station_levels("Station (Charge counters)\n2+ | Draw two cards.\n8+ | Flying"), (2,8))
        self.assertFalse(r.station_levels("Put a charge counter on this artifact."))

    def test_charge_setup_is_not_a_finisher(self):
        leader = "put two charge counters on target artifact."
        for t in ("Proliferate.", "Put a charge counter on target artifact.",
                  "{T}: Put a charge counter on this artifact, then draw a card for each charge counter on it.",
                  "Remove three charge counters from this artifact: Destroy target permanent."):
            self.assertIsNone(model._closing_cost(card(t), leader, 4))
        golem = card("Remove three charge counters from this artifact: Create a 3/3 artifact creature token.")
        self.assertEqual(model._closing_cost(golem, leader, 4), 4)
        self.assertIsNone(model._closing_cost(golem, "", 4))

    def test_reminder_and_utility(self):
        self.assertFalse(r.scales("sunburst (a charge counter for each color of mana spent.)", True))
        self.assertFalse(r.scales("proliferate.", True))
        self.assertTrue(r.scales_value("draw a card for each charge counter on it."))
        self.assertTrue(r.scales("this creature gets +1/+1 for each time counter on it.", False))
        self.assertTrue(r.time_target("suspend 3—{1}"))

    def test_support_needs_recipient(self):
        cards = [dict(role="main"),dict(role="commander")]
        self.assertEqual(r.counter_access(cards, [], 99), 0)
        self.assertAlmostEqual(r.counter_access(cards, [0], 99), 13/98)
        self.assertEqual(r.counter_access(cards, [1], 99), 1)

    def test_artifact_army(self):
        leader = "artifact creatures you control get +2/+2."
        for effect in ("Create two 1/1 Borg artifact creature tokens.",
                       "Artifact creatures you control have flying and double strike."):
            self.assertEqual(model._closing_cost(card(effect),leader,7), 7)
        for effect in ("Create a Treasure token.", "Artifact creatures you control have vigilance.",
                       "Whenever you cast an artifact spell, draw a card."):
            self.assertIsNone(model._closing_cost(card(effect),leader,7))

    def test_assimilation_source(self):
        self.assertTrue(r.imports_creature("target opponent exiles cards from their library until "
                                          "they exile a creature card. assimilate that card."))
        self.assertFalse(r.imports_creature("assimilate target creature card from an opponent's graveyard."))
        self.assertFalse(r.assimilates("return the card assimilated with this saga to its owner."))

    def test_opponent_attacks_output(self):
        leader = "draw for each of the opponents you attacked."
        for effect in ("Draw X cards", "Add an amount of mana of any color"):
            text = effect+", where X is the number of opponents you attacked this turn."
            self.assertIsNone(model._closing_cost(card(text),leader,5))
        text = "Creatures you control get +X/+X, where X is the number of opponents you attacked."
        self.assertEqual(model._closing_cost(card(text),leader,5),5)

    def test_attacking_copy_waits_and_requires_target(self):
        text = ("Whenever this creature attacks, target creature defending player controls "
                "gets -3/-0 until end of turn, then create a token that's a copy of this creature.")
        source = card(text, "Creature", 5)
        self.assertEqual(model._closing_cost(source,"",0),5)
        window = finish_windows.window(source)
        self.assertEqual(window["earliest"],6)
        self.assertTrue(window["condition"])
        self.assertFalse(r.replicates(text+" Exile it at the beginning of the next end step."))

    def test_graveyards(self):
        self.assertTrue(r.graveyard_interaction("exile target opponent's graveyard."))
        self.assertTrue(r.graveyard_interaction("{t}: each opponent exiles a card from their graveyard."))
        self.assertFalse(r.graveyard_interaction("exile up to two target cards from your graveyard."))

    def test_blink_only_reuses_real_entry_triggers(self):
        lead = card("Whenever Example enters or attacks, draw a card.", "Creature", card_name="Example")
        self.assertTrue(r.entry_trigger(lead))
        lead["text"] = "When Example enters, if you cast it, draw a card."
        self.assertFalse(r.entry_trigger(lead))
        self.assertTrue(r.blink_creature("Exile up to one other target creature you control. Return that card to the battlefield."))
        self.assertFalse(r.blink_creature("Target creature you control phases out."))
        self.assertFalse(r.blink_creature("Exile target creature an opponent controls. Return that card to the battlefield."))

    def test_search_for_opponent(self):
        self.assertFalse(r.own_land_search("its controller may search their library for a basic land card."))
        self.assertTrue(r.own_land_search("search your library for a forest card."))

    def test_distribution_matches_physical_draws(self):
        for n in (1, 3, 5):
            groups = Counter(len(set(x)) for x in combinations("AAABBCDE", n))
            dp = r.distinct_distribution((3,2,1,1,1),n)
            for k,p in enumerate(dp):
                self.assertAlmostEqual(p, groups[k]/sum(groups.values()))

    def test_free_cast_uses_distinct_oracle_ids(self):
        lead = card("Whenever this creature enters or attacks, reveal the top card of your library. "
                    "You may cast it without paying its mana cost if its mana value is at most the "
                    "number of differently named lands you control.", "Creature", 3)
        lead["role"] = "commander"
        def plan(names):
            lands = [card("", "Basic Land", 0, oracleId=name) for name in names]
            return r.top_card_plan(lands + [card("", "Creature", 3)]*9 + [lead], [lead], {6}, {})
        one, many = plan("AAAAAA"), plan("ABCDEF")
        self.assertEqual(one["spell"],0)
        self.assertEqual(many["spell"],9/12)
        self.assertEqual(many["pressure"],1/12)
        self.assertEqual(one["land"],many["land"])
        self.assertTrue(0 <= many["repeat"] <= 1)
