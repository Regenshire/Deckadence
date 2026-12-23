"""Paid spells, simultaneous triggers, recoverable sources and counterexamples."""
from collections import Counter
from itertools import permutations
from unittest import TestCase

from commander import engine_clock as engine, evoke_clock as evoke, evoke_support as es
from commander import trigger_clock as clock
from test_mana_base import spell

C,U,G,B,R=(es.ml.mask(c) for c in "CUGBR")
RETURN="When this creature enters, you may return target card from your graveyard to your hand."
CREATURE=RETURN.replace("target card","target creature card")
DRAW="When this creature enters, draw two cards."
MULT="If a triggered ability of another Elemental you control triggers, it triggers an additional time."
ETB="If a permanent entering causes a triggered ability of a permanent you control to trigger, that ability triggers an additional time."
THRONE=("As this creature enters, choose a creature type.\n"
        "If a triggered ability of another creature you control of the chosen type triggers, it triggers an additional time.")
RITUAL=("As an additional cost to cast this spell, sacrifice a creature.\n"
        "Add an amount of {B} equal to the sacrificed creature's mana value.")
INCUBATOR="As this artifact enters, choose a creature type.\nCreature spells of the chosen type cost {2} less to cast."
ALTAR="Sacrifice a creature: Add {C}{C}."
RAINBOW="Sacrifice a creature: Add one mana of any color."
FOOD=("Exile a creature you control: Add X mana of any one color, where X is 1 plus the exiled creature's mana value. "
      "Spend this mana only to cast creature spells.")
ECHO="Whenever a creature enters, you may add an amount of {C} equal to the number of creatures you control that share a creature type with it."
FREE="If you control a commander, you may cast this spell without paying its mana cost.\nCounter target noncreature spell."


def face(rule,code="{6}",kind="Creature — Elemental",toughness="3"):
    c=spell("card",code,rule,kind=kind)
    return engine._face(dict(c,toughness=toughness),"elemental","evoke")


def deal(hand,n=4,setup=(),*,masks=None):
    board=es.Board(("R",))
    for rule in setup:
        board.add(face(rule))
    t=clock.Table(("l",)*99,{"l":clock.ml.Land(C,"open",())},{},{},1)
    t.hand=list(hand)
    t.pile=["blank"]*70
    faces=dict(hand,blank=face("","{1}","Instant"))
    pool=tuple(es.Source(m) for m in (masks if masks is not None else [C]*n))
    out=Counter()
    evoke.resolve(t,faces,7,4,("R",),out,initial=(board,pool))
    return out,t


class JointPayment(TestCase):
    def test_spent_sources_cannot_be_reused(self):
        hand={"one":face(DRAW),"two":face(DRAW)}
        self.assertEqual(deal(hand,7)[0]["casts"],1)
        self.assertEqual(deal(hand,8)[0]["casts"],2)
        self.assertTrue(deal(hand,8)[0]["sameTurn"])

    def test_pip_matching_flexible_and_restricted(self):
        for items in permutations((U,U|B,C)):
            left=es.pay(tuple(es.Source(m) for m in items),(2,(U,B)),"instant")
            self.assertEqual(left,(es.Source(C),))
        pool=(es.Source(C,U,"elemental"),es.Source(0,U,"creature"))
        self.assertIsNone(es.pay(pool,(1,(U,)),"instant"))
        self.assertEqual(es.pay(pool,(2,(U,U)),"creature — elemental"),())
        self.assertEqual(len(es.pay(pool,(1,()),"instant")),1)
        self.assertEqual(es.pay((),(0,()),"creature"),())

    def test_hybrid_match_agrees_with_existing_mana_checker(self):
        from itertools import combinations_with_replacement
        for masks in combinations_with_replacement((C,U,B,G,U|B,U|B|G),3):
            for pips in ((U,B,G),(U|G,U,U|B),(U,U,B),(U|G,B)):
                price=(3,pips)
                self.assertEqual(es.pay(tuple(es.Source(m) for m in masks),price,"") is not None,
                                 clock._paid(masks,price))

    def test_only_unspent_mana_can_answer_removal(self):
        hand={"x":face(DRAW),"save":face("Counter target spell.","{U}{U}","Instant")}
        for masks,yes in (([C]*4+[U],0),([C]*4+[U,U],1),([C,C,U,U],0)):
            outcome=deal(hand,masks=masks)[0]
            self.assertEqual((outcome["respond"],outcome["exposed"]),(yes,1-yes))
        hand["save"]=face(FREE,"{2}{U}","Instant")
        self.assertEqual(deal(hand)[0]["respond"],1)

    def test_pitched_answer_no_longer_in_hand(self):
        hand={"x":face(DRAW+"\nEvoke—Exile a blue card from your hand."),
              "save":face(FREE,"{2}{U}","Instant")}
        hand["save"]=hand["save"]._replace(event=hand["save"].event._replace(colors=("U",)))
        outcome=deal(hand,0)[0]
        self.assertEqual((outcome["pitch"],outcome["respond"],outcome["exposed"]),(1,0,1))

    def test_commander_must_pay_before_entry_turn_evoke(self):
        for ready,expected in ((6,0),(7,1)):
            t=clock.Table(("l",)*99,{"l":clock.ml.Land(R,"open",())},{},{},1)
            t.hand=["x"]
            t.field=["l"]*ready
            t.pile=["blank"]*80
            out=Counter()
            evoke.arrive(t,{"x":face(DRAW),"blank":face("","{1}","Instant")},(3,(R,)),
                         "creature — elemental",4,("R",),out)
            self.assertEqual(out["onEntry"],expected)
            self.assertEqual(out["casts"],1)


