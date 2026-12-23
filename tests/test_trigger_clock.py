"""Physical turns, independent of commander names and reference scores."""
from collections import Counter
from unittest import TestCase

from commander import commander_triggers as ct, mana_lands as ml, trigger_clock as clock
from test_mana_base import deck, land, spell

G=ml.mask("G")
U=ml.mask("U")
C=ml.mask("C")
OPEN=ml.Land(G,"open",())
PRICE=(7,(G,))


def start():
    t=clock.Table(("land",)*99,{"land":OPEN},{},{},42)
    t.pile=["land"]*70
    return t


def attack(table,price=PRICE,natural=False,grants=()):
    b=Counter()
    clock._attack(table,price,"creature","deploy",1,{"land":4,"haste":2},grants,natural,3,b)
    return b


class Clock(TestCase):
    def test_seventh_land_is_an_entry_without_an_attack(self):
        b=attack(start())
        self.assertEqual((b["entered"],b["entryHit"],b["attack"],b["attackHit"]),(1,1,0,0))
        self.assertEqual((b["laterCards"],b["saved"]),(1,4))

    def test_early_or_hasty_entry_can_attack(self):
        for b in (attack(start(),(6,(G,))),attack(start(),natural=True)):
            self.assertEqual((b["attack"],b["saved"],b["laterCards"]),(1,8,0))

    def test_entry_grant_cannot_apply_retroactively(self):
        self.assertEqual(clock._hasty("whenever a creature you control with flying enters, it gains haste until end of turn.",set(),True),"entry")
        self.assertFalse(clock._hasty("whenever a creature you control with flying enters, it gains haste until end of turn.",set(),False))
        self.assertFalse(clock._hasty("whenever you cast a creature spell, it gains haste until end of turn.",set(),True))
        self.assertEqual(clock._hasty("other dragons you control have haste.",{"dragon"},True),"static")
        for static in (False,True):
            t=start()
            t.pile[-8]="haste"
            b=attack(t,grants={"haste"} if static else set())
            self.assertEqual((b["attack"],b["saved"]),(int(static),6 if static else 2))

    def test_return_to_command_zone_after_temporary_visit(self):
        t=start()
        t.hand.append("visit")
        t.tools["visit"]=clock.Tool((4,(G,)),"visit")
        b=Counter()
        clock._attack(t,PRICE,"creature","recover",2,{"land":1},set(),False,0,b)
        self.assertEqual((b["visit"],b["attackHit"],b["secondAttack"],b["laterCards"]),(1,1,0,0))

    def test_first_look_exhausts_the_entire_sample(self):
        pile=["miss"]*8+["big","small","big"]
        self.assertEqual(clock._look(pile,{"big":5,"small":4},3,(),0),"big")
        self.assertIsNone(clock._look(pile,{"big":5,"small":4},3,(),0))
        self.assertEqual(len(pile),10)

    def test_restored_lands_cannot_repeat(self):
        t=start()
        t.pile=["spell"]*20+["land"]*2
        self.assertEqual([clock._mill(t,2,{"land":1}) for _ in range(3)],[True,True,False])
        t.grave=["land"]
        self.assertTrue(clock._mill(t,2,{"land":1}))
        self.assertEqual(t.grave,["spell","spell"])

    def test_two_mills_have_independent_deadlines_and_no_entry(self):
        for cost,hits in ((7,0),(6,1),(5,2)):
            b=Counter()
            clock._attack(start(),(cost,(G,)),"creature","recover",3,{"land":1},set(),False,0,b)
            self.assertEqual(b["attackHit"]+b["secondAttackHit"],hits)
            self.assertEqual(b["laterCards"],2-hits)

    def test_filter_and_restricted_mana_cannot_pay_for_everything(self):
        ls={"u":ml.Land(U,"open",()),"f":ml.Land(C,"open",(),convert=(U,(G,G))),
            "r":ml.Land(C,"open",(),extra=G,restrict="dragon creature")}
        pay=lambda keys,price,line="":clock._payment(keys,ls,(),(),price,line)
        self.assertEqual(pay("uf",(2,(G,G))),0)
        self.assertIsNone(pay("uf",(3,(G,G,U))))
        self.assertIsNone(pay("r",(1,(G,)),"creature"))
        self.assertEqual(pay("r",(1,(G,)),"creature — dragon"),0)
        self.assertEqual(clock._price((5,(G,G)),9),(2,(G,G)))

    def test_search_and_one_shot_mana_are_spent(self):
        t=start()
        t.hand=["tool"]
        t.queries[("basic",)]=("land",)
        t.tools["tool"]=clock.Tool((1,()),"search",("basic",),2)
        t.treasure=(G,)
        self.assertTrue(t.prepare_one())
        self.assertEqual(len(t.pile),68)
        self.assertEqual((len(t.field),len(t.ready),t.treasure),(2,0,()))
        self.assertFalse(t.prepare_one())
        self.assertIsNone(t.pay((1,())))

    def test_station_does_not_drain_before_threshold(self):
        for power in (0,1,2):
            t=start()
            t.hand[-1]="body"
            b=Counter()
            clock._station(t,(4,(G,)),"artifact",2,8,1,{"body":(power,(2,(G,)))},b)
            self.assertEqual(b["charged"],int(power==2))
            self.assertEqual(b["drain"],int(power==2))
            self.assertEqual(b["activations"],3 if power else 0)
            self.assertEqual(b["sacrificesOnline"],int(power==2))
            self.assertEqual(b["paidDraws"],2 if power else 0)

    def test_activation_shares_mana_with_new_body(self):
        t=start()
        t.hand[-1]="body"
        b=Counter()
        clock._station(t,(4,(G,)),"artifact",2,8,1,{"body":(8,(7,(G,)))},b)
        self.assertEqual((b["charged"],b["drain"],b["activations"]),(1,0,0))

    def test_order_invariant_and_short_deck_fallback(self):
        wolf=dict(spell("wolf","{4}",kind="Creature — Wolf"),quantity=30)
        cards=deck("{5}{G}",land("G",39),wolf)
        leader=cards[0]
        baseline=ct._deploy(cards,leader,"wolf",4,99,.5)
        one=clock.measure(cards,leader,baseline,trials=128)
        two=clock.measure(list(reversed(cards)),leader,baseline,trials=128)
        self.assertEqual(one,two)
        self.assertEqual(one["cards"],one["entryHit"]+one["attackHit"])
        self.assertGreater(one["saved"],0)
        self.assertEqual(one["units"],one["saved"]/2)
        self.assertEqual(clock.measure(cards[:-1],leader,baseline),baseline)
        self.assertEqual(clock.measure(cards,leader,None),None)

    def test_missing_color_stops_actual_output(self):
        cards=deck("{1}{U}",land("G",42))
        r=clock.measure(cards,cards[0],dict(kind="recover",sample=3,targets=[cards[1]["oracleId"]]),trials=32)
        self.assertEqual((r["entered"],r["cards"],r["units"]),(0,0,0))
