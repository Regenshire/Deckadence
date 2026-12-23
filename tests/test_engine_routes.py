"""Engine setup and public score contract, using synthetic cards only."""
from itertools import combinations, permutations
from unittest import TestCase

from commander import competitive, engine_routes, local_scoring
from test_competitive import sample
from test_local_scoring import fixture


def spell_engine():
    s=sample()
    s["combos"]["included"]=[]
    cards=s["cards"]
    cards[0].update(type_line="Legendary Creature", text=(
        "Whenever you cast a noncreature spell, it deals 1 damage to each opponent."))
    cards[17].update(type_line="Enchantment — Aura",mana_cost="{U}",mana_value=1,
                     text="Enchant creature\nWhenever enchanted creature deals damage to an opponent, you may draw a card.")
    cards[18].update(type_line="Artifact",mana_value=0,mana_cost="{0}",colors=[])
    return s


class EngineTests(TestCase):
    def test_overlap_matches_exhaustive_four_slot_deals(self):
        # A single shared tutor or accelerator cannot also fill another slot.
        roles=({0,1,4},{1,2,6},{3,4,6},{0,3,5,6})
        cards=[dict(oracleId=i,quantity=1) for i in range(8)]
        for draws in range(3,8):
            hands=list(combinations(range(8),draws))
            count=sum(any(all(i in group for i,group in zip(order,roles))
                          for order in permutations(hand,4)) for hand in hands)
            self.assertAlmostEqual(competitive.opportunity(cards,*roles[:3],draws,setup=roles[3]),
                                   count/len(hands))
        self.assertEqual(competitive.opportunity(cards,{1},{2},{3},8,setup={3}),0)
        cards[3]["quantity"]=2
        self.assertEqual(competitive.opportunity(cards,{1},{2},{3},9,setup={3}),1)

    def test_followup_must_be_distinct_and_castable(self):
        s=spell_engine()
        v=local_scoring.evaluate(s)
        self.assertEqual(v['competitive']['setup'],['18'])
        self.assertEqual(v['competitive']['access'],['17'])
        self.assertEqual(v['competitive']['routes'],[engine_routes.DAMAGE])
        for text in ("Counter target spell.","As an additional cost to cast this spell, sacrifice a creature."):
            s["cards"][18].update(type_line="Instant",text=text)
            self.assertIsNone(local_scoring.evaluate(s)["competitive"])

    def test_color_identity_and_color_are_different(self):
        s=spell_engine()
        s["cards"][0]["text"]=("Whenever you cast a noncreature spell, it deals X damage to each opponent, "
                               "where X is the number of colors that spell is.")
        s["cards"][18].update(color_identity_json=["U"])
        v=local_scoring.evaluate(s)
        self.assertIsNone(v['competitive'])
        self.assertNotIn('18',v['commanderSupport'])
        s["cards"][18].update(colors=["U"],mana_cost="{U}",mana_value=1)
        self.assertTrue(local_scoring.evaluate(s)['competitive'])

    def test_combat_only_and_once_each_turn(self):
        s=spell_engine()
        c=s["cards"][17]
        t=c["text"]
        for changed in (t.replace("deals damage","deals combat damage"),t+" This ability triggers only once each turn."):
            c["text"]=changed
            self.assertIsNone(local_scoring.evaluate(s)["competitive"])

    def test_access_enters_two_axes_once_before_bracket(self):
        s=sample()
        v=local_scoring.evaluate(s)
        # Keep the independent combo in the baseline. Isolate early access.
        s['guidance']['fast']=[]
        other=local_scoring.evaluate(s)
        self.assertEqual(v["basePower"],other["power"])
        self.assertGreater(v["winCondition"],other["winCondition"])
        self.assertGreater(v["consistency"],other["consistency"])
        for axis in ("speed","interaction","resilience"):
            self.assertEqual(v[axis],other[axis])
        for axis in local_scoring.WEIGHTS:
            self.assertAlmostEqual(v[axis],sum(n for _,n in v['components'][axis]),delta=.0051)
        weighted=sum(v[k]*w for k,w in local_scoring.WEIGHTS.items())/100
        self.assertAlmostEqual(v['weightedScore'],weighted)
        self.assertEqual(v['power'],local_scoring._power(weighted))
        self.assertEqual(v['bracket'],local_scoring._bracket(s,v['power'],[],v["bracketPace"])[0])

    def test_ceiling_is_monotone_with_room_after_nine(self):
        scores=[local_scoring._power(i/100) for i in range(1001)]
        self.assertEqual(sorted(scores),scores)
        self.assertEqual(scores[0],0)
        self.assertEqual(scores[-1],10)
        self.assertGreater(scores[960],scores[930])
        self.assertLess(scores[960],10)
        self.assertEqual(scores[760],round(7.6*1.13425-.39538,2))

    def test_cheap_answers_extend_past_five_without_early_combo(self):
        s=fixture()
        observed=[]
        for i in range(1,9):
            s['cards'][i].update(type_line="Instant",text="Counter target spell.",mana_value=1,mana_cost="{U}")
            v=local_scoring.evaluate(s)
            self.assertIsNone(v["competitive"])
            observed.append(dict(v['components']['interaction'])['Cheap answers'])
        self.assertAlmostEqual(observed[4],.192097*5)
        self.assertGreater(observed[5],observed[4])
        self.assertLess(observed[7]-observed[6],observed[5]-observed[4])

    def test_recovery_targets_are_real_lands(self):
        s=fixture()
        s["cards"][0]["text"]="Return up to two target land cards from your graveyard to the battlefield."
        s["cards"][63]["text"]="{T}, Sacrifice this land: Add {C}."
        s["cards"][64]["text"]="{T}: Add {C}."
        v=local_scoring.evaluate(s)
        self.assertIn("63",v["commanderSupport"])
        self.assertNotIn("64",v["commanderSupport"])
        s["cards"][0]["text"]="Return target nonland card from your graveyard to the battlefield."
        self.assertNotIn("63",local_scoring.evaluate(s)["commanderSupport"])

    def test_color_support_ignores_legendary_spells_and_colorless_artifacts(self):
        s=fixture()
        s["cards"][0]["text"]="Leader gets +1/+1 for each color among other legendary permanents you control."
        s["cards"][1].update(type_line="Legendary Creature",colors=["U"])
        s["cards"][2].update(type_line="Legendary Sorcery",colors=["U"])
        s["cards"][3].update(type_line="Legendary Artifact",colors=[],color_identity_json=["U"])
        v=local_scoring.evaluate(s)
        self.assertEqual(set(v["commanderSupport"]),{"1"})
