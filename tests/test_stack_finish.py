"""Card-independent checks for same-phase spells, searches and responses."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from commander import local_scoring, stack_finish as sf
from commander.evoke_support import Source
from commander.mana_base import mask, cost
from test_competitive import sample


def fixture(pact=False):
    data=sample()
    for c in data["cards"]:
        if "Land" in c["type_line"]:
            c.update(type_line="Land",produces=["U","B"],text="{T}: Add {U} or {B}.")
    a,b=data["cards"][17:19]
    a.update(type_line="Creature",mana_cost="{U}{U}",mana_value=2,colors=["U"],
             text="When this creature enters, if X is greater than or equal to the number of cards in your library, you win the game.")
    b.update(type_line="Instant",mana_cost="{B}",mana_value=1,text="Exile your library.")
    line=data["combos"]["included"][0]
    for p in line["pieces"]:
        p.update(zones=["H"],states=[])
    line.update(mana="{U}{U}{B}",results=["Win the game","Exile your library"])
    if pact:
        b.update(mana_cost="{1}{B}",mana_value=2,
                 text="Exile the top card of your library. Repeat this process until you exile two cards with the same name.")
        line.update(mana="{1}{U}{U}{B}",results=["Win the game"],prerequisites=["No two cards in library share a name."])
    return data


def spell(code,line="instant"):
    return sf.Spell(cost(code),line)


U=Source(mask("U"))
B=Source(mask("B"))
PAIR=sf.Route("A","B",cost("{U}{U}{B}"),"{U}{U}{B}")
BILLS={"A":spell("{U}{U}","creature"),"B":spell("{B}")}
FEES=tuple(BILLS.values())


class RouteTests(TestCase):
    def test_combined_mana_changes_score_for_same_cards(self):
        s=fixture()
        for c in s["cards"][65:]:
            c.update(produces=[],text="")
        with patch.object(sf,"routes",return_value=()):
            separate=local_scoring.evaluate(s)
        x=local_scoring.evaluate(s)
        last=x["finishPace"]["windows"][-1]
        self.assertTrue(last["combined"])
        self.assertEqual(last["payable"],0)
        self.assertGreater(separate["finishPace"]["windows"][-1]["payable"],0)
        self.assertLess(x["competitive"]["fraction"],separate["competitive"]["fraction"])
        self.assertEqual(last["sameTurn"]["windows"][-1]["cast"],0)

    def test_duplicate_name_invalidates_singleton_line(self):
        s=fixture(True)
        self.assertTrue(local_scoring.evaluate(s)["finishPace"]["windows"][-1]["combined"])
        s["cards"][63]["card_name"]=s["cards"][64]["card_name"]
        self.assertFalse(local_scoring.evaluate(s)["finishPace"]["windows"])

    def test_excludes_missing_requirements_unrelated_or_differently_priced_line(self):
        for flag in ("mana","prerequisites","zones","extraSpell","result"):
            s=fixture()
            row=s["combos"]["included"][0]
            if flag=="mana": row["mana"]="{U}{B}"
            if flag=="zones": row["pieces"][0]["zones"]=["B"]
            if flag=="prerequisites": row["prerequisites"]=["You have cast two spells."]
            if flag=="extraSpell": row["extraSpell"]=True
            if flag=="result": row["results"]=["Win the game"]
            main={c["oracleId"]:c for c in s["cards"]}
            lines=[dict(kind="Direct finish",parts=frozenset(("17","18")))]
            self.assertFalse(sf.routes(s,dict(lines=lines),main),flag)

    def test_cumulative_distinct_attempts_and_deterministic_reordering(self):
        s=fixture()
        end=local_scoring.evaluate(s)["finishPace"]["windows"][-1]
        s["cards"].reverse()
        self.assertEqual(end,local_scoring.evaluate(s)["finishPace"]["windows"][-1])
        cast=0
        for w in end["sameTurn"]["windows"]:
            self.assertLessEqual(cast,w["cast"])
            self.assertEqual(w["cast"],sum(w[k] for k in ("natural","prior","top","same")))
            self.assertEqual(w["guard"],w["mana"]+w["pitch"]+w["commander"])
            self.assertLessEqual(w["guard"],w["cast"])
            cast=w["cast"]
        self.assertGreater(cast,0)
        self.assertGreater(w["mana"],0)

    def test_optional_replay_failure_keeps_combined_price(self):
        with patch.object(sf,"replay",side_effect=ValueError):
            last=local_scoring.evaluate(fixture())["finishPace"]["windows"][-1]
            self.assertTrue(last["combined"])
            self.assertNotIn("sameTurn",last)

    def test_restricted_source_and_color_collision(self):
        creature=Source(0,mask("U"),"creature")
        self.assertTrue(sf._fits((U,creature,B),FEES))
        self.assertFalse(sf._fits((U,Source(0,mask("U"),"artifact"),B),FEES))
        self.assertFalse(sf._fits((U,Source(mask("UB"))),FEES))
        self.assertTrue(sf._fits((U,U,Source(mask("UB"))),FEES))
        self.assertFalse(sf._fits((U,U,B),FEES+(spell("{1}"),)))

    def test_answer_must_be_paid_or_independently_enabled(self):
        def ready(mode,pool=(U,U,B),leader=False,blue=("A","T")):
            return sf._guard({"A","B","T","G","X"},{"A","B","T"},
                             {"G":(mode,spell("{U}"))},set(blue),FEES,pool,leader)
        self.assertFalse(ready("pitch"))
        self.assertEqual(ready("pitch",blue=("X",)),"pitch")
        self.assertFalse(ready("leader"))
        self.assertEqual(ready("leader",leader=True),"commander")
        self.assertFalse(ready("paid"))
        self.assertEqual(ready("paid",(U,U,B,U)),"mana")
        self.assertEqual(sf._counter("if it's not your turn, you may exile a blue card.\ncounter target noncreature spell."),"paid")
        self.assertFalse(sf._counter("counter target spell unless its controller pays {2}."))
        self.assertFalse(sf._counter("counter target spell with mana value 1."))

    def test_only_one_purchase_from_one_tutor_and_no_future_draw(self):
        def bought(pool,wait=0,hand=("A","T"),pile=("B",)):
            searches={"T":tuple(sf.Search(k,spell("{B}"),wait) for k in ("A","B"))}
            return list(sf._ready(set(hand),pool,False,(PAIR,),BILLS,{},set(),searches,{},pile))
        self.assertFalse(bought((U,U,B)))
        self.assertTrue(bought((U,U,B,B)))
        self.assertFalse(bought((U,U,B,B),1))
        self.assertFalse(bought((U,U,B,B),pile=()))
        self.assertFalse(bought((U,U,B,B,B),hand=("T",),pile=("A","B")))

    def test_prior_search_prefers_affordable_line_to_seven_mana_alternative(self):
        from random import Random
        t=SimpleNamespace(pile=["B","Z"],hand=["A","T"],rng=Random(31))
        searches={"T":tuple(sf.Search(k,spell("{B}"),0) for k in ("B","Z"))}
        expensive=sf.Route("A","Z",cost("{5}{U}{U}"),"{5}{U}{U}")
        sf._prepare(t,set(t.hand),(B,),(expensive,PAIR),False,(),{},searches,{})
        self.assertEqual(t.hand,["A","B"])

    def test_two_searches_cannot_both_only_target_one_role(self):
        t=SimpleNamespace(pile=["A","B"],hand=["S","T"],prepare_one=lambda:False)
        searches={k:(sf.Search("A",spell("{B}"),0),) for k in t.hand}
        sf._prepare(t,set(t.hand),(B,),(PAIR,),False,(),{},searches,{})
        self.assertEqual(t.hand,["S","T"])

    def test_top_search_spends_card_and_next_draw(self):
        from random import Random
        t=SimpleNamespace(pile=["X","B","Z"],hand=["A","T"],rng=Random(9))
        searches={"T":(sf.Search("B",spell("{B}"),1),)}
        fetched={}
        sf._prepare(t,set(t.hand),(B,),(PAIR,),False,(),{},searches,fetched)
        self.assertEqual(t.hand,["A"])
        self.assertEqual(t.pile.pop(),"B")
        self.assertEqual(len(t.pile),2)
        self.assertEqual(fetched,{"B":"top"})

    def test_ritual_cannot_pay_own_price_or_pay_twice(self):
        fast={"R":sf._burst("instant","add {b}{b}{b}.",cost("{B}"))}
        self.assertEqual(list(sf._pools((U,U),{"R"},fast)),[((U,U),())])
        self.assertEqual(list(sf._pools((U,U,B),{"R"},fast))[-1],((U,U,B,B,B),("R",)))
        self.assertEqual(sf._burst("creature","exile this card from your hand: add {r}.",cost("{2}{R}")),(None,(mask("R"),)))
        self.assertFalse(sf._burst("instant","as an additional cost, discard a card. add {b}{b}{b}.",cost("{B}")))
