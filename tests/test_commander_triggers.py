"""Synthetic, deck-independent checks of triggered resources and mana failures."""
from itertools import combinations
from math import comb
from unittest import TestCase
from unittest.mock import patch

from commander import commander_triggers as ct, mana_base as mb, mana_support, resource_roles as rr
from commander import local_scoring
from test_local_scoring import fixture
from test_mana_base import deck, land, spell


class TriggerTests(TestCase):
    def test_best_single_hit_with_replacement_excluded(self):
        leader = dict(mana_value=5)
        cards = [spell('big','{7}',kind='Creature — Wolf'),
                 dict(spell('small','{3}',kind='Creature — Shapeshifter'),keywords=['Changeling']),
                 spell('wrong','{5}',kind='Kindred Instant — Wolf')]
        result = ct._deploy(cards,leader,"wolf",2,6,.5)
        self.assertEqual(result["targets"],['big','small'])
        self.assertAlmostEqual(result["hit"],1-comb(4,2)/comb(6,2))
        maxima = [max(pair) for pair in combinations([5,3,0,0,0,0],2)]
        self.assertAlmostEqual(result["expected"],sum(maxima)/len(maxima))
        self.assertAlmostEqual(result["units"],.5*result["expected"])
        self.assertGreater(ct._deploy(cards,leader,"bear",2,6,1)["units"],0)
        self.assertEqual(ct._deploy(cards[:1],leader,"bear",2,6,1)["units"],0)

    def test_mill_carries_spare_land_only_once(self):
        for n in range(7):
            c = land("G",n)
            result = ct._recover([c],2,6,.8,{c["oracleId"]:dict(colors="G")})
            outcomes = []
            for lands in combinations(range(6),n):
                a = sum(i in lands for i in range(2))
                b = sum(i in lands for i in (2,3))
                outcomes.append((a>=1,b+max(0,a-1)>=1))
            for j,key in enumerate(("hit","repeat")):
                self.assertAlmostEqual(result[key],sum(r[j] for r in outcomes)/len(outcomes))
            self.assertAlmostEqual(result["units"],.8*(result["hit"]+result["repeat"]))

    def test_spell_front_is_not_a_graveyard_land(self):
        back = spell('modal','{1}',kind="Instant // Land")
        result = ct._recover([back],3,99,1,{"modal":dict(colors="G")})
        self.assertEqual(result["slots"],0)

    def test_spell_targets_exclude_abilities_and_stack_only(self):
        for rule in ("Counter target spell.","Return target creature card from your graveyard to your hand.",
                     "Copy target instant or sorcery spell.", "As an additional cost, discard a card."):
            self.assertIsNone(ct._cast(spell('test','{1}',rule,kind='Instant')))
        self.assertFalse(ct._cast(spell('body','{2}','When this creature enters, destroy target creature.',kind='Creature'))[1])
        for kind,t in [("Enchantment — Aura","Enchant creature"),("Enchantment — Aura Curse","Enchant player"),
                       ("Sorcery","Target player draws two cards."),("Instant","Destroy target nonland permanent.")]:
            self.assertTrue(ct._cast(spell('copy','{U}',t,kind=kind))[1])

    def test_distinct_spells_same_turn_and_colors(self):
        copy = spell("target","{U}","Tap target creature.",kind="Instant")
        def check(*cards):
            data=deck("{1}",land("U",35),copy,*cards)
            return ct._second_spell(data,data[0],99)
        self.assertEqual(check()["pair"],0)
        self.assertEqual(check(spell("other","{2}"))["hit"],0)
        self.assertEqual(check(spell("off","{R}"))["hit"],0)
        result=check(spell("start","{U}"))
        self.assertGreater(result["hit"],0)
        self.assertLessEqual(result["hit"],result["pair"])
        self.assertLessEqual(result["pair"],result["active"])
        self.assertAlmostEqual(result["units"],result["hit"]/2)

    def test_exit_cost_and_effect_are_separate(self):
        self.assertTrue(rr.graveyard_tokens("Whenever one or more cards leave your graveyard, create a 2/2 blue Bird creature token."))
        self.assertTrue(rr.moves_from_graveyard("Delve"))
        self.assertTrue(rr.moves_from_graveyard("Return target creature card from your graveyard to your hand."))
        self.assertFalse(rr.moves_from_graveyard("Mill three cards."))
        self.assertFalse(rr.moves_from_graveyard("Spend this mana only to cast a spell from your graveyard."))
        self.assertFalse(rr.moves_from_graveyard("Exile a card from target player's graveyard."))
        self.assertEqual(rr.exit_payment("Draw a card.\nFlashback {5}{B}",2),6)
        self.assertEqual(rr.exit_payment("Return this card from your graveyard to your hand.\nEmbalm {6}{W}",2),2)
        self.assertTrue(rr.graveyard_interaction("If a card would be put into an opponent's graveyard from anywhere, instead exile it."))
        self.assertTrue(rr.graveyard_size("Its power and toughness are each equal to the number of cards in all graveyards."))

    def test_mana_granted_to_all_creatures(self):
        rule='Creatures you control have "{T}: Add one mana of any color."'
        producer=spell("tap","{2}",rule,kind="Enchantment Creature")
        self.assertEqual(mana_support.source(producer).budget,2)
        for other in (dict(producer,text="Other creatures you control have "+rule.split("have ")[1]),
                      dict(producer,type_line="Enchantment")):
            self.assertIsNone(mana_support.source(other).budget)
        for code,yes in (("{1}{W}",False),("{2}{W}",True)):
            r=mb.evaluate(deck(code,land("C",38),producer))["tests"]["commander"]
            self.assertEqual(r["paid"]>0,yes)


