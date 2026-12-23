"""Regression checks for paid library reveals and route-specific costs."""
from types import SimpleNamespace
from unittest import TestCase

from commander import finish_pace, library_entry as entry, local_scoring, mana_base as mb
from commander import stack_finish as sf
from commander.evoke_support import Source
from test_stack_finish import fixture, spell


def build():
    s=fixture()
    # Every incidental slot is a noncreature. Two targets stay in the library.
    for c in s["cards"][1:63]:
        if c["type_line"]=="Creature" and c["oracleId"]!="17":
            c["type_line"]="Sorcery"
    cards=s["cards"]
    cards[0].update(type_line="Legendary Creature",mana_cost="{1}",
        text="Whenever you discard a creature card, you may pay {2}{U}. If you do, create a tapped token that's a copy of that card, except it's blue.")
    cards[18].update(type_line="Artifact Creature",mana_cost="{5}",mana_value=5,
                     text="When this creature enters, exile all cards from your library.")
    cards[19].update(type_line="Legendary Creature",mana_cost="{3}",mana_value=3,
        text="When this creature enters, reveal cards from the top of your library until you reveal X creature cards, where X is the number of opponents you have. Put those creature cards onto the battlefield, then shuffle.")
    cards[20].update(type_line="Artifact",mana_cost="{0}",mana_value=0,
        text="Discard your hand, Sacrifice this artifact: Add three mana of any one color. Activate only as an instant.")
    s["combos"]["included"][0]["mana"]="{5}{U}{U}"
    return s


PAIR=sf.Route("17","18",mb.cost("{5}{U}{U}"),"{5}{U}{U}")


