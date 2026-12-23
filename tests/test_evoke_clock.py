"""Resolve original and token separately, including the costs of another cast."""
from collections import Counter
from unittest import TestCase

from commander import engine_clock as engine, evoke_clock as evoke, trigger_clock as clock
from test_mana_base import spell

C=clock.ml.mask("C")
U=clock.ml.mask("U")


def face(text,price="{5}",colors=()):
    c=spell("x",price,text,kind="Creature — Elemental")
    return engine._face(dict(c,colors=colors),"elemental","evoke")


def play(piece,source=C,n=4,turn=6,spare=None):
    t=clock.Table(("l",)*99,{"l":clock.ml.Land(source,"open",())},{},{},11)
    t.field=["l"]*n
    t.hand=["x"]+([] if spare is None else ["other"])
    t.pile=["filler"]*50
    out=Counter()
    blank=face("",price="{1}")
    evoke.resolve(t,{"x":piece,"other":spare,"filler":blank},turn,4,("R",),out)
    return out,t


class RepeatingEntry(TestCase):
    def test_native_three_mana_draws_four_with_a_copy(self):
        card=face("When this creature enters, draw two cards.\nEvoke {2}{U}")
        r,t=play(card,U,3)
        self.assertEqual((r["copies"],r["extraTriggers"],r["drawn"],r["saved"]),(1,1,2,0))
        self.assertEqual(len(t.hand),5)  # draw for turn plus four
        self.assertEqual(play(card,C,3)[0]["copies"],0)
        self.assertEqual(play(card,C,4)[0]["copies"],1)

    def test_cast_trigger_draws_only_on_original(self):
        card=face("When you cast this spell, draw two cards.\nEvoke {2}{U}")
        r,t=play(card,U,3)
        self.assertEqual((r["copies"],r["castDraw"],r["extraTriggers"],len(t.hand)),(1,2,0,3))
        cast=face("When this creature enters, if you cast it, return all non-Elemental creatures to their owners' hands.")
        self.assertEqual(play(cast)[0]["extraTriggers"],0)

    def test_returned_original_requires_another_payment(self):
        card=face("When this creature enters, you may return target creature card from your graveyard to your hand.","{6}")
        r,t=play(card,turn=4)
        self.assertEqual((r["copies"],r["returned"],r["recast"],r["saved"]),(3,3,2,6))
        self.assertEqual(t.hand.count("x"),1)
        self.assertNotIn("x",t.grave)
        self.assertEqual(play(card,n=3,turn=4)[0]["copies"],0)

    def test_haste_attack_is_third_draw(self):
        card=face("Whenever this creature enters or attacks, each opponent loses 2 life. You gain 2 life and draw a card.")
        r,t=play(card)
        self.assertEqual((len(t.hand),r["drawn"],r["drain"],r["copies"]),(4,1,1,1))

    def test_pitch_requires_another_physical_card_of_the_right_color(self):
        card=face("When this creature enters, destroy target creature.\nEvoke—Exile a red card from your hand.",colors=("R",))
        for spare,expected in ((None,0),(face("",colors=("U",)),0),(face("",colors=("R",)),1)):
            r,_=play(card,n=0,spare=spare)
            self.assertEqual((r["copies"],r["pitch"],r["potential"],r["extraTriggers"]),(expected,expected,expected,0))

    def test_no_free_removal_or_sacrifice_fodder(self):
        for rule in ("destroy target nonartifact, nonblack creature.",
                     "you may sacrifice another creature. When you do, destroy target creature an opponent controls.",
                     "draw a card if an opponent has more cards in hand than you."):
            r,t=play(face("When this creature enters, "+rule))
            self.assertEqual((r["copies"],r["potential"],r["extraTriggers"],len(t.hand)),(1,1,0,1))

    def test_nonmember_and_additional_cost_are_ineligible(self):
        c=spell("a","{6}","When this creature enters, draw two cards.",kind="Creature — Bird")
        self.assertFalse(engine._face(c,"elemental","evoke").event.eligible)
        self.assertFalse(face("As an additional cost to cast this spell, sacrifice a land.").event.eligible)

    def test_token_consumes_no_second_card_and_never_replaces_itself(self):
        r,t=play(face("When this creature enters, draw a card."),turn=3)
        self.assertEqual((r["copies"],r["extraTriggers"],r["recast"]),(1,1,0))
        self.assertEqual(t.grave.count("x"),1)
