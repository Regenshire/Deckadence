"""Conditional mana needs actual spells and distinct, paid resources."""
from itertools import combinations
from unittest import TestCase

from commander import competitive
from test_board_mana import forced, CRADLE
from test_mana_base import deck, land, spell
from test_land_quality import SANCTUM, SHOP


def paid(*others):
    return forced(deck("{G}{G}{G}",land("G",1,CRADLE),land("U",2),*others))["commander"]["paid"]


class ScalingLands(TestCase):
    def test_multi_turn_bodies(self):
        def group(code):
            return [spell(str(i),code,kind="Creature") for i in range(3)]
        self.assertEqual(paid(*group("{U}")),1)
        self.assertEqual(paid(*group("{1}{U}")),0)
        self.assertEqual(paid(*group("{G}")),0)

    def test_immediate_token_spell(self):
        def resolve(text):
            return paid(spell("army","{U}",text,kind="Sorcery"))
        line = "Create three 1/1 white Soldier creature tokens."
        self.assertEqual(resolve(line),1)
        for conditional in ["Raid — "+line,"At the beginning of your next upkeep, "+line.lower(),
                            line+" Exile them at end of combat.", "Choose two —\n• "+line]:
            self.assertEqual(resolve(conditional),0)

    def test_aura_needs_own_creature(self):
        auras=[spell(str(i),"{U}","Enchant creature",kind="Enchantment — Aura") for i in range(3)]
        def run(*tokens):
            return forced(deck("{W}{W}{W}",land("W",1,SANCTUM),land("U",2),
                               *auras,*tokens))["commander"]["paid"]
        self.assertEqual(run(),0)
        self.assertEqual(run(spell("body","{0}",kind="Creature")),1)

    def test_restricted_mana_must_have_a_spender(self):
        for code,valid in [("{1}",False),("{2}",True),("{U}{U}",False),
                           ("{C}{C}",True),("{3}{U}{U}",True),("{6}",False)]:
            self.assertEqual(competitive._artifact_use(spell("cast",code)),valid)
        self.assertFalse(competitive._artifact_use(spell("cast","{3}",kind="Creature")))

    def test_artifact_spell_may_advance_a_route_but_land_must_be_present(self):
        cards=[dict(land("C",1,SHOP),oracleId="land"),spell("answer","{U}",kind="Instant"),
               spell("key","{2}"),spell("small","{1}"),spell("other","{U}",kind="Creature")]
        for n in (3,4,5):
            groups=list(combinations(cards,n))
            expected=sum({"land","answer","key"}<={c["oracleId"] for c in g} for g in groups)/len(groups)
            for order in (cards,cards[::-1]):
                self.assertAlmostEqual(competitive.opportunity(order,{"land"},{"answer"},{"key","small"},n),expected)