class EntryTests(TestCase):
    def test_counts_physical_copies_and_checks_actual_reveal(self):
        s=build()
        cards=s["cards"]
        self.assertEqual(entry.detect(cards,(PAIR,))[0].remaining,2)
        cards[21]["type_line"]="Creature"
        self.assertEqual(entry.detect(cards,(PAIR,))[0].remaining,3)
        cards[21]["quantity"]=2
        p=entry.detect(cards,(PAIR,))[0]
        self.assertEqual(p.remaining,4)
        pool={"17","18","21"}
        self.assertTrue(entry._found(["21","17","21","18"],pool,p))
        self.assertFalse(entry._found(["17","21","21","18"],pool,p))
        cards[21]["type_line"]="Instant"
        cards[17]["quantity"]=2
        self.assertFalse(entry.detect(cards,(PAIR,)))

    def test_excess_creatures_reduce_hits_without_a_cliff(self):
        cards=build()["cards"]
        for i in (21,22):
            cards[i]["type_line"]="Creature"
        p=entry.detect(cards,(PAIR,))[0]
        from itertools import permutations
        pool={"17","18","21","22"}
        self.assertEqual(sum(entry._found(order,pool,p) for order in permutations(pool)),12)
        cards[23]["type_line"]="Creature"
        pool.add("23")
        self.assertEqual(sum(entry._found(order,pool,p) for order in permutations(pool)),36)

    def test_requires_both_effects_and_own_entry(self):
        for i in (18,19):
            cards=build()["cards"]
            cards[i]["text"]=cards[i]["text"].replace("this creature","another Angel")
            self.assertFalse(entry.detect(cards,(PAIR,)))
        self.assertFalse(entry.detect(build()["cards"],()))

    def test_replay_and_shared_slots(self):
        s=build()
        value=local_scoring.evaluate(s)
        v=value["finishPace"]["windows"][-1]
        r=v["libraryEntry"]
        self.assertGreater(r["share"],0.)
        self.assertGreater(r["added"],0.)
        self.assertLessEqual(r["added"],r["share"])
        self.assertGreaterEqual(v["parts"],r["share"])
        self.assertEqual(r["share"],sum(r["lines"][0]["methods"].values()))
        self.assertGreater(r["lines"][0]["methods"]["hand"],0.)
        self.assertIn("19",value["competitive"]["pieces"])
        self.assertEqual(len(value["evidence"]["combo"]),0)
        s["cards"].reverse()
        self.assertEqual(local_scoring.evaluate(s)["finishPace"]["windows"][-1],v)

    def test_commander_location_does_not_enter_library(self):
        s=build()
        a,b=s["cards"][0],s["cards"][19]
        a["role"],b["role"]="main","commander"
        p=entry.detect(s["cards"],(PAIR,))[0]
        self.assertTrue(p.command)
        self.assertEqual(p.remaining,3)
        self.assertEqual(entry._support(s["cards"],p),(None,()))
        r=local_scoring.evaluate(s)["finishPace"]["windows"][-1]["libraryEntry"]
        self.assertGreater(r["share"],0)
        self.assertEqual(r["share"],r["lines"][0]["methods"]["cast"])

    def test_reveal_attempt_excludes_a_target_already_drawn(self):
        s=build()
        cards=s["cards"]
        p=entry.detect(cards,(PAIR,))[0]
        slots={c["oracleId"]:[i] for i,c in enumerate(cards[1:])}
        events=entry.study(cards,(p,),{},finish_pace._search_price,slots,0)
        hit,_,_,_=entry.window(events,7)
        hands=mb._hands(99,0)
        self.assertTrue(hit)
        self.assertFalse(hit & (hands[1][16]|hands[1][17]))
        self.assertFalse(hit & ~hands[7][18])

    def test_same_masks_as_mana_model(self):
        for size in (98,99):
            draws=entry._draws(size,30)
            hands=mb._hands(size,30)
            for d in (3,19,321,1672,3726):
                for t in (0,1,3,7):
                    self.assertEqual(set(draws[d][:7+t]),{i for i,h in enumerate(hands[t]) if h & (1<<d)})

    def test_hand_discard_requires_its_own_commander_and_colored_trigger(self):
        cards=build()["cards"]
        p=entry.detect(cards,(PAIR,))[0]
        copy,actions=entry._support(cards,p)
        def options(c):
            return list(entry._options(p,{"20","19"},c,dict(actions),False))
        self.assertEqual(len(options(None)),1)
        line=options(copy)[1]
        self.assertEqual(line[0],"hand")
        self.assertFalse(sf._fits((),line[1]))
        self.assertTrue(sf._fits((Source(mb.mask("W")),),line[1]))
        self.assertEqual(len(options((*copy[:2],spell("{1}{W}{U}","ability")))),1)
        self.assertFalse(entry._mode("artifact","discard a land card: add one mana of any color.",True))

    def test_reanimation_needs_distinct_burial_and_return(self):
        p=entry.detect(build()["cards"],(PAIR,))[0]
        roles={"x":("bury",spell("{B}")),"y":("return",spell("{B}"))}
        self.assertFalse(list(entry._options(p,{"y"},None,roles,False)))
        kinds=list(entry._options(p,{"x","y"},None,roles,False))
        self.assertEqual(kinds[0][0],"return")
        self.assertFalse(sf._fits((Source(mb.mask("B")),),kinds[0][1]))
        self.assertNotIn("return",[m for m,_,_ in entry._options(p,{"x","y","19"},None,roles,False)])
        self.assertFalse(entry._mode("instant","return target legendary creature card from your graveyard to the battlefield.",False))

    def test_loot_can_draw_a_required_target(self):
        p=entry.detect(build()["cards"],(PAIR,))[0]
        copy=("0",spell("{1}"),spell("{2}{U}"))
        actions={"x":("loot",spell("{U}"))}
        t=SimpleNamespace(pile=["17","18","y","z"])
        def choice(n,leader=True):
            return entry._loot(t,p,{"19","x"},(Source(mb.mask("U")),)*n,copy,actions,leader)
        self.assertIsNone(choice(3))
        self.assertIsNone(choice(4,False))
        self.assertTrue(choice(4))
        t.pile.pop()
        self.assertFalse(choice(4))

    def test_same_opening_cannot_use_payment_for_unrelated_path(self):
        w=[dict(payable=.95,seen=.8,progress=.4,routes=[
            dict(name="large",payable=.6,seen=.4,progress=.1),
            dict(name="small",payable=.95,seen=.5,progress=.35)])]
        c=dict(routes=["large","small"],colorCoverage=.8,fraction=.4)
        finish_pace.constrain(c,w)
        self.assertEqual(c["routePayment"],.5)
        self.assertEqual(c["fraction"],.25)
        c.update(routes=["large"],fraction=.4)
        finish_pace.constrain(c,w)
        self.assertEqual(c["routePayment"],.25)
        self.assertEqual(c["fraction"],.125)
