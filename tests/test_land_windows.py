"""Early land ordering and turn-specific checks for conditional two-mana lands."""
from unittest import TestCase

from commander import mana_base as m, mana_lands as ml
from test_mana_base import land, deck, spell
from test_board_mana import forced
from test_land_openings import U, SLOW, FETCH, deal

TEMPLE="{T}: Add {C}{C}. Activate only if you control five or more lands."
DUAL=ml.Land(ml.mask("WU"),"basics",("island","plains"))
PLAIN=ml.Land(ml.mask("G"),"tapped",())
CHECK=ml.Land(ml.mask("U"),"typed",(),check=("island",))
SHOW=ml.Land(ml.mask("WU"),"reveal",(),check=("island",))


class Order(TestCase):
    def assert_curve(self,lands,draws):
        for ls,ds in [(lands,draws),(lands[::-1],draws[::-1])]:
            self.assertEqual([r["ready"] for r in deal(ls,ds)],[1.,1.,1.])

    def test_reveal_before_spending_the_only_matching_land(self):
        self.assert_curve([PLAIN,U,SHOW,U],[1,2,2,4])
        self.assertEqual(deal([PLAIN,U,SHOW],[1,2,3])[1]["ready"],0)

    def test_prior_types_enable_later_check_land(self):
        self.assert_curve([DUAL,PLAIN,CHECK,U,U],[1,1,1,3,4])
        self.assert_curve([DUAL,FETCH._replace(fetched_tapped=True),CHECK,U,U,U],
                          [1,1,1,3,4,6])

    def test_spend_the_forced_tap_and_wait_for_two_known_basics(self):
        self.assert_curve([DUAL,PLAIN,U,U],[1,1,1,1])
        self.assertEqual(deal([DUAL,PLAIN,U,U],[1,1,2,3])[-1]["ready"],0)

    def test_fast_land_does_not_expire_before_use(self):
        self.assert_curve([PLAIN,U,U,U._replace(entry="fast",types=())],[1,2,3,3])


class Threshold(TestCase):
    def test_requires_five_lands_not_five_mana(self):
        source=land("C",1,TEMPLE)
        self.assertEqual(forced(deck("{4}",source,land("U",3)))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{5}",source,land("U",3),
                         spell("rock","{1}","{T}: Add {U}.","U")))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{5}",source,land("U",4)))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{6}",source,land("U",4)))["commander"]["earlyLand"],1)
        self.assertEqual(forced(deck("{5}",source,land("U",4)))["commander"]["earlyLand"],0)

    def test_only_two_colorless_and_no_life_or_fast_mana_grade(self):
        source=land("C",1,TEMPLE)
        for price,expected in (("{4}{C}{C}",1),("{3}{C}{C}{C}",0),("{4}{R}{R}",0)):
            self.assertEqual(forced(deck(price,source,land("U",4)))["commander"]["paid"],expected)
        result=m.evaluate(deck("{6}",source,land("U",35)))
        details=result["landModes"][source["oracleId"]]
        self.assertIn("5 lands",details["note"])
        self.assertNotIn("damage",details["note"])
        self.assertEqual(result["quality"]["bonus"],0)
        self.assertEqual(details["alternate"],"C")

    def test_late_draw_or_bounce_land_cannot_fund_earlier_cost(self):
        table=ml.classify("land",TEMPLE.lower(),("C",),())
        for fourth,available in [(U,1),(SLOW,1),(SLOW._replace(entry="bounce"),0),
                                 (FETCH._replace(search=("swamp",)),0)]:
            lands=(table,U,U,U,fourth)
            hands=[[ml.FULL]*4+[int(t>=6)*ml.FULL] for t in range(8)]
            _,entry,_=ml.supply(lands,hands)
            self.assertFalse(entry(0,4)[0])
            self.assertFalse(entry(0,5)[0])
            self.assertEqual(entry(0,6)[0],ml.FULL*available)

    def test_late_activation_cannot_reshuffle_opening_land_order(self):
        def report(source):
            return m.evaluate(deck("{6}",source,land("U",30,"","Basic Land — Island"),
                            land("",4,"{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.")))
        before,after=report(land("")),report(land("C",1,TEMPLE))
        self.assertEqual(before["opening"],after["opening"])
        self.assertGreater(after["paid"],before["paid"])

    def test_early_drops_do_not_count_threshold_output(self):
        table=ml.classify("land",TEMPLE.lower(),("C",),())
        self.assertEqual([r["ready"] for r in deal([U,U,U,table],[1,2,3,4])],[1,1,0])
