"""Price only the interaction a slot can actually supply."""
from itertools import permutations
from math import sqrt
from unittest import TestCase

from commander import local_scoring, removal, scoring_profile, score_timing
from test_local_scoring import fixture


def card(text,code="{2}",line="Artifact",**kw):
    return dict(text=text,mana_cost=code,type_line=line,roleTags={"Interaction":["spot"]},**kw)


def evaluate(slot,idx=1):
    data = fixture()
    data["cards"][idx].update(slot)
    score = local_scoring.evaluate(data)
    _,g = scoring_profile.collect(data["cards"],data["cards"][:1],set(),set(),[],0)
    return score,g,score_timing.timeline(data,score)


class RemovalTests(TestCase):
    def test_stack_answer_keeps_priority(self):
        both = card("Choose one —\n• Counter target spell.\n• Destroy target creature.","{U}{B}","Instant")
        score,g,_ = evaluate(both)
        self.assertIn(1,g["counter"])
        self.assertNotIn(1,g["spot"])
        self.assertNotIn("1",score["removalActions"])
        self.assertEqual(g["answer"],[1])

    def test_activate_after_deployment(self):
        slot = card("{T}: Add {C}.\n{7}, {T}, Sacrifice this artifact: Destroy target permanent.","{3}",mana_value=3)
        s,g,t = evaluate(slot)
        r = s["removalActions"]["1"]
        self.assertEqual((r["price"],r["fee"],r["total"],r["first"]),(3,7,10,7))
        self.assertAlmostEqual(r["weight"],sqrt(3/11),places=5)
        self.assertAlmostEqual(s["roleWeights"]["1"],sqrt(3/4),places=5)
        self.assertEqual(g["answer"],[1])
        self.assertFalse(g["quick"] or g["cheapAnswer"] or g["reactive"])
        row = t["removalActions"][0]
        self.assertFalse(any(row["chances"][:5]))
        self.assertGreater(row["chances"][5],0)

    def test_cheap_deployment_is_not_a_cheap_response(self):
        for text in ("{T}: Destroy target artifact.","{3}: Destroy target permanent.",
                     "When this creature dies, destroy target creature.",
                     "Whenever another creature enters, it deals 1 damage to any target."):
            s,g,_ = evaluate(card(text,"{R}","Creature"))
            self.assertFalse(g["cheapAnswer"] or g["quick"] or g["reactive"],text)
        _,g,_ = evaluate(card("When this creature enters, destroy target artifact.","{G}","Creature"))
        self.assertEqual(g["cheapAnswer"],[1])
        self.assertFalse(g["reactive"])

    def test_split_prices_the_effect_and_a_single_x(self):
        slot = card("","{U}{R} // {X}{U}{U}{R}{R}","Instant // Instant",
                    layout="split",faces_json=[
                        card("Copy target instant or sorcery spell.","{U}{R}","Instant",mana_value=2),
                        card("This spell deals X damage to any target.","{X}{U}{U}{R}{R}","Instant",mana_value=4)])
        s,g,t = evaluate(slot)
        r = s["removalActions"]["1"]
        self.assertEqual((r["face"],r["total"],r["first"]),(1,5,5))
        self.assertAlmostEqual(r["weight"],sqrt(3/6),places=5)
        self.assertEqual(g["reactive"],[1])
        self.assertFalse(g["cheapAnswer"])
        self.assertEqual(t["removalActions"][0]["chances"][:3],[0,0,0])
        slot["layout"] = "transform"
        self.assertIsNone(removal.removal(slot))

    def test_graveyard_and_buff_are_not_removal_modes(self):
        slot = card("{1}{W}, {T}, Exile this artifact: Choose one —\n"
                    "• Return target creature card from your graveyard to the battlefield.\n"
                    "• Exile target creature.","{1}")
        r = removal.removal(slot)
        self.assertEqual((r.fee,r.total,r.first),(2,3,2))
        self.assertNotIn("graveyard",r.rule)
        for text in ("Put a +1/+1 counter on target creature.","Exile target creature you control.",
                     "Return target creature card from your graveyard to the battlefield."):
            self.assertIsNone(removal.removal(card(text)))

    def test_optional_sacrifice_is_not_forced(self):
        s,g,_ = evaluate(card("At the beginning of your end step, each opponent may sacrifice a creature."))
        self.assertIn(1,g["optional"])
        self.assertFalse(g["answer"] or g["spot"])
        self.assertEqual(s["removalActions"]["1"]["weight"],0)
        self.assertFalse(s["interaction"])
        _,g,_ = evaluate(card("Target opponent sacrifices a creature.","{B}","Instant"))
        self.assertEqual(g["cheapAnswer"],[1])

    def test_land_denial_and_planeswalker_damage_are_limited(self):
        s,g,_ = evaluate(card("{T}, Sacrifice this land: Destroy target nonbasic land.","","Land"),63)
        self.assertTrue(s["removalActions"]["63"]["land_only"])
        self.assertFalse(g["hard"] or g["quick"] or g["reactive"])
        s,g,_ = evaluate(card("This spell deals 4 damage to target player or planeswalker.","{R}{W}","Instant"))
        self.assertTrue(s["removalActions"]["1"]["limited"])
        self.assertFalse(g["cheapAnswer"] or g["reactive"] or g["removalDamage"])

    def test_land_ability_includes_source(self):
        slot = card("{5}, {T}, Exile this land: Target creature's owner shuffles it into their library.","","Land")
        s,g,t = evaluate(slot,63)
        r = s["removalActions"]["63"]
        self.assertEqual((r["price"],r["fee"],r["first"]),(0,6,6))
        values = t["removalActions"][0]["chances"]
        self.assertFalse(any(values[:4]))
        self.assertGreater(values[4],0)
        self.assertEqual(g["spot"],[63])

    def test_land_draw_matches_ordered_enumeration(self):
        for copies in (1,2):
            for wait in (True,False):
                hands = list(permutations(range(7),4))
                good = sum(sum(c<4 for c in h)>=2 and min(h[:-1] if wait else h)<copies for h in hands)
                self.assertAlmostEqual(removal.land_available(7,4,copies,2,wait,2,opening=2),good/len(hands))
                self.assertEqual(removal.land_available(7,4,copies,2,wait,1,opening=2),0)

    def test_tap_and_counter_delays(self):
        for prefix,first in (("",4),("Haste\n",3)):
            r = removal.removal(card(prefix+"{T}: Destroy target creature.","{3}","Creature"))
            self.assertEqual(r.first,first)
        r = removal.removal(card("{T}: Put a charge counter on this artifact.\n"
                            "{T}, Remove three charge counters from this artifact: Destroy target permanent.","{4}"))
        self.assertEqual((r.delay,r.first),(3,7))
        r = removal.removal(card("This creature enters with X +1/+1 counters on it.\n"
                            "Remove a +1/+1 counter from this creature: It deals 1 damage to any target.","{X}{X}","Creature"))
        self.assertEqual((r.total,r.first),(2,2))

    def test_nonmana_conditions_have_no_predicted_turn(self):
        for text in ("Pay 50 life: This artifact deals 50 damage to any target.",
                     "−3: Exile target permanent.",
                     "Boast — Sacrifice a creature: This creature deals 3 damage to any target.",
                     "Whenever this creature attacks, destroy target artifact.",
                     "Aftermath\nDestroy target permanent."):
            r = removal.removal(card(text,"{3}","Sorcery"))
            self.assertIsNone(r.first,text)
            self.assertFalse(r.immediate,text)

    def test_alternate_payments(self):
        tests = [("Evoke {1}{B}\nWhen this creature enters, destroy target creature.","evoke",2,2),
                 ("When this creature leaves the battlefield, it deals 6 damage to target creature.\nEvoke {1}{R}{R}","evoke",3,3),
                 ("Megamorph {1}{G}\nWhen this creature is turned face up, destroy target artifact.","morph",5,4),
                 ("Cycling {X}{2}{R}\nWhen you cycle this card, destroy up to X target artifacts.","cycling",4,4),
                 ("Channel — {1}{G}, Discard this card: Destroy target artifact.","discard",2,2)]
        for text,kind,total,first in tests:
            r = removal.removal(card(text,"{5}","Creature"))
            self.assertEqual((r.kind,r.total,r.first),(kind,total,first),text)

    def test_later_chapter_ignores_buffs(self):
        _,g,t = evaluate(card("I — Put a +1/+1 counter on target creature.\n"
                         "III — Exile target nonland permanent.","{1}{W}","Enchantment — Saga"))
        self.assertFalse(g["cheapAnswer"])
        r = t["removalActions"][0]
        self.assertEqual((r["delay"],r["first"]),(2,4))

    def test_untagged_chapter_matches_saga_timing(self):
        saga = card("I — Exile up to one target creature.\nII — Target creature gets +2/+2.\n"
                    "III — Return the exiled card to the battlefield.","{2}{W}","Enchantment — Saga")
        saga["roleTags"] = {}
        s,g,t = evaluate(saga)
        self.assertIn(1,g["exile"])
        self.assertEqual(s["removalActions"]["1"]["label"],"Chapter I")
        self.assertEqual(t["removalActions"][0]["first"],3)

    def test_infer_only_lasting_theft(self):
        for text,expected in (("Gain control of target creature.",True),
                              ("Gain control of target creature until end of turn.",False),
                              ("Gain control of target spell.",False),
                              ("Target opponent gains control of target permanent you control.",False),
                              ("Whenever an opponent sacrifices a creature, draw a card.",False)):
            slot = card(text,"{4}","Sorcery")
            slot["roleTags"] = {}
            self.assertEqual(removal.missing_tag(slot),expected)

    def test_uncertain_tags_stay_visible(self):
        s,g,_ = evaluate(card("This text has no known route.","{B}","Instant"))
        self.assertEqual(g["spot"],[1])
        self.assertNotIn("1",s["removalActions"])
        self.assertFalse(g["reactive"] or g["quick"])
