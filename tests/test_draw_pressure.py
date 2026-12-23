"""Draw payoffs must have the right player, event, enabler and payment."""
from unittest import TestCase
from math import comb

from commander import draw_pressure as dp, local_scoring as score, score_timing as timing, score_trial
from test_local_scoring import fixture


DRAW = "At the beginning of your end step, draw a card."
FORCE = "Whenever you cast a spell, target opponent draws a card."
SECOND = "Whenever you draw your second card each turn, create a 1/1 green Cat creature token."
DRAIN = "Whenever you draw a card, each opponent loses 1 life."
PAID = ("Whenever you draw a card, you may pay {1}. If you do, put a +1/+1 counter on this creature "
        "and create a 1/1 blue Tentacle creature token.")
CLUE = 'At the beginning of your upkeep, investigate. (Create a Clue token. It has "{2}, Sacrifice this token: Draw a card.")'


def example(leader, payoff):
    data = fixture()
    data["commander"] = "Sample 0"
    cards = data["cards"]
    cards[0].update(text=leader, mana_value=3, mana_cost="{1}{G}{U}")
    cards[1].update(text=payoff, mana_value=3, mana_cost="{1}{U}{U}")
    return data


def result(leader, text):
    deck = example(leader, text)
    return dp.evidence(deck["cards"][1], deck["cards"][:1])


