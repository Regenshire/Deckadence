"""Independent small-hand checks for the opening curve with conditional lands."""
from itertools import permutations
from unittest import TestCase

from commander import mana_base as m, mana_lands as ml, land_openings as op
from test_mana_base import deck, land, spell
from test_board_mana import CRADLE
from test_land_quality import SHOP, SANCTUM, FETCH

U = land("U",1,"","Basic Land — Island")
G = land("G",1,"","Basic Land — Forest")
TAPPED = land("U",1,"This land enters tapped.")
CR = land("G",1,CRADLE)
SA = land("W",1,SANCTUM)
WORK = land("C",1,SHOP)


def sequence(order,helpers=(),*,leaders=(),outside=()):
    """Deal one land per turn. Other targets remain outside the drawn cards."""
    cards=deck("{5}{U}",*order,*outside,*(c for _,c in helpers))
    cards.extend(leaders)
    index={}
    lands,rocks,_,_=m._inputs(cards,land_index=index)
    slots=m._nonland_slots(cards,lands,rocks)
    board=m._board_slots(cards,slots)
    times=[8]*99
    for turn,c in enumerate(order,1):
        pos=next(i for i,v in enumerate(lands) if v==index[c["oracleId"]] and times[i]==8)
        times[pos]=turn
    start={c["oracleId"]:t for t,c in helpers}
    for pos,c in slots:
        times[pos]=start.get(c["oracleId"],8)
    hands=[[ml.FULL if when<=t else 0 for when in times] for t in range(8)]
    before=op.openings(lands,hands)
    after=op.openings(lands,hands,board)
    for row,old in zip(after["turns"],before["turns"]):
        assert row["draw"]==old["draw"]
        assert row["ready"]==old["ready"]+row.get("conditional",0)
    return [r["ready"] for r in after["turns"]]


def body(code="{U}",kind="Creature",text=""):
    return spell("helper",code,text,kind=kind)


class ConditionalSequence(TestCase):
    def test_paid_earlier_on_this_board(self):
        for prior,arrival,code,hit in [(U,1,"{U}",1),(G,1,"{U}",0),(U,2,"{U}",0),
                                       (U,2,"{0}",1),(U,3,"{0}",0),(TAPPED,1,"{U}",0),
                                       (U,1,"{1}{U}",0),(U,1,"{G}",0)]:
            with self.subTest(prior=prior,start=arrival,code=code):
                self.assertEqual(sequence([prior,CR,U,G],[(arrival,body(code))]),[hit]*3)
        self.assertEqual(sequence([TAPPED,G,CR,U],[(2,body("{1}{U}"))]),[1]*3)

    def test_free_commander_or_partner(self):
        partner=dict(body("{0}"),role="partner",toughness="1")
        self.assertEqual(sequence([CR,U,G,U],leaders=[partner]),[1]*3)
        self.assertEqual(sequence([CR,U,G,U],leaders=[dict(partner,toughness="0")]),[0]*3)
        self.assertEqual(sequence([CR,U,G,U],[(8,dict(partner,role="main"))]),[0]*3)

    def test_target_must_really_be_fetched_and_ready(self):
        fetch=land("",1,FETCH)
        self.assertEqual(sequence([fetch,CR],[(1,body())],outside=[U])[0],1)
        self.assertEqual(sequence([fetch,CR],[(1,body())])[0],0)
        delayed=land("",1,"This land enters tapped.\n"+FETCH)
        self.assertEqual(sequence([delayed,CR],[(1,body())],outside=[U])[0],0)

    def test_token_creation_is_qualified(self):
        text="Create a 1/1 white Soldier creature token."
        for rule,hit in [(text,1),("Raid — "+text,0),(text+" Exile it at end of combat.",0)]:
            self.assertEqual(sequence([U,CR],[(1,body("{U}","Sorcery",rule))])[0],hit)

    def test_enchantments_and_aura_targets(self):
        self.assertEqual(sequence([U,SA],[(1,body())])[0],0)
        for line,rule,hit in [("Enchantment","",1),("Enchantment — Aura","Enchant creature",0),
                              ("Enchantment — Aura","Enchant land",1),("Enchantment — Saga","",0)]:
            self.assertEqual(sequence([U,SA],[(1,body("{U}",line,rule))])[0],hit)

    def test_only_one_conditional_land_on_same_sequence(self):
        helper=body("{U}","Enchantment Creature")
        self.assertEqual(sequence([U,CR,SA,G],[(1,helper)]),[1,0,0])

    def test_workshop_spends_mana_on_a_real_artifact(self):
        for price,hit in [("{0}",0),("{U}",0),("{U}{U}",0),("{1}{U}",1),
                          ("{4}",1),("{5}",0),("{C}{C}{C}{U}",1),("{C}{C}{C}{C}",0)]:
            self.assertEqual(sequence([U,WORK],[(2,body(price,"Artifact"))])[0],hit,price)
        self.assertEqual(sequence([U,WORK],[(3,body("{2}","Artifact"))])[0],0)
        self.assertEqual(sequence([U,WORK],[(1,body("{1}","Creature"))])[0],0)
        self.assertEqual(sequence([U,WORK],[(1,body("{1}","Artifact","As an additional cost to cast this spell, sacrifice a creature."))])[0],0)

    def test_workshop_matches_explicit_symbol_permutations(self):
        for code in ("{U}","{C}","{2}{U}","{1}{G}{U}","{2}{C}{U}","{C/U}{G}","{C}{C}{C}{C}","{5}"):
            size,pips=m.cost(code)
            requirements=pips+(ml.ANY,)*(size-len(pips))
            for prior in ([],[U],[G],[G,U]):
                # Independent assignment of pips and generic costs. Any
                # successful route must spend at least one Workshop mana.
                mana=[ml.mask(c["produces"]) for c in prior]+[ml.mask("C")]*3
                possible=any(any(i>=len(prior) for i in order) and
                             all(mana[i] & p for i,p in zip(order,requirements))
                             for order in permutations(range(len(mana)),size))
                order=prior+[WORK]+([] if prior else [U])
                self.assertEqual(sequence(order,[(1,body(code,"Artifact"))])[max(0,len(prior)-1)],
                                 possible,(code,prior))
