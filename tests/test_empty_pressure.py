"""One physical payoff per attempt. A source still needs access and mana."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from commander import empty_pressure as ep, local_scoring, win_requirements
from commander.stack_finish import Search
from commander.trigger_clock import Table
from commander.evoke_support import Source
from commander.mana_base import mask
from test_stack_finish import fixture,spell
from test_win_requirements import EMPTY, PACT


CONSULT=("Choose a card name. Exile the top six cards of your library, then reveal cards "
         "from the top of your library until you reveal a card with the chosen name. "
         "Put that card into your hand and exile all other cards revealed this way.")
DRAW="If you would draw a card while your library has no cards in it, you win the game instead."


def setup():
    s=fixture()
    s["cards"][18]["text"]=CONSULT
    return s


def only(s,seed=551):
    r=win_requirements.assess(s["cards"],s["combos"])
    return ep.measure(s["cards"],r,seed=seed,trials=512)["17"]


class EmptyPressureTests(TestCase):
    def test_one_held_slot_and_mulligan_uses_real_library(self):
        for size in (98,99):
            slots=tuple(range(size))
            for seed in range(25):
                t=Table(slots,dict.fromkeys(range(25)),{},{},seed,held=size-1)
                self.assertEqual(len(t.hand),7)
                self.assertEqual(len(t.pile),size-7)
                self.assertIn(size-1,t.hand)
                self.assertEqual(Counter(t.hand+t.pile),Counter(slots))

    def test_real_payment_and_no_independent_standalone_access(self):
        s=setup()
        orig=deepcopy(s)
        v=local_scoring.evaluate(s)
        self.assertEqual(s,orig)
        q=v["emptyPressure"]["17"]
        self.assertGreater(q["coverage"],0)
        self.assertLess(q["coverage"],1)
        self.assertEqual(q["coverage"],sum(r["share"] for r in q["windows"][1:])/4)
        self.assertIn("17",v["evidence"]["alternate"])
        self.assertNotIn("17",v["evidence"].get("payoff",()))
        self.assertTrue(v["finishWindows"]["17"]["condition"])
        parts=dict(v["components"]["winCondition"])
        self.assertAlmostEqual(parts["Alternate wins"],q["coverage"]*.835061,places=5)
        self.assertTrue(v["competitive"])
        self.assertIn("17",v["competitive"]["pieces"])
        self.assertIn("18",v["competitive"]["pieces"])
        self.assertIn("alternate-win slot",v["details"]["winCondition"])

    def test_payment_accounts_for_color_and_total(self):
        s=setup()
        paid=only(s)
        for c in s["cards"][63:]:
            c.update(produces=["U"],text="{T}: Add {U}.")
        self.assertEqual(only(s)["coverage"],0)
        self.assertGreater(paid["coverage"],0)
        for c in s["cards"][63:]:
            c.update(produces=["U","B"],text="{T}: Add {U} or {B}.")
        s["cards"][18].update(mana_cost="{8}{B}",mana_value=9)
        self.assertEqual(only(s)["coverage"],0)

    def test_tutor_and_library_order(self):
        s=setup()
        base=only(s)
        s["cards"][20].update(type_line="Sorcery",mana_cost="{B}",mana_value=1,
            roleTags={"Tutors":["unrestricted"]},text="Search your library for a card, then shuffle and put that card on top.")
        v=only(s)
        self.assertGreater(v["top"],0)
        self.assertGreater(v["coverage"],base["coverage"])
        self.assertEqual(v["same"],0)
        s["cards"].reverse()
        self.assertEqual(only(s),v)
        self.assertEqual(v["top"]+v["natural"],v["windows"][-1]["share"])

    def test_missing_tutor_target_and_top_delay(self):
        t=SimpleNamespace(pile=["B"])
        spells={"A":spell("{U}{U}"),"B":spell("{B}")}
        pool=(Source(mask("U")),)*2+(Source(mask("B")),)*2
        def attempt(delay):
            searches={"T":(Search("B",spell("{B}"),delay),)}
            return ep._attempt(t,{"T","A"},pool,"A",0,("B",),spells,searches,{})
        self.assertIsNone(attempt(1))
        self.assertEqual(attempt(0),("B","T"))
        t.pile.clear()
        self.assertIsNone(attempt(0))

    def test_pact_does_not_exile_through_duplicate_names(self):
        s=fixture(True)
        s["cards"][18].update(text=PACT)
        self.assertGreater(only(s)["coverage"],0)
        s["cards"][64]["card_name"]=s["cards"][63]["card_name"]
        rules=win_requirements.assess(s["cards"],s["combos"])
        self.assertFalse(ep.measure(s["cards"],rules))

    def test_additional_costs_and_unverified_self_mill_are_not_free(self):
        s=setup()
        rules=win_requirements.assess(s["cards"],s["combos"])
        for text in ("Mill three cards.","As an additional cost, discard your hand. "+CONSULT,
                     "Exile your library. Then shuffle your graveyard into your library."):
            s["cards"][18]["text"]=text
            self.assertFalse(ep.measure(s["cards"],rules))

    def test_waits_for_a_real_draw_and_a_tap(self):
        self.assertEqual(ep._outcome("nextDraw",6,4),7)
        self.assertEqual(ep._outcome("loyalty",6,6),6)
        self.assertIsNone(ep._outcome("tap",6,6))
        self.assertIsNone(ep._outcome("tap",6,0))
        self.assertEqual(ep._outcome("tap",6,5),6)
        s=setup()
        c=s["cards"][17]
        c.update(text=DRAW)
        self.assertEqual(only(s)["trigger"],"nextDraw")
        c.update(type_line="Planeswalker",text=DRAW+"\n+1: Target player mills two cards. Draw a card.")
        self.assertEqual(only(s)["trigger"],"loyalty")
        c.update(type_line="Creature",text=EMPTY,roleTags={"Card draw":["draw-engine"]})
        self.assertEqual(only(s)["trigger"],"tap")
        v=local_scoring.evaluate(s)
        self.assertIn("17",v["evidence"]["draw"])
        self.assertIn("17",v["evidence"]["engine"])

    def test_exiled_permanent_and_land_require_actual_permission(self):
        t=SimpleNamespace(pile=["tail","spell-back","B","other"],lands={"spell-back":object()},drops=0)
        exile=set()
        lands=[]
        ep._attack(t,{"B"},{"B","other"},exile,lands,(1,()))
        self.assertEqual(exile,{"B"})
        self.assertEqual(t.pile,["tail"])
        self.assertFalse(lands)
        s=setup()
        s["cards"][0].update(type_line="Creature — Frog",text=(
            "Whenever a Frog you control attacks, mill three cards.\n"
            "Whenever a permanent card is put into your graveyard from your library, exile it with a croak counter on it.\n"
            "You may play lands and cast spells from among cards you own in exile with croak counters on them."))
        self.assertIsNone(ep._permission(s["cards"],{"18"}))
        s["cards"][18].update(type_line="Creature",text="When this creature enters, exile all cards from your library.")
        self.assertTrue(ep._permission(s["cards"],{"18"}))
        self.assertGreater(only(s)["fromExile"],0)

    def test_unsupported_draw_engine_and_optional_failure(self):
        s=setup()
        s["cards"][17].update(text=EMPTY,roleTags={"Card draw":["draw-engine"]})
        s["cards"][18].update(text="Mill six cards.")
        s["combos"]["included"]=[]
        v=local_scoring.evaluate(s)
        self.assertFalse(v["emptyPressure"])
        self.assertNotIn("17",v["evidence"].get("alternate",()))
        self.assertIn("17",v["evidence"]["draw"])
        with patch.object(ep,"measure",side_effect=ValueError):
            v=local_scoring.evaluate(setup())
            self.assertTrue(v["power"])
            self.assertFalse(v["emptyPressure"])
