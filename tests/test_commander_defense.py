"""Physical deal tests for defense and independent turn-five bracket evidence."""
from unittest import TestCase
from unittest.mock import patch

from commander import commander_defense as cd, competitive as comp, mana_base as mana
from commander import local_scoring as score
from test_mana_base import deck, land, spell

VEIL = "Target creature you control gains hexproof until end of turn."
TEAM = "Creatures you control gain indestructible until end of turn."
RETURN = 'Until end of turn, target creature gains "When this creature dies, return it to the battlefield tapped under its owner’s control."'


def instant(name="save", text=VEIL, code="{U}"):
    return spell(name,code,text,kind="Instant")


def measure(*pieces,code="{U}",skip=(),late=None,leader_text=""):
    cards=deck(code,*pieces)
    cards[0].update(card_name="First",text=leader_text)
    leaders=[c for c in cards if c["role"]!="main"]
    lands,rocks,_,_=mana._inputs(cards)
    slots=mana._nonland_slots(cards,lands,rocks)
    hands=[[mana.FULL]*99 for _ in range(8)]
    for i,c in slots:
        for turn in range((late or {}).get(c["oracleId"],0)):
            hands[turn][i]=0
    with patch.object(mana,"_hands",return_value=hands):
        return cd.measure(cards,leaders,skip)