class TriggerOrder(TestCase):
    def test_additive_trigger_modifiers_see_different_events(self):
        for setup,copies,repeat,draw in (((),1,1,4),((ETB,),1,2,8),((MULT,),2,4,12),
                                         ((THRONE,),2,4,12),((ETB,MULT),2,6,18),((MULT,THRONE),3,9,24)):
            out,t=deal({"x":face(DRAW)},setup=setup)
            self.assertEqual((out["copies"],out["extraTriggers"],70-len(t.pile)),(copies,repeat,draw))
            self.assertEqual(t.grave,["x"])

    def test_cannot_count_multiplier_from_hand_for_free(self):
        hand={"x":face(DRAW),"aid":face(MULT,"{4}")}
        self.assertEqual(deal(hand,7)[0]["copies"],1)
        self.assertEqual(deal(hand,8)[0]["copies"],2)
        self.assertEqual(deal(hand,7)[0]["setupPaid"],0)

    def test_separate_paid_multipliers_can_stack(self):
        hand={"x":face(DRAW),"aid":face(MULT,"{4}")}
        nine=deal(hand,8,setup=(THRONE,))[0]
        self.assertEqual((nine["copies"],nine["extraTriggers"]),(3,9))
        four=deal(hand,7,setup=(THRONE,))[0]
        self.assertEqual((four["copies"],four["extraTriggers"]),(2,4))

    def test_cast_only_words_never_yield_a_second_draw(self):
        out,t=deal({"x":face("When you cast this spell, draw two cards.")},setup=(ETB,MULT))
        self.assertEqual((out["copies"],out["castDraw"],out["extraTriggers"],len(t.hand)),(2,2,0,2))

    def test_extra_return_triggers_do_not_duplicate_original(self):
        out,t=deal({"x":face(RETURN)},setup=(ETB,MULT))
        self.assertEqual((out["copies"],out["returned"],t.hand.count("x")),(2,1,1))
        self.assertNotIn("x",t.grave)

    def test_attack_occurs_after_the_main_phase(self):
        text="Whenever this creature enters or attacks, each opponent loses 2 life. You gain 2 life and draw a card."
        for setup,draw in (((),3),((ETB,),5),((MULT,),10)):
            out,t=deal({"x":face(text)},setup=setup)
            self.assertEqual((out["casts"],70-len(t.pile)),(1,draw))


class RecastTest(TestCase):
    def test_two_distinct_payments_are_not_a_loop(self):
        for mana,expected in ((4,1),(7,1),(8,2),(12,3)):
            out,t=deal({"x":face(RETURN)},mana)
            self.assertEqual((out["casts"],out["loop"],out["returned"]),(expected,0,expected))
            self.assertEqual(t.hand.count("x"),1)

    def test_incubator_discounts_each_cast_successively(self):
        out,_=deal({"x":face(CREATURE)},setup=(INCUBATOR,))
        self.assertEqual((out["casts"],out["sameRecast"],out["loop"]),(2,1,0))

    def test_paid_altar_uses_both_bodies_and_stops_at_proof(self):
        for support,kept in ((ALTAR,0),(FOOD,0),(ECHO,1)):
            out,t=deal({"x":face(CREATURE)},setup=(support,))
            self.assertEqual((out["casts"],out["loop"],out["loopKeepsBodies"]),(2,1,kept))
            self.assertEqual(t.hand.count("x"),1)
        self.assertFalse(deal({"x":face(CREATURE)},n=3,setup=(ALTAR,))[0]["casts"])
        self.assertFalse(deal({"x":face(CREATURE)},setup=(RAINBOW,))[0]["loop"])
        self.assertTrue(deal({"x":face(CREATURE)},setup=(RAINBOW,INCUBATOR))[0]["loop"])

    def test_paid_ritual_requires_black_and_general_recovery(self):
        for rule,extra,expected in ((RETURN,B,1),(RETURN,C,0),(CREATURE,B,0)):
            hand={"x":face(rule),"s":face(RITUAL,"{B}","Instant")}
            out,t=deal(hand,masks=(C,C,C,C,extra))
            self.assertEqual((out["loop"],out["loopKeepsBodies"]),(expected,expected))
            self.assertEqual(t.hand.count("x"),1)
        out,_=deal({"x":face(RETURN,"{4}"),"s":face(RITUAL,"{B}","Instant")},masks=(C,C,C,C,B))
        self.assertFalse(out["loop"])  # Four returned mana cannot finance the next five.

    def test_returned_native_cost_must_still_pay_correct_pips(self):
        out,_=deal({"x":face(CREATURE+"\nEvoke {1}{U}")},setup=(RAINBOW,))
        self.assertEqual((out["casts"],out["loop"]),(2,1))

    def test_missing_recovery_or_pieces_stay_finite(self):
        out,_=deal({"x":face(DRAW)},setup=(ALTAR,))
        self.assertEqual((out["casts"],out["loop"],out["extraTriggers"]),(1,0,1))
        out,_=deal({"x":face(CREATURE),"aid":face(ALTAR,"{3}","Artifact")},n=6)
        self.assertEqual((out["casts"],out["loop"]),(1,0))
