"""Timing matters even with all the named pieces in the opening hand."""
from copy import deepcopy
from unittest import TestCase

from commander import local_scoring as score, turn_finish as turns, win_requirements as wins
from test_mana_base import land, spell
from test_win_requirements import snapshot


HAND = ("You have no maximum hand size.\nAt the beginning of your upkeep, if you have exactly thirteen "
        "cards in your hand, you win the game.\n{3}{U}: Draw a card.")
GROW = ("{1}{G}{U}: Put a +1/+1 counter on target creature you control.\n"
        "Whenever one or more +1/+1 counters are put on a creature you control, put that many growth counters on this enchantment.\n"
        "At the beginning of your upkeep, if this enchantment has twenty or more growth counters on it, you win the game.")
FROG = ("Your maximum hand size is twenty.\nWhenever you attack with two or more creatures, put a +1/+1 counter on this creature and draw a card.\n"
        "Whenever this creature attacks, you win the game if there are six or more counters on it or you have twenty or more cards in hand.")
SCHOOL = "At the beginning of combat on your turn, each Bird creature you control explores."
TRIGGER = ("Whenever you cast a spell, target opponent draws a card. Put a +1/+1 counter on target creature. "
           "It gains flying until end of turn. If this is the second time this ability has resolved this turn, you draw two cards.")


def goal(text=HAND, cost="{1}{U}"):
    return spell("goal",cost,text,kind="Enchantment" if "growth" in text else "Creature")


def crew(text="",cost="{U}",kind="Bird"):
    return dict(spell("pilot",cost,text,kind="Creature — "+kind,main=False),power=2,toughness="2")


def check(c,lead=None,colors="UG",extra=()):
    cards=[lead or crew(),c,land(colors,98-len(extra)),*extra]
    return wins.assess(cards,{})["goal"]


class TestTurnFinish(TestCase):
    def test_upkeep_precedes_the_draw_and_uses_paid_activations(self):
        # Cast on turn 2. Six cards remain after each land drop and
        # draw. T4..T7 give one extra draw apiece. T8 and T9 give two.
        x=check(goal())
        self.assertEqual((x["byEight"],x["byNine"],x["byTen"]),(0,0,1))
        self.assertEqual(check(goal(HAND.split("\n{")[0]))["byTen"],0)
        self.assertEqual(check(goal(HAND.split("\n",1)[1]))["byTen"],0)
        self.assertEqual(check(goal(),colors="G")["cast"],0)
        self.assertEqual(check(goal(HAND.replace("{3}{U}","{3}{R}")))["byTen"],0)

    def test_exact_size_does_not_mean_at_least(self):
        early=HAND.replace("thirteen","five")
        self.assertEqual(check(goal(early))["byTen"],0)
        self.assertEqual(check(goal(early.replace("five","six")))["bySeven"],1)

    def test_combined_prices_counter_limit_and_first_upkeep(self):
        # Creature T1, goal T2. Activate once T3 through T5 and twice T6.
        x=check(goal(GROW.replace("twenty","six"),"{G}{U}"))
        self.assertEqual((x["bySeven"],x["byEight"]),(0,1))
        self.assertEqual(check(goal(GROW.replace("twenty","five"),"{G}{U}"))["bySeven"],1)
        self.assertEqual(check(goal(GROW.replace("twenty","one"),"{G}{U}"),crew(cost="{R}"))["coverage"],0)
        self.assertEqual(check(goal(GROW.replace("twenty","one"),"{G}{U}"),colors="U")["cast"],0)

    def test_opponent_activity_is_separate_and_never_the_baseline(self):
        goal_card=goal(GROW.split("\n",1)[1],"{G}{U}")
        lead=crew("Whenever an opponent casts a spell, put a +1/+1 counter on this creature.")
        x=check(goal_card,lead)
        self.assertEqual((x["withSpells"],x["coverage"]),(1,0))
        self.assertFalse(x["supported"])

    def test_wait_for_two_attackers_then_trigger_before_check(self):
        x=check(goal(FROG,"{U}"))
        self.assertEqual((x["bySeven"],x["byEight"]),(0,1))
        self.assertEqual((x["countersOnly"],x["handOnly"],x["both"]),(1,0,0))
        self.assertEqual(check(goal(FROG,"{U}"),crew(cost="{R}"))["byTen"],0)
        self.assertEqual(check(goal(FROG.replace("twenty or more","six or more"),"{U}"))["handOnly"],1)
        # The attack trigger cannot bypass summoning sickness.
        late=goal(FROG.replace("twenty or more","six or more"),"{10}")
        self.assertEqual(check(late)["byTen"],0)

    def test_commander_requires_correct_type_and_actual_mana(self):
        def explore(lead,kind="Bird"):
            member=dict(crew(kind=kind),oracleId="member",role="main",quantity=63)
            return turns.explore([lead,member,land("U",36)],lead)
        strong=explore(crew(SCHOOL))
        off=explore(crew(SCHOOL),kind="Fish")
        self.assertEqual((strong["slots"],off["slots"]),(63,0))
        self.assertGreater(strong["explorations"],off["explorations"])
        self.assertGreater(strong["attackers"]["member"],0)
        self.assertLess(strong["attackers"]["member"],strong["explorations"])
        self.assertNotIn("member",off["attackers"])
        self.assertEqual(explore(crew(SCHOOL,cost="{R}"))["hit"],0)
        late=explore(crew(SCHOOL,cost="{7}"),"Fish")
        self.assertGreater(late["active"],0)
        self.assertEqual(late["hit"],0)

    def test_exploring_all_lands_draws_but_never_grows(self):
        c=crew(SCHOOL)
        result=turns.explore([c,land("U",99)],c)
        self.assertEqual(result["cards"],7)
        self.assertEqual(result["hit"],0)
        self.assertFalse(result["attackers"])

    def test_fresh_permutation_and_incomplete_data(self):
        c=goal(GROW,"{G}{U}")
        s=snapshot(c)
        s["cards"][0].update(crew(TRIGGER))
        s["cards"][1].update(land("UG",37))
        s["cards"][-1].update(kind="Creature",type_line="Creature",mana_cost="{U}",mana_value=1)
        s["winRequirements"]={"goal":{"supported":True,"coverage":1}}
        before=deepcopy(s)
        a=score.evaluate(s)
        self.assertEqual(s,before)
        s["cards"].reverse()
        b=score.evaluate(s)
        self.assertEqual(a["winRequirements"],b["winRequirements"])
        self.assertLess(a["winRequirements"]["goal"]["coverage"],1)
        self.assertNotIn("goal",a["evidence"].get("alternate",[]))
        self.assertNotIn("goal",a["finishWindows"])
        self.assertEqual(wins.assess([c],{})["goal"]["coverage"],0)
        self.assertFalse(wins.assess([dict(c,role="sideboard")],{}))
