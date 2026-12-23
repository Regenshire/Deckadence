"""Alternate wins depend on the list. Keep independent uses of the same card."""
from copy import deepcopy
from unittest import TestCase

from commander import win_requirements as wins, local_scoring as score, draw_pressure
from test_mana_base import deck, land, spell


EMPTY = "{T}: You draw a card and lose 1 life. Then if your library has no cards in it, you win the game."
EXILE = "When this creature enters, exile all cards from your library."
PACT = ("Exile the top card of your library. You may put that card into your hand unless it has the same name "
        "as another card exiled this way. Repeat this process until you put a card into your hand or you exile "
        "two cards with the same name, whichever comes first.")
COMBAT = "At the beginning of combat on your turn, target Villain you control gains menace until end of turn. It connives."
BUFF = "Whenever a creature you control connives, put a +1/+1 counter on each Villain you control."


def engine(text=EMPTY):
    return dict(spell("draw","{2}{B}{B}",text,kind="Creature"),power=4,card_name="Draw",
                roleTags={"Card draw":["draw-engine","repeatable-pure-draw"]})


def snapshot(*more):
    cards=deck("{U}",land("UB",37),engine(),*more)
    for c in cards:
        c.setdefault("card_name",c["oracleId"])
        c.setdefault("roleTags",{})
        c.setdefault("mana_value",0)
        c["keywords"]=[]
    return dict(cards=cards,isCommander=True,tagsUpdated="yes",construction=[],patterns=[],
                guidance=dict(current=dict(over=[]),listed=[],fast=[]),combos=dict(identified=100,included=[],pairs=[],setupPairs=[]))


class TestWinRequirements(TestCase):
    def test_draw_text_earns_no_extra_points_for_unsupported_win(self):
        s=snapshot(spell("mill","{U}","You mill four cards."))
        s["winRequirements"]={"draw":dict(supported=True)}
        before=deepcopy(s)
        trial=score.evaluate(s)
        self.assertEqual(before,s)
        self.assertFalse(trial["winRequirements"]["draw"]["supported"])
        for k in ("draw","engine"):
            self.assertIn("draw",trial["evidence"][k])
        for k in ("alternate","payoff","threat"):
            self.assertNotIn("draw",trial["evidence"].get(k,()))
        self.assertNotIn("draw",trial["finishWindows"])
        s["cards"][2]["text"]=EMPTY.split(" Then")[0]
        other=score.evaluate(s)
        for k in ("power","winCondition","payoffAccess","consistency","bracket"):
            self.assertEqual(trial[k],other[k],k)

    def test_a_real_engine_changes_the_same_draw_card(self):
        s=snapshot(spell("finish","{5}",EXILE))
        trial=score.evaluate(s)
        self.assertIn("draw",trial["evidence"]["alternate"])
        self.assertEqual(trial["winRequirements"]["draw"]["sources"],["finish"])
        self.assertTrue(trial["finishWindows"]["draw"]["condition"])
        s["cards"][3]["text"]="Exile all cards from your library. Then shuffle your graveyard into your library."
        self.assertFalse(score.evaluate(s)["winRequirements"]["draw"]["supported"])

    def test_duplicate_printings_and_pact(self):
        pact=spell("pact","{1}{B}",PACT,kind="Instant")
        cards=[engine(),pact,land("U")]
        self.assertTrue(wins.assess(cards,{})["draw"]["supported"])
        self.assertFalse(wins.assess(cards+[dict(cards[-1],printing="other")],{})["draw"]["supported"])
        self.assertFalse(wins.assess([engine(),pact,land("U",4)],{})["draw"]["supported"])

    def test_catalog_requires_the_right_cards_and_result(self):
        cards=[engine(),spell("a","{1}"),spell("b","{1}")]
        line=dict(results=["Win the game"],pieces=[dict(oracleId="a"),dict(oracleId="b")])
        def check(**changes):
            return wins.assess(cards,dict(included=[dict(line,**changes)]))["draw"]
        self.assertFalse(check()["supported"])
        self.assertFalse(check(results=["Infinite card draw"])["supported"])
        self.assertTrue(check(results=["Infinite self-mill"])["supported"])
        self.assertTrue(check(pieces=[dict(oracleId="a"),dict(oracleId="draw")])["supported"])
        for key in ("wrongZone","missing","requires","setupRequirement","prerequisites"):
            self.assertFalse(check(results=["Infinite self-mill"],**{key:["Other setup"]})["supported"])
        pre="You have at least six other cards in hand and/or graveyard."
        trial=check(results=["Infinite self-mill"],prerequisites=[pre])
        self.assertFalse(trial["supported"])
        self.assertEqual(trial["conditional"][0]["setup"],pre)

    def test_distinct_gates_not_copies_and_no_impossible_size(self):
        c=engine("If you control ten or more Gates with different names, you win the game.")
        gates=[dict(land("R",1,kind="Land — Gate"),oracleId=str(n)) for n in range(10)]
        self.assertFalse(wins.assess([c,*gates[:-1],gates[0]],{})["draw"]["supported"])
        self.assertTrue(wins.assess([c,*gates],{})["draw"]["supported"])
        c=engine("At the beginning of your upkeep, if you have 200 or more cards in your library, you win the game.")
        self.assertFalse(wins.assess([c,land("U",98)],{})["draw"]["supported"])

    def test_ordinary_win_and_inaccessible_back(self):
        self.assertFalse(wins.assess([engine("If you've cast another spell named Sun, you win the game.")],{}))
        self.assertFalse(wins.assess([dict(engine(),faces_json=[{"oracle_text":"Flying"},{"oracle_text":EMPTY}])],{}))
        self.assertFalse(wins.assess([engine(),dict(spell("s","{B}",EXILE),unknown=True)],{})["draw"]["supported"])

    def test_connive_action_and_observer_are_different(self):
        lead=dict(spell("captain","{3}",COMBAT,main=False),card_name="Captain")
        for text,kind in ((BUFF,"growth"),("Whenever you draw your second card each turn, each opponent loses 1 life.","life"),
                          ("Whenever you discard a card, choose one that hasn't been chosen this turn —\n• Draw a card.\n• Each opponent loses 3 life.","life")):
            c=spell("benefit","{3}",text)
            result=draw_pressure.evidence(c,[lead])
            self.assertEqual(result["kind"],kind)
            self.assertFalse(result["independent"])
            self.assertEqual(result["sources"][0]["oracleId"],"captain")
            self.assertIsNone(draw_pressure.evidence(c,[dict(lead,text=BUFF)]))
        self.assertIsNone(draw_pressure.evidence(spell("buff","{U}",BUFF.replace("Villain","Zombie")),[lead]))
