"""Controlled land sequencing and paid station checks."""
from unittest import TestCase
from unittest.mock import patch
from collections import defaultdict
from commander import mana_base as m, mana_lands as ml, land_openings, station_draw, scoring_profile
from test_mana_base import deck, land, spell

U = ml.Land(ml.mask("U"),"open",("island","basic"))
SLOW = U._replace(entry="tapped")
FETCH = ml.Land(0,"open",(),search=("island",))


def deal(lands,times):
    hands = [[ml.FULL if i<=t else 0 for i in times] for t in range(8)]
    return land_openings.openings(lands,hands)["turns"]


class EarlyTurns(TestCase):
    def test_same_land_count_different_tempo(self):
        for lands,ready in (([SLOW,U,U,U],[1,1,1]),([SLOW,SLOW,U,U],[0,0,0]),
                            ([U,U,U,U._replace(entry="fast")],[1,1,0])):
            rows = deal(lands,[1,2,3,4])
            self.assertEqual([x["ready"] for x in rows],ready)
            self.assertEqual([x["draw"] for x in rows],[1]*3)

    def test_check_land_requires_real_type_already_in_play(self):
        typed = SLOW._replace(entry="typed",check=("island",))
        self.assertEqual(deal([U,typed],[0,2])[0]["ready"],1)
        self.assertEqual(deal([U._replace(types=()),typed],[0,2])[0]["ready"],0)

    def test_one_target_cannot_be_drawn_or_searched_twice(self):
        self.assertEqual(deal([FETCH,FETCH,U],[1,2,6])[0]["ready"],0)
        self.assertEqual(deal([FETCH,FETCH,U,U],[1,2,6,6])[0]["ready"],1)
        self.assertEqual(deal([FETCH,U],[1,2])[0]["ready"],0)

    def test_tapped_fetch_waits_one_turn_and_needs_live_target(self):
        late = FETCH._replace(entry="tapped")
        self.assertEqual(deal([late,U,U],[1,2,6])[0]["ready"],1)
        self.assertEqual(deal([late,U,U],[2,1,6])[0]["ready"],0)
        self.assertEqual(deal([late,U,SLOW],[1,2,6])[0]["ready"],0)

    def test_same_draw_odds_when_upgrading_for_real_costs(self):
        def result(n):
            return m.evaluate(deck("{1}{U}",land("U",36-n),
               land("U",n,"This land enters tapped.")))["opening"]
        fast,slow = result(3),result(22)
        self.assertGreater(fast["reliability"],slow["reliability"])
        for a,b in zip(fast["turns"],slow["turns"]):
            self.assertEqual(a["draw"],b["draw"])
            self.assertLessEqual(a["ready"],a["draw"])

    def test_consistency_benefit_scales_with_demand(self):
        def score(weight,r):
            n=defaultdict(int,manaOnCurve=7.54,fixingDemand=weight,openingReliability=r)
            return sum(scoring_profile.inputs(n)[1])
        self.assertAlmostEqual(score(1,.9)-score(1,.8),.32)
        self.assertGreater(score(5/3,.9)-score(5/3,.8),score(2/3,.9)-score(2/3,.8))

    def test_failure_is_local_to_opening_check(self):
        with patch.object(land_openings,"openings",side_effect=ValueError):
            value=m.evaluate(deck("{1}{U}",land("U",37)))
        self.assertIsNone(value["opening"])
        self.assertGreater(value["paid"],0)


STATION = ("station (tap another creature you control: put charge counters equal to its "
           "power on this spacecraft. station only as a sorcery. it's an artifact creature at 8+.)\n"
           "2+ | {1}, {t}, sacrifice a land: draw two cards. you may play an additional land this turn.")


def attempt(body=2,price="{U}",start=2,total=6,text="",need=STATION):
    cards=deck("{3}{U}",land("U",total),
               dict(spell("pilot",price,text,kind="Creature"),power=str(body)),leader="Artifact")
    lands,rocks,_,_ = m._inputs(cards)
    slots = dict((c["oracleId"],i) for i,c in m._nonland_slots(cards,lands,rocks))
    hands=[[ml.FULL if i<total else 0 for i in range(99)] for _ in range(8)]
    for t in range(start,8):
        hands[t][slots["pilot"]] = ml.FULL
    # Position two nonland draws after the turn-five natural draw.
    hands[6][total] = hands[7][total] = hands[7][total+1] = ml.FULL
    with patch.object(m,"_hands",return_value=hands):
        return station_draw.estimate(cards,cards[0],99,need)


class StationPayment(TestCase):
    def test_pilot_contributes_on_both_turns(self):
        self.assertEqual(attempt(1)["hit"],1)
        self.assertEqual(attempt(1,start=5)["hit"],0)
        self.assertEqual(attempt(2,start=5)["hit"],1)
        self.assertEqual(attempt(4)["online"],1)
        self.assertEqual(attempt(3)["online"],0)

    def test_real_mana_for_pilot_and_fee(self):
        for result in [attempt(0),attempt(price="{R}"),attempt(price="{4}{U}",start=5),
                       attempt(start=6),attempt(text="This creature enters tapped.")]:
            self.assertEqual(result["hit"],0)
            self.assertEqual(result["density"],0)
        self.assertEqual(attempt(price="{3}{U}",start=5)["hit"],1)

    def test_sacrifice_is_not_ramp(self):
        for n,replace,both in [(4,0,0),(5,1,0),(6,1,1)]:
            case=attempt(total=n)
            self.assertEqual((case["hit"],case["replace"],case["both"]),(1,replace,both))
            self.assertEqual(case["spells"],2*replace)
            self.assertEqual(case["units"],0)
        self.assertIsNone(attempt(need=STATION.replace("draw two","draw three")))
