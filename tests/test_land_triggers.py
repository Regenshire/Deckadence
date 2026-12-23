"""Check the same rule under different land mixes. No deck-name inputs."""
from unittest import TestCase
from unittest.mock import patch
from copy import deepcopy

from commander import land_triggers as lt, local_scoring, mana_base, resource_roles
from test_mana_base import deck, land, spell

TOKEN = ("This land enters tapped.\n{T}: Add {C}.\nWhenever this land or another land you control enters, "
         "if you control seven or more lands with different names, create a 2/2 black Zombie creature token.")
FETCH = "{T}, Pay 1 life, Sacrifice this land: Search your library for a Forest or Island card, put it onto the battlefield, then shuffle."
EXTRA = "You may play an additional land on each of your turns."
PLAY = "You may play lands from your graveyard."


def field(text=TOKEN):
    return dict(land("C",1,text),oracleId="source")


def bases(size=36):
    return [dict(land("G",1,kind="Land — Forest"),oracleId="wood"+str(i)) for i in range(size)]


def sample(cards):
    return mana_base.evaluate(cards)["landTriggers"]["source"]


def score(cards):
    for c in cards:
        c.update(card_name=c["oracleId"],roleTags={},keywords=[])
        c.setdefault("mana_value",0)
    return local_scoring.evaluate(dict(cards=cards,isCommander=True,tagsUpdated="yes",construction=[],patterns=[],
        guidance=dict(current=dict(over=[]),listed=[],fast=[]),combos=dict(identified=100,included=[],pairs=[],setupPairs=[])))


class TestLandTriggers(TestCase):
    def test_same_name_printings_and_all_different(self):
        locked=deck("{2}",field(),*[dict(land("G"),printing=str(i)) for i in range(36)])
        v=sample(locked)
        self.assertEqual(v["names"],2)
        self.assertEqual(v["byNine"],0)
        self.assertEqual(v["entries"],0)
        many=deck("{2}",field(),*bases())
        t=sample(many)
        self.assertEqual(t,sample(many[::-1]))
        self.assertGreater(t["bySeven"],0)
        self.assertLess(t["bySeven"],t["byEight"])
        self.assertLess(t["byEight"],t["byNine"])
        self.assertEqual(t["fromSearch"],0)

    def test_no_threat_or_diversity_from_unattainable_gate(self):
        cards=deck("{3}",field(),land("G",36))
        a=score(cards)
        plain=deepcopy(cards)
        plain[1]["text"]=TOKEN.split("Whenever")[0]
        b=score(plain)
        self.assertFalse(b["manaBase"]["landTriggers"])
        self.assertEqual(a["winCondition"],0)
        self.assertEqual(a["components"]["winCondition"],b["components"]["winCondition"])
        self.assertEqual(a["power"],b["power"])
        self.assertEqual(a["manaBase"]["paid"],b["manaBase"]["paid"])

    def test_coverage_caps_first_producer_and_no_double_count(self):
        cards=deck("{G}",field(),*bases())
        v=score(cards)
        p=v["manaBase"]["landTriggers"]["source"]["coverage"]
        terms=dict(v["components"]["winCondition"])
        self.assertAlmostEqual(terms["Token production"],p*.106885,places=5)
        self.assertAlmostEqual(terms["Diversity"],p*.116761,places=5)
        self.assertAlmostEqual(terms["Threats"],p*.203212,places=5)
        self.assertLessEqual(v["winCondition"],round(10*(.14**.5)*p,2))

    def test_physical_target_cannot_be_spent_twice(self):
        many=[dict(land("",1,FETCH),oracleId="fetch"+str(i)) for i in range(30)]
        low=field(TOKEN.replace("seven","two"))
        one=sample(deck("{2}",low,*many,*bases(1)))
        self.assertGreater(one["fromSearch"],0)
        self.assertLessEqual(one["fromSearch"],1)
        self.assertEqual(sample(deck("{2}",low,*many))["fromSearch"],0)
        self.assertGreater(sample(deck("{2}",low,*many,*bases(10)))["fromSearch"],one["fromSearch"])
        auto="When this land enters, sacrifice it. When you do, search your library for a basic Island card, put it onto the battlefield tapped, then shuffle."
        # Failed automatic searches leave no previous name behind.
        forced=[dict(land("",1,auto),oracleId=str(i)) for i in range(30)]
        self.assertEqual(sample(deck("{2}",field(),*forced))["byNine"],0)

    def test_helpers_are_actually_paid_and_replays_consume_drops(self):
        search=[dict(land("",1,FETCH),oracleId="fetch"+str(i)) for i in range(10)]
        def measure(cost,rule):
            cs=deck(cost,field(),*search,*bases(25))
            cs[0]["text"]=rule
            return sample(cs)
        ordinary=measure("{G}","")
        self.assertEqual(ordinary,measure("{B}",PLAY))
        self.assertEqual(ordinary,measure("{B}",EXTRA))
        self.assertEqual(ordinary,measure("{G}","Station 3\n"+EXTRA))
        self.assertEqual(ordinary,measure("{G}","At the beginning of your upkeep, sacrifice a land.\n"+EXTRA))
        bonus=measure("{G}",EXTRA)
        self.assertGreater(bonus["extraDrops"],0)
        # With no extra card draws, the same number of physical lands
        # can be available on turn seven. An earlier drop matters on six.
        self.assertEqual(ordinary["bySix"],0)
        self.assertGreater(bonus["bySix"],0)
        self.assertGreater(bonus["coverage"],ordinary["coverage"])
        recovery=measure("{G}",PLAY)
        self.assertGreater(recovery["replayed"],0)
        self.assertEqual(recovery["extraDrops"],0)
        self.assertGreater(recovery["entries"],ordinary["entries"])

    def test_bounce_returns_a_land(self):
        many=[dict(land("G",1,"This land enters tapped.\nWhen this land enters, return a land you control to its owner's hand."),oracleId=str(i)) for i in range(35)]
        self.assertEqual(sample(deck("{2}",field(),*many))["byNine"],0)

    def test_different_qualifications_and_reminder_text(self):
        self.assertEqual(lt.threshold(TOKEN.replace("seven","8")),8)
        self.assertFalse(lt.threshold("("+TOKEN+")"))
        self.assertFalse(lt.threshold(TOKEN.replace("creature token","Treasure token")))
        self.assertFalse(lt.threshold(TOKEN.replace("different names","different types")))
        for rule in (PLAY,"You may play land cards from your graveyard.",
                     "Return up to three target land cards from your graveyard to your hand.",
                     "Return a creature or land card from your graveyard to your hand.",
                     "You may put a land card from a graveyard onto the battlefield tapped under your control."):
            self.assertTrue(resource_roles.fetch_reuse(rule),rule)
        for rule in ("Return target basic land card from your graveyard to your hand.",
                     "Return target nonland card from your graveyard to your hand.",
                     "Return all land cards from an opponent's graveyard to the battlefield.",
                     "You can't play lands from your graveyard.","("+PLAY+")"):
            self.assertFalse(resource_roles.fetch_reuse(rule),rule)

    def test_no_optional_evidence_cannot_break_payments(self):
        cards=deck("{G}",field(),*bases())
        with patch.object(lt,"measure",side_effect=ValueError("unknown restriction")):
            result=mana_base.evaluate(cards)
        self.assertFalse(result["landTriggers"])
        self.assertGreater(result["paid"],0)