class ProtectionWindows(TestCase):
    def test_distinct_coverage_and_no_double_spend(self):
        for text,coverage in ((VEIL,(1,1,0)),(TEAM,(1,0,1)),(RETURN,(1,0,1)),
                              ("Target creature you control phases out.",(1,1,1)),
                              ("Permanents you control gain hexproof from blue and from black.",(1,0,0))):
            with self.subTest(text=text):
                report=measure(land("U",2),instant(text=text))
                rows=report["windows"]
                self.assertFalse(any(rows[0][k] for k in ("destroy","exile","sweep")))
                self.assertEqual(tuple(rows[1][k] for k in ("destroy","exile","sweep")),coverage)
        self.assertEqual(measure(land("U"),instant())["units"],0)
        self.assertEqual(measure(land("U",3),instant(code="{W}"))["units"],0)
        self.assertGreater(measure(land("U"),land("W"),instant(code="{W}"))["units"],0)

    def test_same_hand_covers_one_event_only_and_skip_counted_answer(self):
        first=measure(land("U",3),instant())
        both=measure(land("U",3),instant(),instant("again"))
        self.assertEqual(first["units"],both["units"])
        self.assertIsNone(measure(land("U",3),instant(),skip=(2,)))
        self.assertIsNone(measure(land("U",3),instant(),leader_text="Hexproof"))
        self.assertGreater(measure(land("U",3),instant(),instant("second",TEAM))["units"],first["units"])

    def test_holding_a_spell_and_setting_up_earlier_are_distinct(self):
        boots=spell("boots","{1}","Equipped creature has hexproof.\nEquip {0}",kind="Artifact — Equipment")
        mother=spell("mother","{U}","{T}: Target creature you control gains protection from the color of your choice until end of turn.",kind="Creature")
        for card,expected in ((boots,.5),(mother,1)):
            result=measure(land("U",2),card,late={card["oracleId"]:2})
            self.assertEqual([w["exile"] for w in result["windows"]],[0,0,expected])
        self.assertEqual([w["exile"] for w in measure(land("U",2),instant(),late={"save":2})["windows"]],[0,1,1])
        self.assertIsNone(measure(land("U",3),spell("aura","{U}","Enchant creature\n{U}: Enchanted creature gains shroud until end of turn.",kind="Enchantment — Aura")))

    def test_equipment_payment_includes_the_activated_ability(self):
        robe=spell("robe","{1}","Astral — {1}{W}: Equipped creature phases out.\nEquip {1}",kind="Artifact — Equipment")
        self.assertEqual(measure(land("U",5),robe,code="{1}{U}")["units"],0)
        paid=measure(land("U",4),land("W"),robe,code="{1}{U}")
        self.assertEqual(paid["cards"]["robe"]["fee"],3)
        self.assertEqual(paid["units"],0)  # Five mana exceeds the turn-four window.
        self.assertEqual(cd._coverage("protection from each color"),cd.DESTROY | cd.EXILE)

    def test_free_cast_requires_commander_payment_and_does_not_cover_exile(self):
        card=instant(text="If you control a commander, you may cast this spell without paying its mana cost.\n"+TEAM,code="{2}{W}")
        self.assertEqual(measure(land("W"),card)["units"],0)
        row=measure(land("U"),card)["windows"][0]
        self.assertEqual((row["destroy"],row["exile"],row["sweep"]),(1,0,1))

    def test_different_partners_have_separate_costs_and_targets(self):
        other=dict(spell("p","{W}",kind="Legendary Creature"),role="partner",card_name="Other")
        out=measure(land("U",3),instant(),other)
        # Normalize by one slot in the actual 98- or 99-card library.
        single=measure(land("U",3),instant())["units"]
        self.assertAlmostEqual(out["units"],single*98/(2*99),delta=1e-6)
        self.assertTrue(all(w["destroy"]==0 for w in out["windows"] if w["leader"]=="Other"))
        self.assertIsNone(measure(land("U",3),instant(text="Artifacts you control gain indestructible until end of turn.")))

    def test_fast_land_and_rock_can_help_but_not_restricted_mana(self):
        tomb=land("C",1,"{T}: Add {C}{C}. This land deals 2 damage to you.")
        workshop=land("C",1,"{T}: Add {C}{C}{C}. Spend this mana only to cast artifact spells.")
        ring=spell("ring","{1}","{T}: Add {C}{C}.","C")
        for boost,ready in [(tomb,1),(workshop,0),(ring,1)]:
            with self.subTest(source=boost["text"]):
                result=measure(land("U"),instant(code="{1}{U}"),boost,code="{1}")
                self.assertEqual(result["windows"][1]["destroy"],ready)

    def test_unaffordable_protection_does_not_count_as_immediate_interaction(self):
        def calc(save):
            cards=deck("{U}",land("U",38),save)
            for c in cards:
                c.update(card_name=c["oracleId"],roleTags={},keywords=[])
                c.setdefault("mana_value",0)
            return score.evaluate(dict(cards=cards,isCommander=True,tagsUpdated="yes",construction=[],patterns=[],
                guidance=dict(current=dict(over=[]),listed=[],fast=[]),combos=dict(identified=100,included=[],pairs=[],setupPairs=[])))
        cheap,wrong=calc(instant()),calc(instant(code="{W}"))
        self.assertGreater(cheap["interaction"],wrong["interaction"])
        self.assertEqual(wrong["interaction"],0)
        self.assertGreater(cheap["power"],wrong["power"])
        self.assertTrue(cheap["commanderDefense"]["cards"])
        self.assertAlmostEqual(cheap["interaction"],sum(x for _,x in cheap["components"]["interaction"]),delta=.0051)


class SetupPace(TestCase):
    def test_distinct_roles_and_five_draw_reference(self):
        for size in (98,99):
            hands=[spell(str(i),"{U}") for i in range(size)]
            def check(n):
                ids=[c["oracleId"] for c in hands]
                observed={"roles":{"burst":set(ids[:n]),"stack":set(ids[n:2*n]),"denial":set()},
                          "access":set(ids[2*n:3*n])}
                return comp.setup_pace(hands,observed,{},[],{},None)
            self.assertFalse(check(1)["supported"])
            self.assertTrue(check(12)["supported"])
            self.assertEqual(check(1)["reference"],round(comp.midpoint(size,12),8))
            self.assertEqual(comp.opportunity(hands,{"0"},{"0"},{"1"},12),0)
            self.assertEqual(comp.opportunity(hands,{"0"},{"1"},{"2"},12,setup={"2"}),0)
