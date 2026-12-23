"""Independent assignment and fixed-draw tests for conditional board mana."""
from itertools import combinations, permutations
from math import comb
from unittest import TestCase
from unittest.mock import patch

from commander import board_mana as board, competitive, mana_base as m, mana_support
from test_mana_base import deck, land, spell
from test_opening_mana import DISCARD, IMPRINT, LUCK

AMBER = "{T}: Add one mana of any color among legendary creatures and planeswalkers you control."
METAL = "Metalcraft — {T}: Add one mana of any color. Activate only if you control three or more artifacts."
CRADLE = "{T}: Add {G} for each creature you control."


def amber():
    return spell("amber","{0}",AMBER,"WUBRG","Legendary Artifact")


def metal():
    return spell("metal","{0}",METAL,"WUBRG","Legendary Artifact")


def legend(key="friend",price="{0}",color="R"):
    return dict(spell(key,price,kind="Legendary Creature"),colors=list(color))


def forced(cards, late=None):
    # Same deal across 4096 tests, with explicit support draw turns.
    lands, rocks, _, _ = m._inputs(cards)
    slots = m._nonland_slots(cards,lands,rocks)
    pos = {c["oracleId"]:i for i,c in slots}
    hands = [[m.FULL]*99 for _ in range(8)]
    for key, first in (late or {}).items():
        for t in range(first):
            hands[t][pos[key]] = 0
    with patch.object(m,"_hands",return_value=hands):
        return m.evaluate(cards)["tests"]


