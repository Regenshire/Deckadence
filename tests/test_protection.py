"""Executable timing for commander protection. Never substitute spell count for mana."""
from itertools import combinations
from unittest import TestCase

from commander import protection as p, score_timing, scoring_profile


def card(name, cost, text, line="Instant", mv=1, **more):
    c = dict(oracleId=name, card_name=name, mana_cost=cost, mana_value=mv,
             type_line=line, text=text, quantity=1, role="main", roleTags={"Protection":[]})
    c.update(more)
    return c


leader = card("Leader","{G}{W}","","Legendary Creature",2,role="commander",colors=["G","W"],roleTags={})
walker = dict(leader,type_line="Legendary Planeswalker")
veil = card("Veil","{G}","Put a +1/+1 counter on target creature you control. It gains hexproof until end of turn.")
mother = card("Mother","{W}","{T}: Target creature you control gains protection from the color of your choice until end of turn.","Creature")
boots = card("Boots","{2}","Equipped creature has hexproof and haste.\nEquip {1}","Artifact — Equipment",2)


class ProtectionTests(TestCase):
    def test_flash_auras_do_not_need_an_attach_trigger(self):
        wings = card("Wings","{1}{W}","Flash\nEnchant creature you control\nEnchanted creature has flying and hexproof.\nWhenever a creature enters, you may pay {1}.","Enchantment — Aura",2)
        r = p.route(wings,leader)
        self.assertEqual((r["mode"],r["fee"],r["benefit"]),("hand",2,"Hexproof"))
        self.assertIsNone(p.route(wings,walker))
        self.assertIsNone(p.route(dict(wings,text=wings["text"][6:]),leader))
        ward = dict(wings,text="You may cast this spell as though it had flash if it targets a commander.\nEnchant creature\nEnchanted creature has indestructible.")
        self.assertEqual(p.route(ward,leader)["mode"],"hand")

    def test_free_cast_and_x_minimum_are_explicit(self):
        free = card("Maneuver","{2}{W}","If you control a commander, you may cast this spell without paying its mana cost.\nCreatures you control gain indestructible until end of turn.",mv=3)
        self.assertEqual(p.route(free,leader)["fee"],0)
        self.assertIsNone(p.route(free,walker))
        stand = card("Stand","{X}{G}","Target creature you control gets +X/+X and gains hexproof and indestructible until end of turn.")
        self.assertIn("X = 0",p.route(stand,leader)["note"])
        self.assertEqual(p.route(stand,leader)["fee"],1)
        self.assertIsNone(p.route(dict(stand,text="X target creatures gain hexproof."),leader))

    def test_activation_and_equipment_are_distinct(self):
        mite = dict(mother,text="{W/P}, {T}: Choose a color. Another target creature you control gains hexproof from the chosen color until end of turn.")
        spirit = dict(mother,text="Sacrifice this creature: Creatures you control gain indestructible until end of turn.")
        for spell,mode,fee in ((mother,"activate",0),(mite,"activate",1),(spirit,"activate",0),
                             (boots,"equip",1),(dict(boots,text=boots["text"]+"\nEquip commander {0}"),"equip",0)):
            with self.subTest(spell=spell):
                r=p.route(spell,leader)
                self.assertEqual((r["mode"],r["fee"]),(mode,fee))
        self.assertIsNone(p.route(dict(mother,text="Sacrifice a land: Target creature gains hexproof."),leader))
        self.assertIsNone(p.route(boots,walker))

    def test_modal_spell_and_split_back_face(self):
        modal = card("Choice","{1}{G}","Choose one —\n• Destroy target artifact.\n• Target creature gains hexproof and indestructible.",mv=2)
        self.assertEqual(p.route(modal,leader)["benefit"],"Hexproof and indestructible")
        other = card("No More","{2}{W}","Any number of target creatures you control phase out.",mv=3)
        combined = dict(modal,layout="split",faces_json=[dict(modal,text="Draw a card."),other])
        self.assertEqual(p.route(combined,leader)["face"],1)
        self.assertEqual(p.route(combined,leader)["fee"],3)
        self.assertIsNone(p.route(dict(combined,layout="transform"),leader))

    def test_unsupported_recipients_and_costs(self):
        for text in ("Artifact creatures you control gain indestructible.",
                     "Target creature you don't control gains hexproof.",
                     "Target creature an opponent controls gains hexproof.",
                     "Red creatures you control gain protection from blue.",
                     "Attacking creatures you control gain hexproof.",
                     "Creatures you control with a +1/+1 counter on them gain hexproof.",
                     "As an additional cost to cast this spell, sacrifice an artifact. Target creature gains hexproof."):
            self.assertIsNone(p.route(dict(veil,text=text),leader),text)
        self.assertIsNotNone(p.route(dict(veil,text="Target permanent you control gains indestructible."),walker))

    def test_team_protection_excludes_hexproof_and_commander_only(self):
        for text in ("creatures you control gain hexproof.", "commander creatures you control have indestructible.",
                     "target creature gains indestructible."):
            self.assertFalse(p.protects_team(text))
        for text in ("creatures you control gain indestructible.", "all nonland permanents you control phase out.",
                     "draw a card for each creature you control with a counter on it. those creatures gain indestructible."):
            self.assertTrue(p.protects_team(text))

    def test_removal_and_self_uncounterable_spells_are_not_protection(self):
        h = card("Hex","{G}","Permanents you control gain hexproof until end of turn.")
        destroy = card("Verdict","{1}{W}{W}{U}","This spell can't be countered.\nDestroy all creatures.",mv=4,roleTags={})
        aura = card("Mutation","{1}{W}","Enchant creature\nEnchanted creature has indestructible and loses all other abilities.","Enchantment — Aura",2)
        _, groups = scoring_profile.collect([leader,h,destroy,aura],[leader],set(),set(),[],0)
        self.assertEqual(groups["protect"],[1])
        self.assertEqual(groups["wrathSave"],[])

    def test_earlier_setup_matches_exhaustive_hands_including_last_draw(self):
        methods = ((1,0,1),(2,1,2),(4,0,1))
        library = [None]*4 + [(1,0),(2,1),(2,1),(4,0),(20,0),(20,0)]
        for t in range(2,6):
            hits = total = 0
            for hand in combinations(range(len(library)),2+t):
                for last in hand:
                    total += 1
                    prior = [library[i] for i in hand if i!=last]
                    n = prior.count(None)
                    left = min(t,n+int(library[last] is None))-2
                    hits += any(line and line[0]<=min(t-1,n) and line[1]<=left for line in prior)
            self.assertAlmostEqual(p.deployed(10,4,t,2,methods,opening=2),hits/total)

    def test_defense_rows_remain_separate_from_generic_responses(self):
        land=card("Land","", "", "Basic Land",0, quantity=37)
        blank=card("Blank","{6}", "", "Creature",6, quantity=58)
        counter=card("Counter","{U}", "Counter target spell.")
        s=dict(cards=[leader,veil,mother,boots,counter,land,blank],combos={})
        v=dict(evidence=dict(protect=["Veil","Mother","Boots"],counter=["Counter"]))
        def rows():
            return {r["kind"]:r for r in score_timing.timeline(s,v)["sections"][0]["rows"]}
        r=rows()
        self.assertEqual(r["reserve"]["count"],2)
        self.assertEqual(r["saveNow"]["indices"],[1])
        self.assertEqual(r["saveNow"]["chances"][0],0)
        self.assertGreater(r["saveReady"]["chances"][0],0)
        self.assertEqual(r["equip"]["chances"][0],0)
        self.assertGreater(r["equip"]["chances"][1],0)
        v["evidence"]["counter"]=[]
        self.assertNotIn("saveNow",rows())
        self.assertTrue(rows()["reserve"]["guardOnly"])