class ManaRecoveryTests(TestCase):
    def test_one_mana_spell_can_use_later_rock_at_original_price(self):
        rock=spell("fix","{2}","{T}: Add {U}.","U")
        data=deck("{U}",land("C",36),rock)
        first=mb.evaluate(data)["tests"]["commander"]
        self.assertEqual(first["paid"],0)
        self.assertGreater(mb.recovered(data,{"commander"})["commander"],0)
        self.assertEqual(mb.recovered(data,{"fix"}),{"fix":0.})
        self.assertEqual(mb.recovered(data,set()),{})

    def test_later_restrictions_explicit_colorless_and_slot_reservation(self):
        rock=spell("fix","{2}","{T}: Add {U}. Spend this mana only to cast creature spells.","U")
        for code,line,yes in (("{U}","Instant",False),("{U}","Creature",True),("{C}","Creature",False)):
            cards=deck(code,land("W",36),rock,leader=line)
            self.assertEqual(mb.recovered(cards,{"commander"})["commander"]>0,yes)
        same=deck("{U}",land("C",36),spell("self","{U}","{T}: Add {U}.","U"))
        self.assertEqual(mb.recovered(same,{"self"}),{"self":0.})

    def test_missing_answer_color_limits_only_relevant_scores(self):
        data=fixture()
        for c in data["cards"]:
            if c["type_line"]=="Basic Land":
                c.update(produces=["C"],text="{T}: Add {C}.")
        for c in data["cards"][2:9]:
            c.update(mana_cost="{U}",mana_value=1,text="Counter target spell.",type_line="Instant")
        v=local_scoring.evaluate(data)
        self.assertEqual(v["interaction"],0)
        self.assertEqual(v["symbolLimits"]["interaction"]["bySeven"],0)
        self.assertNotIn("speed",v["symbolLimits"])
        for key,parts in v["components"].items():
            self.assertAlmostEqual(sum(value for _,value in parts),v[key],delta=.0051)
        with patch.object(mb,"recovered",side_effect=ValueError("incomplete optional data")):
            self.assertGreater(local_scoring.evaluate(data)["interaction"],0)
        for c in data["cards"]:
            if c["type_line"]=="Basic Land":
                c.update(produces=["U"],text="{T}: Add {U}.")
        with patch.object(mb,"recovered",side_effect=AssertionError("redundant test")):
            funded=local_scoring.evaluate(data)
        self.assertFalse(funded["symbolLimits"])
        self.assertGreater(funded["power"],v["power"])
