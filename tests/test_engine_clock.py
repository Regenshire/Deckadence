from collections import Counter
from unittest import TestCase

from commander import engine_clock as e, trigger_clock as t, win_requirements
from test_mana_base import deck, land, spell

GREEN=t.ml.mask("G")
OPEN=t.ml.Land(GREEN,"open",())


def board():
    x=t.Table(("g",)*99,{"g":OPEN},{},{},22)
    x.field=["g"]*4
    x.drops=1
    return x


def creature(v=3,tag="",member=True,stat=3):
    return e.Face("creature",(v,()),v,member,stat,tag)


class PermissionTest(TestCase):
    def test_discover_skips_lands_and_over_limit_then_stops(self):
        f={"land":e.Face("land",None,0,False,0,""),"first":creature(4),"big":creature(5),"next":creature(2)}
        pile=["next","first","big","land"]
        self.assertEqual(e._discover(pile,f,4),"first")
        self.assertEqual(pile[-1],"next")
        self.assertIsNone(e._discover(pile,f,1))
        self.assertEqual(len(pile),3)

    def test_no_second_discover_on_entry_or_extra_mana_for_targeted_spell(self):
        x=board()
        x.hand=["more"]
        x.pile=["spell"]*40
        f={"more":creature(1),"spell":e._face(spell("s","{2}","Destroy target artifact.",kind="Instant"),"wolf","discover")}
        for turn,expected in ((7,1),(6,2)):
            out=Counter()
            e._discover_turns(x,f,3,turn,out)
            self.assertEqual((out["cards"],out["saved"]),(expected,0))

    def test_paid_second_trigger_requires_a_later_creature(self):
        for available,repeat in ((creature(3),1),(creature(7),0),(creature(1,member=False),0)):
            x=board()
            x.hand=["more"]
            x.pile=["hit"]*40
            out=Counter()
            e._discover_turns(x,{"hit":creature(2,"free",False),"more":available},3,6,out)
            self.assertEqual(out["repeat"],repeat)
            self.assertEqual(out["saved"],2*(1+repeat))

    def test_no_free_play_of_milled_permanent(self):
        for value,hits in ((3,1),(8,0)):
            x=board()
            x.hand=[]
            x.pile=["card"]*40
            out=Counter()
            e._exile(x,{"card":creature(value,"permanent")},6,False,out)
            self.assertEqual((out["exiled"],out["cards"]),(3,hits))

    def test_exiled_lands_still_require_land_drops(self):
        for other in (True,False):
            x=board()
            x.hand=["g"] if other else []
            x.pile=["g"]*3+["dead"]
            f={"g":e.Face("land",None,0,False,0,"land"),"dead":creature(8)}
            out=Counter()
            e._exile(x,f,6,False,out)
            self.assertEqual((out["exiled"],out["landPlays"]),(3,int(not other)))

    def test_evoking_no_double_credit_for_other_prices(self):
        for rule in ("Evoke {1}{W}","This spell costs {3} less to cast.","As an additional cost to cast this spell, discard a card."):
            card=spell("s","{6}",rule,kind="Creature — Wolf")
            self.assertNotEqual(e._face(card,"wolf","evoke").tag,"copy")
        self.assertEqual(e._face(spell("s","{5}","Changeling",kind="Creature — Shapeshifter"),"wolf","evoke").tag,"copy")

    def test_evoke_uses_a_card_in_hand_and_four_mana(self):
        for mana,expected in ((3,0),(4,1)):
            x=board()
            x.field=["g"]*mana
            x.hand=["piece"]
            x.pile=["dead"]*10
            out=Counter()
            card=creature(7,"copy")._replace(event=e.evoke_clock.Event(eligible=True,discount=True))
            e.evoke_clock.resolve(x,{"piece":card,"dead":creature()},6,4,(),out)
            self.assertEqual((out["copies"],out["short"],out["saved"]),(expected,expected,3*expected))

    def test_tutor_cannot_turn_a_changeling_instant_into_a_body(self):
        x=board()
        x.hand=[]
        x.pile=["spell"]*20
        out=Counter()
        e._team(x,{"spell":e.Face("kindred instant",(1,()),1,True,0,"")},4,out)
        self.assertFalse(out["found"])
        self.assertFalse(out["bonusPower"])

    def test_new_tutor_body_buffs_attacker_but_waits_to_attack(self):
        x=board()
        x.hand=[]
        x.pile=["spell"]*20+["wolf"]
        out=Counter()
        e._team(x,{"spell":creature(8,member=False),"wolf":creature()},6,out)
        self.assertEqual((out["productive"],out["team"],out["bonusPower"]),(1,0,1))

    def test_locus_only_counts_a_marked_land_once(self):
        x=board()
        x.field=x.ready=["post","g","all"]
        f={"post":e.Face("land — locus",None,0,False,0,"post"),
           "all":e.Face("land",None,0,False,0,"all"),"g":e.Face("land",None,0,False,0,"")}
        self.assertEqual(e._land_output(x,f,set()),1)
        self.assertEqual(e._land_output(x,f,{0,1,2}),2)

    def test_gate_types_must_use_distinct_lands_and_keep_grant_in_play(self):
        maze=dict(land("C",1,"If you control ten or more Gates with different names, you win the game."),oracleId="finish")
        grants=spell("ability","{2}","Put an everything counter on target land.\nEach land with an everything counter on it is every land type in addition to its other types.")
        gates=[dict(land("C",1,kind="Land — Gate"),oracleId=str(j)) for j in range(8)]
        all_types=dict(land("C",1,"This land is every nonbasic land type."),oracleId="all")
        def check(*xs):
            return win_requirements.assess([maze,*gates,all_types,*xs],{})["finish"]
        self.assertFalse(check(grants).get("conditionalTypes"))
        self.assertFalse(check(land("G")).get("conditionalTypes"))
        data=check(land("G"),grants)
        self.assertEqual(len(data["sources"]),9)
        self.assertTrue(data["conditionalTypes"])
        self.assertFalse(data["supported"])

    def test_incomplete_and_unrelated_text_do_not_receive_any_engine(self):
        cards=deck("{3}",land("G",36))
        self.assertIsNone(e.measure(cards,cards[0]))
        self.assertIsNone(e._plan("Other creatures you control have evoke {4}.","creature","x"))
