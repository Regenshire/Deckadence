"""Two-spell mana budgets, targeting and role isolation in the optional score."""
from itertools import permutations
from math import comb
from unittest import TestCase

from commander import damage_pressure as damage, local_scoring, removal, score_timing
from commander.score_trial import _summarize
from test_local_scoring import fixture


def brute(size,lands,copies,price,options,leader,first,turn,opening):
    """Explicit feasible pairs of cast turns for every small ordered sample."""
    spells = ["anchor"]*copies + [fee for fee,qty in options for _ in range(qty)]
    deck = ["land"]*lands+spells+[None]*(size-lands-len(spells))
    total = hits = 0
    for hand in permutations(deck,opening+turn):
        total += 1
        available = 0
        anchors = []
        supports = []
        for t in range(1,turn+1):
            visible = hand[:opening+t]
            if visible.count("land")>available:
                available += 1
            if available>=price and (not copies or "anchor" in visible):
                anchors.append((t,available))
            choices = [fee for fee in visible if type(fee)==int and fee<=available]
            if leader is not None and leader<=available:
                choices.append(leader)
            if choices:
                supports.append((t,min(choices)))
        hits += any((a==b and price+fee<=mana) or (a<b if first else b<a)
                    for a,mana in anchors for b,fee in supports)
    return hits/total


def slot(data,index,kind,cost,rule="",power=None,**changes):
    data["cards"][index].update(type_line=kind,mana_value=cost,mana_cost="{"+str(cost)+"}",
                                text=rule,power=power,**changes)


SWEEP = "Target creature you control deals damage equal to its power to each other creature and each opponent."
ENTER = "Whenever a creature you control enters, it deals damage equal to its power to any target."
BOAST = ("Menace, haste\nBoast — Sacrifice another creature or artifact: This creature deals damage equal to 2 "
         "plus the sacrificed permanent's mana value to any target.")


