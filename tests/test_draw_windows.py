"""Compare draw events, physical slots, commander access and payments independently."""
from unittest import TestCase
from unittest.mock import patch
from commander import draw_windows as dw, mana_base as m, local_scoring as score
from test_mana_base import deck, spell, land


STUDY = "Whenever an opponent casts a spell, you may draw a card unless that player pays {1}."
REMORA = "Cumulative upkeep {1} (Pay this each upkeep.)\nWhenever an opponent casts a noncreature spell, you may draw a card unless that player pays {4}."
SECOND = "Whenever an opponent casts their second spell each turn, draw a card."
RING = "{T}: Put a burden counter on The One Ring, then draw a card for each burden counter on The One Ring."
TAX = "Whenever an opponent casts their first noncreature spell each turn, draw a card unless that player pays {X}, where X is this creature's power."


def effect(text=STUDY,cost="{2}{U}",kind="Enchantment",key="engine"):
    return spell(key,cost,text,kind=kind)


def scenario(cards,late=None):
    sources,rocks,_,_=m._inputs(cards)
    slots=m._nonland_slots(cards,sources,rocks)
    hands=[[m.FULL]*99 for _ in range(8)]
    for i,c in slots:
        for turn in range((late or {}).get(c["oracleId"],0)):
            hands[turn][i]=0
    with patch.object(m,"_hands",return_value=hands):
        return m.evaluate(cards)["drawWindows"]


class DrawWindowTests(TestCase):
    def test_available_early_late_or_missing(self):
        cards=deck("{W}",land("U",3),effect())
        for t,expected in [(0,11),(5,11),(6,5),(7,0)]:
            d=scenario(cards,{"engine":t})
            self.assertEqual((d["quiet"],d["busy"],d["extra"]),(0,expected,expected/2))

    def test_trigger_costs_are_effect_specific(self):
        for rule,low,high in [(REMORA,3,5),(SECOND,0,5),
                              ("Whenever an opponent draws a card, you may draw two cards.",11,15),
                              ("Whenever an opponent draws their second card each turn, you draw a card.",0,1)]:
            row=scenario(deck("{W}",land("U",3),effect(rule)))
            self.assertEqual((row["quiet"],row["busy"]),(low,high))
        for power,low in [("1",0),("2",3)]:
            row=scenario(deck("{U}",land("W"),dict(effect(TAX,"{W}","Artifact Creature"),power=power)))
            self.assertEqual((row["quiet"],row["busy"]),(low,5))
        self.assertIsNone(dw.identify("creature",TAX.lower(),"*"))

    def test_one_tap_then_untap_with_no_free_creature_activation(self):
        ring=effect(RING,"{4}","Legendary Artifact")
        cards=deck("{U}",land("C",4),ring)
        self.assertEqual(scenario(cards)["extra"],2)
        self.assertEqual(scenario(cards,{"engine":6})["extra"],0)
        ring["type_line"]="Artifact Creature"
        self.assertIsNone(scenario(cards))

    def test_no_credit_for_unrelated_triggers_or_gated_text(self):
        for text in ["Whenever an opponent draws a card, create a Treasure token.",
                     "Whenever an opponent casts their first noncreature spell each turn, you recruit. (Draw a card, then discard a card.)",
                     "Whenever an opponent casts a creature spell, investigate. (Draw a card.)",
                     "Whenever an opponent casts a spell with mana value less than this creature's power, draw a card.",
                     "Whenever an opponent casts a spell, draw a card, then discard a card.",
                     "As an additional cost to cast this spell, discard a card.\n"+STUDY,
                     "Cumulative upkeep—Pay 3 life.\n"+STUDY]:
            self.assertIsNone(dw.identify("enchantment",text.lower(),"1"))
        front=dict(effect(),layout="transform",faces_json=[effect("Draw a card."),effect()])
        self.assertIsNone(scenario(deck("{U}",land("U",3),front)))

    def test_producer_cannot_imprint_its_own_engine(self):
        imprint=spell("mox","{0}","Imprint — When this artifact enters, you may exile a nonartifact, nonland card from your hand.\n{T}: Add one mana of any of the exiled card's colors.","U")
        self.assertEqual(scenario(deck("{U}",land("C",2),imprint,dict(effect(),colors=["U"])))["extra"],0)

    def test_need_colored_mana_and_a_legal_target_for_acceleration(self):
        self.assertEqual(scenario(deck("{U}",land("C",5),effect()))["extra"],0)
        rock=spell("rock","{2}","{T}: Add {U}.","U")
        self.assertEqual(scenario(deck("{U}",land("C",2),rock,effect()))["extra"],5.5)
        restricted=land("C",1,"{T}: Add {C}{C}{C}. Spend this mana only to cast artifact spells.")
        self.assertEqual(scenario(deck("{U}",land("U"),restricted,effect()))["extra"],0)

    def test_one_result_per_hand_and_partner_access(self):
        cards=deck("{U}",land("U",3),effect(),effect(key="second"))
        self.assertEqual(scenario(cards)["busy"],11)
        two=deck("{U}",land("U",3),effect(),effect(REMORA,key="second"))
        self.assertEqual(scenario(two)["extra"],7)
        paired=deck("{W}",land("U",35),dict(effect(SECOND,"{1}{U}","Legendary Creature"),role="partner"))
        d=m.evaluate(paired)["drawWindows"]
        self.assertTrue(d["cards"]["engine"]["leader"])
        self.assertGreater(d["cards"]["engine"]["byFive"],.65)
        self.assertEqual(m.evaluate(paired[::-1])["drawWindows"],d)

    def test_unfunded_or_missing_mana_data_is_safe(self):
        rows=deck("{U}",land("C",36),effect())
        for c in rows:
            c.update(card_name=c["oracleId"],roleTags={},keywords=[])
            c.setdefault("mana_value",0)
        s=dict(cards=rows,isCommander=True,tagsUpdated="yes",construction=[],patterns=[],
               guidance=dict(current=dict(over=[]),listed=[],fast=[]),combos=dict(identified=100,included=[],pairs=[],setupPairs=[]))
        v=score.evaluate(s)
        self.assertEqual(v["manaBase"]["drawWindows"]["extra"],0)
        with patch.object(dw,"measure",side_effect=ValueError("unsupported cost")):
            other=score.evaluate(s)
        self.assertEqual(other["power"],v["power"])
        self.assertIsNone(other["manaBase"]["drawWindows"])
        for c in rows:
            c.update(mana_cost="",mana_value=0)
        self.assertIsNone(score.evaluate(s)["manaBase"])
