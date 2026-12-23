"""Additional mana costs in early opportunities and actual curve payments."""
from itertools import combinations, permutations
from math import comb
from unittest import TestCase
from unittest.mock import patch

from commander import competitive, mana_base as m, mana_support, opening_mana
from test_mana_base import deck, land, spell

LUCK = ("If this card is in your opening hand and you're not the starting player, you may begin "
        "the game with this land on the battlefield with a luck counter on it. If you do, exile a card from your hand.\n"
        "{T}: Add {C}. If this land has a luck counter on it, instead add one mana of any color.")
DISCARD = ("If this artifact would enter, you may discard a land card instead. If you do, put this artifact "
           "onto the battlefield. If you don't, put it into its owner's graveyard.\n{T}: Add one mana of any color.")
IMPRINT = ("Imprint — When this artifact enters, you may exile a nonartifact, nonland card from your hand.\n"
           "{T}: Add one mana of any of the exiled card's colors.")


def row(i, text="", types="Instant", colors=()):
    return dict(oracleId=i,quantity=1,type_line=types,colors=colors,text=text)


class OpeningCosts(TestCase):
    def test_exact_pregame_singleton(self):
        library=[row(i) for i in range(99)]
        library[0]=row(0,LUCK,"Legendary Land")
        # Three fixed cards must be present. The land must occur in one
        # of the first seven slots and be held by a nonstarting player.
        chance=competitive.opportunity(library,{0},{1},{2})
        self.assertAlmostEqual(chance,comb(10,3)/comb(99,3)*7/10*3/4)
        self.assertAlmostEqual(competitive.opportunity(library,{0,3},{1},{2}),
                               comb(10,3)/comb(99,3)+(comb(10,3)/comb(99,3)-comb(10,4)/comb(99,4))*7/10*3/4)

    def test_combinations_agree_with_four_independent_assignments(self):
        library=[row(0,DISCARD,"Artifact"),row(1,IMPRINT,"Artifact"),row(2,LUCK,"Land"),
                 row(3,"","Land"),row(4,colors=["U"]),row(5,colors=["G"]),
                 row(6),row(7),row(8),row(9),row(10)]
        answers={4,6,7}
        pieces={1,3,5,7}
        extra={0,4,8}
        def works(hand,can_start):
            for a,b,c in permutations(hand,3):
                if a not in answers or b not in pieces or c not in extra:
                    continue
                rest=set(hand)-{a,b,c}
                if (2 in rest and can_start or 0 in rest and rest & {2,3}
                        or 1 in rest and rest & {4,5}):
                    return True
            return False
        for n in (5,7,9,10):
            expected=0
            for hand in combinations(range(11),n):
                if works(hand,False):
                    expected+=1
                elif works(hand,True):
                    expected+=min(7,n)/n*3/4
            actual=competitive.opportunity(library,{0,1,2},answers,pieces,n,setup=extra)
            self.assertAlmostEqual(actual,expected/comb(11,n))

    def test_same_card_cannot_be_exiled_and_held_for_protection(self):
        library=[row(0,IMPRINT,"Artifact"),row(1,colors=["U"]),row(2)]
        library.extend(row(i) for i in range(3,10))
        self.assertEqual(competitive.opportunity(library,{0},{1},{2}),0)
        library[3].update(type_line="Artifact Creature",colors=["U"])
        self.assertEqual(competitive.opportunity(library,{0},{1},{2}),0)
        library[3].update(type_line="Creature")
        self.assertEqual(competitive.opportunity(library,{0},{1},{2}),1)

    def test_front_face_only(self):
        c=row(1,"","Instant // Land",["U","R"])
        c.update(layout="modal_dfc",faces_json=[dict(mana_cost="{U}"),dict(mana_cost="{R}")])
        self.assertEqual(opening_mana.imprint_colors(c),("U",))
        self.assertNotIn("land",opening_mana.front_types(c))

    def test_pregame_and_later_draws_have_different_colors(self):
        source=land("WUBRGC",1,LUCK)
        def pay(code,first):
            hands=[[m.FULL if t>=first else 0] for t in range(8)]
            with patch.object(m,"_hands",return_value=hands):
                return m.evaluate(deck(code,source))["tests"]["commander"]["paid"]
        self.assertEqual(pay("{U}",0),.75)
        self.assertEqual(pay("{C}",0),1)
        self.assertEqual(pay("{U}",1),0)
        self.assertEqual(pay("{C}",1),1)
        self.assertEqual(pay("{C}{U}",0),0)

    def test_luck_choice_is_fixed_across_paid_setup_and_payoff(self):
        source=land("WUBRGC",1,LUCK)
        maker=spell("rock","{C}","{T}: Add {W}.","W")
        with patch.object(m,"_hands",return_value=[[m.FULL,m.FULL]]*8):
            report=m.evaluate(deck("{U}{W}",source,maker))
        self.assertEqual(report["tests"]["commander"]["paid"],0)

    def test_land_discard_cannot_also_pay(self):
        rock=spell("discard","{0}",DISCARD,"WUBRG")
        def pay(code,n):
            with patch.object(m,"_hands",return_value=[[m.FULL]*(1+n)]*8):
                return m.evaluate(deck(code,land("C",n),rock))["tests"]["commander"]["paid"]
        self.assertEqual(pay("{U}",0),0)
        self.assertEqual(pay("{U}",1),1)
        self.assertEqual(pay("{1}{U}",1),0)
        self.assertEqual(pay("{1}{U}",2),1)
        self.assertEqual(pay("{U}{U}",2),0)

    def test_imprint_excludes_test_card_and_cannot_invent_colors(self):
        rock=spell("imprint","{0}",IMPRINT,"WUBRG")
        blue=dict(spell("blue","{U}",kind="Instant"),colors=["U"])
        with patch.object(m,"_hands",return_value=[[m.FULL]*99]*8):
            report=m.evaluate(deck("{U}",rock,blue))
            self.assertEqual(report["tests"]["commander"]["paid"],1)
            self.assertEqual(report["tests"]["blue"]["paid"],0)
            self.assertEqual(m.evaluate(deck("{B}",rock,blue))["tests"]["commander"]["paid"],0)
            with patch.object(m,"_hands",return_value=[[m.FULL]+[0]*98]*8):
                self.assertEqual(m.evaluate(deck("{U}",rock,blue))["tests"]["commander"]["paid"],0)

    def test_speed_conditioned_on_a_separate_payment(self):
        rock=spell("a","{0}",DISCARD,"WUBRG")
        for n in (0,1,2,27):
            cards=deck("{U}",rock,land("C",n))
            pay=mana_support.payment(cards,1,99)
            self.assertAlmostEqual(pay.coverage,1-(comb(98-n,9)+n*comb(98-n,8))/comb(98,9))
            self.assertIsNone(pay.ability.budget)
        rock=spell("b","{0}",IMPRINT,"WUBRG")
        blue=dict(spell("blue","{U}",kind="Instant"),colors=["U"])
        self.assertAlmostEqual(mana_support.payment(deck("{U}",rock,blue),1,99).coverage,9/98)