class BoardMana(TestCase):
    def test_amber_needs_real_color_and_never_the_target(self):
        self.assertEqual(forced(deck("{U}",amber()))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{R}",amber(),legend()))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{U}",amber(),legend()))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{C}",amber(),legend()))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{U}",amber(),legend(price="{U}",color="U")))["friend"]["paid"],0)
        self.assertFalse(board.matches(legend(color=""),board.AMBER))

    def test_amber_the_legend_has_to_be_castable_earlier(self):
        friend = legend(price="{B}",color="B")
        self.assertEqual(forced(deck("{1}{B}",amber(),land("C"),friend))["commander"]["paid"],0)
        cards = deck("{B}{B}",amber(),land("B"),friend)
        self.assertEqual(forced(cards)["commander"]["paid"],1)
        self.assertEqual(forced(cards,{"friend":2})["commander"]["paid"],0)
        self.assertEqual(forced(cards,{"amber":2})["commander"]["paid"],1)
        self.assertEqual(forced(cards,{"amber":3})["commander"]["paid"],0)

    def test_paired_commanders(self):
        partner = dict(legend(),role="partner")
        self.assertEqual(forced(deck("{R}",amber(),partner))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{G}",amber(),partner))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{R}",amber(),dict(partner,role="main")),{"friend":2})["commander"]["paid"],0)

    def test_artifact_count_and_payment_order(self):
        one,two=spell("a","{1}"),spell("b","{1}")
        self.assertEqual(forced(deck("{1}{U}",metal(),land("C"),one,two))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{1}{U}",metal(),land("C"),one,spell("b","{0}")))["commander"]["paid"],1)
        cards=deck("{2}{U}",metal(),land("C",2),one,two)
        self.assertEqual(forced(cards,{"a":2,"b":2})["commander"]["paid"],1)
        self.assertEqual(forced(cards,{"a":3})["commander"]["paid"],0)
        self.assertEqual(forced(deck("{2}{U}",metal(),land("C",2),one))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{U}",metal(),spell("a","{0}"),leader="Legendary Artifact"))["commander"]["paid"],0)

    def test_metalcraft_lands_consume_real_drops(self):
        self.assertEqual(forced(deck("{U}",metal(),land("C",2,kind="Artifact Land")))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{U}",metal(),land("C",1,kind="Artifact Land"),spell("a","{0}")))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{U}{U}",metal(),land("U"),land("C",2,kind="Artifact Land")))["commander"]["paid"],0)

    def test_creature_dependent_land(self):
        source=land("G",1,CRADLE,"Legendary Land")
        self.assertEqual(forced(deck("{G}",source))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{G}",source,legend()))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{G}{G}",source,legend()))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{G}{G}",source,legend(),legend("other")))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{G}{G}",source,legend(price="{G}",color="G")))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{U}",source,land("U"),legend()))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{U}{U}",source,land("U",2),legend()))["commander"]["paid"],1)

    def test_creature_land_has_summoning_sickness(self):
        dryad = land("G",1,kind="Land Creature — Forest Dryad")
        self.assertEqual(forced(deck("{G}",dryad))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{G}{G}",dryad,land("G")))["commander"]["paid"],1)

    def test_speed_uses_library_and_command_zone_separately(self):
        cards=deck("{3}",amber(),legend(),leader="Creature")
        self.assertAlmostEqual(mana_support.payment(cards,1,99).coverage,9/98)
        self.assertEqual(mana_support.payment(deck("{R}",amber()),1,99).coverage,1)
        self.assertEqual(mana_support.payment(deck("{4}",metal(),spell("a","{1}")),1,99).coverage,0)
        self.assertEqual(mana_support.payment(deck("{4}",metal(),spell("a","{1}"),spell("b","{2}")),1,99).coverage,
                         1 - (comb(96,9)+2*comb(96,8))/comb(98,9))

    def test_distinct_sources_and_support_in_small_library(self):
        lib=[amber(), metal(), land("G",1,CRADLE), legend(),
             spell("a","{1}"),spell("b","{0}"),spell("c","{1}",kind="Creature"),
             spell("d","{1}",kind="Creature"),spell("e","{2}",kind="Instant")]
        for i,c in enumerate(lib):
            c["oracleId"]=i
        answers={3,4,6}
        access={0,1,3,5,7}
        setup={4,7,8}
        for n in (4,5,6,7,8):
            def works(hand):
                for a,b,c in permutations(hand,3):
                    if a in answers and b in access and c in setup:
                        left=set(hand)-{a,b,c}
                        if ({0,3} <= left or 1 in left and len(left & {0,4,5})>=2
                                or 2 in left and len(left & {3,6,7})>=2):
                            return True
                return False
            total=sum(works(h) for h in combinations(range(len(lib)),n))
            self.assertAlmostEqual(competitive.opportunity(lib,{0,1,2},answers,access,n,setup=setup),
                                   total/comb(len(lib),n))

    def test_zero_cost_leader_and_artifact_partner(self):
        lib=[metal(),spell("one","{1}"),spell("answer","{U}",kind="Instant"),
             spell("goal","{1}",kind="Sorcery")]
        def chance(leaders,access="goal"):
            return competitive.opportunity(lib,{"metal"},{"answer"},{access},4,leaders=leaders)
        self.assertEqual(chance([]),0)
        self.assertEqual(chance([dict(spell("leader","{2}"),role="commander")]),1)
        self.assertEqual(chance([dict(spell("leader","{2}"),role="commander")],"one"),0)
        self.assertEqual(chance([legend(),dict(spell("leader","{3}"),role="partner")]),0)

    def test_legend_colors_and_legality(self):
        self.assertTrue(board.matches(dict(legend(), type_line="Legendary Planeswalker"),board.AMBER))
        self.assertFalse(board.matches(dict(legend(), type_line="Legendary Artifact"),board.AMBER))
        self.assertFalse(board.matches(dict(legend(), type_line="Creature"),board.AMBER))
        self.assertFalse(board.cheap(legend(price="{3}"),board.AMBER))
        self.assertFalse(board.cheap(spell("x","{X}"),board.METAL))
        self.assertFalse(board.cheap(spell("m","{0}",DISCARD),board.METAL))

    def test_cradle_cannot_pay_for_its_first_creature(self):
        source=land("G",1,CRADLE,"Legendary Land")
        friend=legend(price="{U}",color="U")
        self.assertEqual(forced(deck("{G}{U}",source,land("U"),friend))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{G}{U}",source,land("U"),friend),{"friend":2})["commander"]["paid"],0)
        self.assertEqual(forced(deck("{G}{G}",source,land("U"),friend))["commander"]["paid"],0)
        self.assertEqual(forced(deck("{G}{G}",source,land("U"),friend,legend("two")))["commander"]["paid"],1)
        self.assertEqual(forced(deck("{G}{G}",source,land("U"),friend,legend("two",price="{U}")))["commander"]["paid"],0)

    def test_metalcraft_rejects_wrong_setup_and_unavailable_artifacts(self):
        blue=spell("a","{U}")
        cards=deck("{1}{W}",metal(),land("C"),blue,spell("free","{0}"))
        self.assertEqual(forced(cards)["commander"]["paid"],0)
        cards=deck("{1}{W}",metal(),land("U"),blue,spell("free","{0}"))
        self.assertEqual(forced(cards)["commander"]["paid"],1)
        self.assertEqual(forced(cards,{"free":3})["commander"]["paid"],0)

    def test_activation_cannot_use_the_legend_that_is_being_cast(self):
        source=amber()
        leader=spell("lead","{R}",kind="Legendary Creature",main=False)
        other=spell("other","{U}",kind="Legendary Creature",main=False)
        cards=[leader,dict(other,role="partner"),source,dict(spell("filler",""),quantity=97)]
        self.assertEqual(forced(cards)["lead"]["paid"],0)
        self.assertEqual(forced(cards)["other"]["paid"],0)

    def test_no_turn_one_mana_from_fetching_a_creature_land(self):
        query="{T}, Sacrifice this land: Search your library for a Forest card, put it onto the battlefield, then shuffle."
        cards=deck("{G}",land("",1,query),land("G",1,kind="Land Creature — Forest Dryad"))
        sources,_,_,_=m._inputs(cards)
        hands=[[m.FULL if source.search else 0 for source in sources] for _ in range(8)]
        with patch.object(m,"_hands",return_value=hands):
            self.assertEqual(m.evaluate(cards)["tests"]["commander"]["paid"],0)

    def test_exhaustive_mixed_sources_and_overlapping_roles(self):
        # All payment types compete with reusable cards in the same hand.
        lib=[amber(),metal(),land("G",1,CRADLE),legend(),
             spell("imprint","{0}",IMPRINT),spell("discard","{0}",DISCARD),
             spell("a","{2}",kind="Creature"),spell("b","{0}"),
             dict(spell("answer","{U}",kind="Instant"),colors=["U"]),
             land("C",1,LUCK),spell("piece","{3}",kind="Sorcery")]
        for i,c in enumerate(lib):
            c['oracleId']=i
        answers={3,6,8}
        targets={2,4,7,8,10}
        extra={0,4,5,10}
        def works(hand,lucky):
            for a,b,c in permutations(hand,3):
                if a not in answers or b not in targets or c not in extra:
                    continue
                spare=set(hand)-{a,b,c}
                if (lucky and 9 in spare or {0,3}<=spare or 1 in spare and len(spare & {0,4,7})>=2
                    or {2,3,6}<=spare or 4 in spare and spare & {3,8} or 5 in spare and spare & {2,9}):
                    return True
            return False
        for n in (4,5,6,8,9):
            total=0.
            for hand in combinations(range(len(lib)),n):
                if works(hand,False):
                    total+=1
                elif works(hand,True):
                    total+=min(7,n)/n*3/4
            prob=competitive.opportunity(lib,{0,1,2,4,5,9},answers,targets,n,setup=extra)
            self.assertAlmostEqual(prob,total/comb(len(lib),n))
            self.assertEqual(prob,competitive.opportunity(list(reversed(lib)),{0,1,2,4,5,9},answers,targets,n,setup=extra))

    def test_same_land_drop_cannot_cover_two_colors_in_prior_setup(self):
        friend=legend(price="{U}",color="U")
        cards=deck("{R}{R}{G}",land("G",1,CRADLE),land("U"),land("R",2),friend)
        self.assertEqual(forced(cards)["commander"]["paid"],0)
        cards=deck("{R}{R}{G}",land("G",1,CRADLE),land("UR"),land("R"),friend)
        self.assertEqual(forced(cards)["commander"]["paid"],1)
