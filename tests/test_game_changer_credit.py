"""Isolate status from the ability, printing, acceleration role and prior result."""
from math import comb
from unittest import TestCase
from commander import local_scoring as score, brackets
from test_local_scoring import fixture


class GameChangerCredit(TestCase):
    def test_uniform_density_diminishes_without_a_bracket_jump_in_power(self):
        values=[score._game_changer_bonus(n) for n in range(101)]
        self.assertEqual(values[0],0)
        self.assertAlmostEqual(values[1],.05)
        self.assertAlmostEqual(values[3],.5*(1-comb(97,10)/comb(100,10)))
        steps=[b-a for a,b in zip(values,values[1:])]
        self.assertTrue(all(0<=b<=a+1e-14 for a,b in zip(steps,steps[1:])))
        self.assertLessEqual(max(values),.5)

    def test_ceiling_does_not_collapse_or_reverse_scores(self):
        for count in (1,3,6,12,27):
            bonus=score._game_changer_bonus(count)
            values=[score._power(i/100,bonus) for i in range(1001)]
            self.assertEqual(values,sorted(values))
            self.assertEqual(values[-1],10)
            self.assertLess(values[950],10)
            self.assertAlmostEqual(values[800]-score._power(8),bonus,delta=.01)
            self.assertLess(values[960]-score._power(9.6),bonus)

    def test_commander_and_library_count_once_even_with_fast_mana(self):
        data=fixture()
        cards=data["cards"]
        plain=score.evaluate(data)
        regular=[oid for oid,(_,kind) in brackets.GAME_CHANGERS.items() if kind and kind!="fastmana"]
        fast=[oid for oid,(_,kind) in brackets.GAME_CHANGERS.items() if kind=="fastmana"]
        for count in range(1,8):
            cards[count-1]["oracleId"]=regular[count-1]
            data["guidance"]=brackets.compare(cards,{},None)
            s=score.evaluate(data)
            self.assertEqual(s["gameChangerBonus"]["count"],count)
            self.assertEqual(s["weightedScore"],plain["weightedScore"])
            self.assertEqual(s["gameChangerBonus"]["before"],plain["power"])
            self.assertEqual(s["power"],score._power(s["weightedScore"],score._game_changer_bonus(count)))
            self.assertEqual(s["bracket"],3 if count<=3 else 4 if count<=6 else 5)
        data=fixture()
        for i in range(1,5):
            data["cards"][i]["oracleId"]=fast[i-1]
            data["guidance"]=brackets.compare(data["cards"],{},None)
            s=score.evaluate(data)
            self.assertEqual(s["gameChangerBonus"]["count"],i)
            self.assertEqual(s["bracket"],4 if i<4 else 5)
            self.assertAlmostEqual(s["gameChangerBonus"]["nominal"],score._game_changer_bonus(i),places=7)