class TypeSupport(TestCase):
    def test_irregular_types_and_type_choice(self):
        from commander import local_scoring
        from test_local_scoring import fixture
        s=fixture()
        cards=s["cards"]
        cards[0].update(type_line="Legendary Creature — Elf Scout",
                        text="Other Elves you control get +1/+0.\nWhenever an Elf you control becomes tapped, draw a card.")
        cards[1].update(type_line="Creature — Elf")
        cards[2].update(type_line="Creature — Shapeshifter",text="Changeling (This card is every creature type.)")
        cards[3].update(type_line="Creature — Shapeshifter")
        cards[4].update(type_line="Artifact Creature — Golem",text=(
            "As this creature enters, choose a creature type.\n"
            "This creature is the chosen type in addition to its other types.\n"
            "If a triggered ability of another creature you control of the chosen type triggers, it triggers an additional time."))
        cards[5].update(type_line="Artifact",text="As this artifact enters, choose a creature type.")
        result=local_scoring.evaluate(s)
        self.assertEqual(set(result["commanderSupport"]),{"1","2","4"})
        self.assertEqual(result["commanderSupport"]["1"]["reasons"],["Type · Elf"])
        self.assertEqual(result["evidence"]["burst"],["4"])
        cards[0].update(text="Other Elves you control get +1/+0.")
        other=local_scoring.evaluate(s)
        self.assertNotIn("burst",other["evidence"])
        self.assertLess(other["winCondition"],result["winCondition"])