class DrawTests(TestCase):
    def test_real_drain_is_independent_and_repeats(self):
        data = example("", DRAIN)
        value = score.evaluate(data)
        self.assertEqual(value["evidence"]["payoff"], ["1"])
        impact = value["payoffEffects"]["1"]
        self.assertTrue(impact["independent"])
        self.assertIn("each opponent loses 1 life", impact["description"])
        self.assertFalse(impact["sources"])
        data["cards"][0]["text"] = DRAW
        with_leader = score.evaluate(data)
        self.assertEqual(with_leader["evidence"]["payoff"], ["1"])
        self.assertEqual(with_leader["payoffAccess"], value["payoffAccess"])
        self.assertEqual(with_leader["payoffEffects"]["1"]["sources"][0]["name"],"Sample 0")

    def test_opponent_damage_is_not_life_loss(self):
        text = "Whenever an opponent draws a card, this creature deals 2 damage to that player."
        fx = result(FORCE,text)
        self.assertEqual(fx["kind"],"damage")
        self.assertIn("2 damage to that player",fx["description"])
        self.assertEqual(len(fx["sources"]),1)
        self.assertEqual(result(DRAW,text)["sources"],[])
        self.assertFalse(dp.drivers(text.lower()))

    def test_other_player_and_opponent_choice(self):
        self.assertIsNone(result(FORCE,SECOND))
        for leader in ("Whenever you draw your second card each turn, scry 1.",
                       "Each opponent faces a villainous choice \u2014 You draw a card or that player discards a card.",
                       "Target opponent may have you draw a card.",
                       "Whenever you attack, draw two cards unless an opponent pays {2}."):
            self.assertIsNone(result(leader,SECOND),leader)
        self.assertTrue(result(DRAW, SECOND))
        self.assertTrue(result("At the beginning of each player's draw step, that player draws an additional card.",SECOND))

    def test_irrelevant_and_optional_effects(self):
        for text in ("Whenever you draw a card, you gain 1 life.",
                     "Whenever you draw a card, create a Treasure token.",
                     "Whenever you draw a card, put a +1/+1 counter on target creature an opponent controls.",
                     "Whenever an opponent draws a card, if you control a red permanent, this creature deals 1 damage to that player.",
                     "Whenever a player draws a card, that player loses 1 life.",
                     "Whenever this creature deals combat damage to a player, draw a card.",
                     "You gain 1 life for each card in your hand.",
                     "{4}{U}: Level 3\nWhenever you draw a card, put a +1/+1 counter on target creature you control."):
            self.assertIsNone(result(DRAW,text),text)

    def test_counters_must_match_and_cannot_make_tokens_immediately(self):
        text = ("Whenever you draw a card, you may put a hoofprint counter on this enchantment.\n"
                "{2}{W}, Remove four hoofprint counters from this enchantment: Create a 4/4 white creature token.")
        fx = result(DRAW,text)
        self.assertEqual(fx["kind"],"stored")
        self.assertEqual(fx["payment"],0)
        self.assertIn("{2}{W} and remove four counters",fx["description"])
        self.assertIsNone(result(DRAW,text.replace("four hoofprint","four unrelated")))

    def test_combat_and_activation_are_explicit(self):
        equip = result(DRAW,"Equipped creature gets +1/+1 for each card in your hand.\nEquip {2}")
        self.assertIn("costs {2}",equip["description"])
        self.assertFalse(equip["independent"])
        growth = result(DRAW,"Whenever you draw a card, put a +1/+1 counter on this creature.")
        self.assertEqual(growth["kind"],"growth")
        self.assertFalse(growth["independent"])
        self.assertIsNone(result("",SECOND))
        self.assertEqual(result("","This spell deals damage to each opponent equal to the number of lands that player controls.")["kind"],"lands")

    def test_skip_inaccessible_face_and_variable_cost(self):
        data = example(DRAW,DRAIN)
        card = data["cards"][1]
        card["faces_json"] = [dict(oracle_text="Flying"), dict(oracle_text=DRAIN)]
        self.assertIsNone(dp.payoff(card))
        card.update(mana_cost="{X}{U}", faces_json=[])
        self.assertIsNone(dp.payoff(card))

    def test_commander_support_follows_matching_partner(self):
        data = example(FORCE, SECOND)
        cards = data["cards"]
        cards[2].update(role="partner", text=DRAW, mana_value=6, mana_cost="{5}{G}")
        routes, _ = score._payoffs([cards[1]], [cards[0],cards[2]])
        self.assertEqual(routes[0][1],6)
        self.assertEqual(routes[0][2],(cards[2],))
        model=score.evaluate(data)
        sections=timing.timeline(data,model)["sections"]
        for section, count in zip(sections,[0,1]):
            self.assertEqual(sum(row["kind"]=="drawPayoff" for row in section["rows"]),count)
        self.assertEqual(model["payoffEffects"]["1"]["sources"][0]["oracleId"],"2")

    def test_clue_and_paid_draw_compete_for_same_budget(self):
        data = example(CLUE, PAID)
        value = score.evaluate(data)
        section = timing.timeline(data,value)["sections"][0]
        rows = {row["kind"]:row for row in section["rows"]}
        cast, paid = rows["drawPayoff"], rows["drawPayment"]
        self.assertEqual(cast["indices"],[1])
        self.assertEqual(paid["fees"],{"1":3})
        self.assertEqual(paid["chances"][:4],[0.]*4)
        self.assertGreater(cast["chances"][2],0)
        # Turn six needs six lands and the three-mana card plus 2 for a Clue
        # and 1 for the payoff. With six lands, prior commander mana is assured.
        expected=sum(comb(37,k)*comb(61,12-k) for k in range(6,13))/comb(99,13)
        self.assertAlmostEqual(paid["chances"][4],expected)
        self.assertTrue(all(x<=y for x,y in zip(paid["chances"],cast["chances"])))

    def test_activated_costs_and_reminder_text(self):
        for driver,cost in (("{1}{U}, Sacrifice two artifacts: Draw a card.",2),
                            ("{4}, {T}: Draw a card.",4), (CLUE,2)):
            self.assertEqual(result(driver,SECOND)["sources"][0]["cost"],cost)
        self.assertIsNone(result("Flying (Draw a card.)", SECOND))

    def test_trial_reflects_loss_of_payoff(self):
        data = example(DRAW,SECOND)
        before = score_trial._summarize(data,score.evaluate(data),1)
        data["cards"][1]["text"] = "Whenever you draw a card, you gain 1 life."
        after = score_trial._summarize(data,score.evaluate(data),1)
        self.assertGreater(before["payoffAccess"],after["payoffAccess"])
        self.assertEqual(before["payoff"]["kind"],"tokens")
        self.assertIsNone(after["payoff"])