class DamageTests(TestCase):
    def test_matches_all_ordered_deals(self):
        tests = [(1,2,((1,1),(2,1)),None),(2,1,((2,2),),None),
                 (1,1,((1,1),(3,1)),2),(0,2,((1,2),(2,1)),None),
                 (1,2,(),1),(1,0,((1,1),(2,1)),None),(1,2,((0,1),(3,1)),None)]
        for copies,price,options,leader in tests:
            for first in (False,True):
                for turn in (1,2,3):
                    args=(7,3,copies,price,options,leader,first,turn,1)
                    self.assertAlmostEqual(damage.sequence(*args),brute(*args),msg=str(args))

    def test_order_and_last_draw(self):
        # The four-mana spell cannot precede a two-mana spell on turn four.
        args = 99,37,1,4,((2,5),),None
        self.assertEqual(damage.sequence(*args,True,4),0)
        self.assertGreater(damage.sequence(*args,False,4),0)
        self.assertGreater(damage.sequence(*args,True,5),0)
        self.assertEqual(damage.sequence(99,37,1,2,((2,1),),None,False,2),0)

    def test_matching_support_is_not_a_second_payoff(self):
        data = fixture()
        slot(data,1,"Sorcery",5,SWEEP)
        slot(data,2,"Creature",4,power="5")
        slot(data,3,"Creature",1,power="4")
        slot(data,4,"Creature",1,power="*")
        slot(data,5,"Artifact",1,power="6")
        slot(data,6,"Creature",2,power="8")
        data["cards"][6]["mana_cost"]="{X}{G}{G}"
        result = local_scoring.evaluate(data)
        row = result["damageRoutes"]["1"]
        self.assertEqual(row["sources"],["Sample 2"])
        self.assertTrue(0<row["units"]<result["roleWeights"]["1"])
        self.assertEqual(row["chances"][:3],[0]*3)
        self.assertGreater(row["chances"][3],0)
        self.assertAlmostEqual(row["bySeven"],row["access"]*14/99)
        self.assertNotIn("1",result["evidence"].get("payoff",[]))
        self.assertEqual(score_timing.timeline(data,result)["damageRoutes"][0]["index"],1)

    def test_no_support_and_no_self_support(self):
        data = fixture()
        slot(data,1,"Creature",3,ENTER,power="5")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertEqual(row["sources"],[])
        self.assertNotIn("chances",row)
        self.assertEqual(row["units"],0)

    def test_commander_instead_of_drawn_body(self):
        data = fixture()
        slot(data,1,"Enchantment",3,ENTER)
        slot(data,0,"Creature",4,power="6")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertEqual(row["leader"],4)
        self.assertEqual(row["chances"][:2],[0,0])
        self.assertGreater(row["chances"][2],0)
        self.assertLessEqual(row["bySeven"],14/99)
        self.assertAlmostEqual(row["access"],row["bySeven"]/(14/99))

    def test_commander_as_engine(self):
        data = fixture()
        slot(data,0,"Creature",2,ENTER,power="3")
        slot(data,2,"Creature",3,power="6")
        row = local_scoring.evaluate(data)["damageRoutes"]["0"]
        self.assertAlmostEqual(row["bySeven"],row["access"])
        self.assertGreater(row["bySeven"],0)
        self.assertLessEqual(row["bySeven"],14/99)

    def test_copies_not_independent_payoffs(self):
        data = fixture()
        slot(data,1,"Enchantment",2,ENTER)
        data["cards"][1]["quantity"]=2
        del data["cards"][2]
        slot(data,0,"Creature",2,power="6")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertAlmostEqual(row["bySeven"],row["access"]*(1-comb(97,14)/comb(99,14)))

    def test_no_extra_credit_for_existing_threat(self):
        data = fixture()
        slot(data,1,"Creature",4,ENTER,power="6")
        slot(data,2,"Creature",2,power="5")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertTrue(row["accounted"])
        self.assertGreater(row["access"],0)
        self.assertEqual(row["units"],0)

    def test_boast_uses_another_noncommander_slot(self):
        data = fixture()
        slot(data,1,"Creature",3,BOAST,power="2")
        slot(data,0,"Creature",3,power="3")
        for i,c in enumerate(data["cards"][2:63],2):
            slot(data,i,"Artifact",2)
        slot(data,2,"Artifact",4)
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertEqual(row["sources"],["Sample 2"])
        self.assertEqual(row["minimum"],3)
        self.assertIsNone(row["leader"])

    def test_negative_targets(self):
        for ending in ("to each other creature.","to you.","to target creature.",
                       "to each other creature. Each opponent draws a card."):
            self.assertIsNone(damage._ability("target creature you control deals damage equal to its power "+ending))
        self.assertIsNone(damage._ability("target creature you control fights target creature you don't control."))

    def test_cast_trigger_checks_power_for_damage_instead_of_draw(self):
        data = fixture()
        text = ("Whenever you cast a creature spell, put a +1/+1 counter on this creature. "
                "If that spell's power is 4 or greater, draw a card. If that spell's power is 6 or greater, "
                "it deals damage equal to its power to each opponent.")
        slot(data,1,"Creature",3,text,power="2")
        slot(data,2,"Creature",3,power="5")
        slot(data,3,"Creature",4,power="6")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertEqual(row["minimum"],6)
        self.assertEqual(row["sources"],["Sample 3"])

    def test_graveyard_is_not_guaranteed(self):
        data = fixture()
        text="Whenever another creature enters from your graveyard, it deals damage equal to its power to any target."
        slot(data,1,"Creature",5,text,power="3")
        row = local_scoring.evaluate(data)["damageRoutes"]["1"]
        self.assertNotIn("chances",row)
        self.assertEqual(row["units"],0)

    def test_zero_kick_does_not_supply_a_target(self):
        data = fixture()
        data["commander"]="Sample 0"
        text = ("Multikicker {2}\nWhen this creature enters, it deals damage equal to its power "
                "to each of up to X targets, where X is the number of times it was kicked.")
        slot(data,1,"Creature",2,text,"2",roleTags={"Interaction":["spot"]})
        r = removal.removal(data["cards"][1])
        self.assertEqual(r.price,4)
        s = local_scoring.evaluate(data)
        trial = _summarize(data,s,1)
        self.assertEqual(trial["removal"]["first"],4)
        self.assertEqual(trial["damage"]["kind"],"board")
        self.assertLess(trial["removal"]["weight"],trial["weight"])
        self.assertNotIn("chances",trial["damage"])
