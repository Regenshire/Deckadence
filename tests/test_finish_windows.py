"""Test payoff timing against direct enumeration of draws, including the final card."""
from itertools import combinations
from unittest import TestCase

from commander import finish_windows as finish, local_scoring, score_timing, scoring_profile


def card(text, cost=4, mana="{2}{W}{W}", line="Legendary Creature"):
    return dict(text=text, mana_cost=mana, mana_value=cost, type_line=line, card_name="Payoff",
                oracleId="pay", role="main", roleTags={}, quantity=1)


class FinishWindowTests(TestCase):
    def test_every_sequence_with_and_without_same_turn_activation(self):
        # Four lands, two identical payoffs and four blanks.
        library = "LLLLPPxxxx"
        for turn in range(1,6):
            draws = []
            for hand in combinations(range(len(library)),2+turn):
                for last in hand:
                    earlier = [library[i] for i in hand if i!=last]
                    land = earlier.count("L")
                    draws.append((min(turn-1,land),min(turn,land+(library[last]=="L")),
                                  "P" in earlier,library[last]=="P"))
            for price,fee in ((1,0),(1,2),(2,1),(3,3),(2,3),(3,1),(4,2)):
                for wait in (False,True):
                    hits = sum((had and previous>=price and now>=fee) or
                               (not wait and (had or last) and now>=price+fee)
                               for previous,now,had,last in draws)
                    self.assertAlmostEqual(hits/len(draws),
                        finish.available(10,4,2,price,fee,wait,turn,opening=2))

    def test_cost_before_activation_and_early_threat_bonus(self):
        attacker=card("First strike\n{3}{W}{W}: Attacking creatures you control get +X/+X until end of turn, where X is the number of attacking creatures.")
        route=finish.window(attacker)
        self.assertEqual((route["price"],route["fee"],route["earliest"]),(4,5,5))
        leader=dict(card(""),oracleId="lead",role="commander")
        def classify():
            _,g=scoring_profile.collect([leader,attacker],[leader],set(),{id(attacker)},[],0)
            self.assertIn(1,g["payoff"])
            return g["earlyThreat"]
        self.assertNotIn(1,classify())
        attacker["text"] = attacker["text"].replace("{3}{W}{W}","{W}")
        self.assertNotIn(1,classify())  # No spare mana on turn four.
        attacker["mana_value"]=3
        attacker["mana_cost"]="{1}{W}{W}"
        self.assertIn(1,classify())

    def test_summoning_sickness_depends_on_tapping(self):
        item=card("{T}: Each opponent loses X life, where X is your life total.")
        self.assertTrue(finish.window(item)["wait"])
        self.assertEqual(finish.window(item)["earliest"],5)
        self.assertEqual(finish.window(dict(item,type_line="Artifact"))["earliest"],4)
        self.assertEqual(finish.window(dict(item,text="Haste\n"+item["text"]))["earliest"],4)
        self.assertEqual(finish.window(dict(item,text="Other creatures have haste.\n"+item["text"]))["earliest"],5)

    def test_alternate_wins_preserve_conditions_and_other_costs(self):
        text=("{W}, {T}: Create a 1/1 white Citizen creature token.\n"
              "{W}{W}{W}{W}{W}, {T}, Untap fifteen tapped creatures you control: You win the game.")
        route=finish.window(card(text,3,"{2}{W}","Artifact"))
        self.assertEqual((route["price"],route["fee"],route["earliest"]),(3,5,5))
        self.assertTrue(route["condition"])
        self.assertIn("fifteen",route["rule"])
        self.assertIsNone(finish.window(card("If you've cast another spell named Sun, you win the game."))["earliest"])
        self.assertIsNone(finish.window(card("−5: Each opponent loses life equal to the number of creatures."))["earliest"])
        self.assertIsNone(finish.window(card("{X}, {T}: Each opponent loses X life."))["earliest"])
        upkeep=finish.window(card("At the beginning of your upkeep, if you have exactly thirteen cards in your hand, you win the game."))
        self.assertEqual((upkeep["earliest"],upkeep["wait"]),(5,True))

    def test_variable_spells_are_never_priced_at_zero_for_their_effect(self):
        threshold=card("If X is 10 or more, creatures you control get +X/+X and gain haste.",2,"{X}{G}{G}","Sorcery")
        drain=card("Each opponent loses X life.",2,"{X}{B}{B}","Sorcery")
        self.assertEqual(finish.window(threshold)["price"],12)
        self.assertEqual(finish.window(drain)["price"],3)
        self.assertEqual(finish.window(dict(drain,mana_cost="{X}{X}{B}{B}"))["price"],4)
        self.assertIsNone(finish.window(dict(threshold,layout="adventure")))
        self.assertIsNone(finish.window(dict(drain,mana_value=None)))

    def test_payoff_access_and_timeline_use_actual_x_threshold(self):
        item=card("If X is 10 or more, creatures you control get +X/+X and gain haste.",2,"{X}{G}{G}","Sorcery")
        leader=dict(card(""),oracleId="lead",role="commander")
        filler=dict(card("",1,"{G}","Creature"),oracleId="blank",quantity=61)
        land=dict(card("",0,"","Basic Land"),oracleId="lands",quantity=37)
        snap=dict(cards=[leader,item,filler,land],tagsUpdated="yes",isCommander=True,patterns=[],
                  guidance=dict(listed=[],fast=[],current=dict(over=[])),combos=dict(identified=4,included=[]))
        result=local_scoring.evaluate(snap)
        self.assertEqual(result["payoffAccess"],0)
        row=score_timing.timeline(snap,result)["finishWindows"][0]
        self.assertEqual(row["earliest"],12)
        self.assertNotIn("chances",row)
        item.update(text="Each opponent loses X life.",mana_cost="{X}{B}{B}")
        result=local_scoring.evaluate(snap)
        row=score_timing.timeline(snap,result)["finishWindows"][0]
        self.assertGreater(row["chances"][1],0)
        self.assertEqual(row["chances"][0],0)
        self.assertAlmostEqual(row["chances"][5],result["payoffAccess"],places=6)

    def test_multiple_printings_are_one_route(self):
        item=card("{2}{B}, {T}: Each opponent loses X life.",2,"{1}{B}","Creature")
        route=finish.window(item)
        rows=finish.estimates([item,item],{"pay":route},99,36,(2,3,4))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["chances"][1],finish.available(99,36,2,2,3,True,3))
