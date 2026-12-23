"""Payments from opposing lands and sources with printed spending restrictions."""
from itertools import combinations_with_replacement
from unittest import TestCase
from unittest.mock import patch

from commander import mana_base as m, mana_lands as lands, mana_support
from test_mana_base import deck, land, pay_cost, spell
from test_mana_modes import fixed_draw


OTHER = "{T}: Add one mana of any color that a land an opponent controls could produce."
COLORS = m.mask("WUBRG")


class OpposingLands(TestCase):
    def test_generic_only_from_second_turn(self):
        orchard = land("WUBRG",99,OTHER)
        for code,normal,high in (("{1}",0,1),("{2}",1,1),("{W}",0,1),("{1}{W}",0,1),
                                 ("{1}{C}",0,0),("{B/R}{W/U}",0,1)):
            cards = deck(code,orchard)
            default = m.evaluate(cards)
            result = m.opponent_table(cards,default)
            self.assertEqual([result[x]["paid"] for x in ("none","generic","colors")],
                             [0,normal,high],code)
            self.assertEqual(default["tests"]["commander"]["paid"],normal)
            self.assertEqual(default["opponentSources"],[orchard["oracleId"]])
            self.assertIn("turn two",default["landModes"][orchard["oracleId"]]["note"])

    def test_no_assumption_for_self_reference_or_paid_ability(self):
        for line in (OTHER.replace("an opponent","you"),"{1}, "+OTHER,"{T}: Add {U}."):
            cards = deck("{2}",land("WUBRG",38,line))
            self.assertIsNone(m.opponent_table(cards,m.evaluate(cards)))
        self.assertIsNone(m.opponent_table([],None))

    def test_rock_requires_an_earlier_payment(self):
        stone = spell("rock","{2}",OTHER,"WUBRG")
        self.assertEqual(fixed_draw("{3}",stone,ordinary=2),1)
        self.assertEqual(fixed_draw("{3}",stone,ordinary=2,first_seen=3),0)
        self.assertEqual(fixed_draw("{2}{U}",stone,ordinary=2),0)
        self.assertEqual(fixed_draw("{3}",stone,ordinary=1),0)
        cards = deck("{2}{U}",land("C",37),stone)
        self.assertEqual(m.evaluate(cards)["tests"]["commander"]["paid"],0)
        self.assertGreater(m.evaluate(cards,opponent=COLORS)["tests"]["commander"]["paid"],0)
        self.assertEqual(m.evaluate(cards,opponent=0)["tests"]["commander"]["paid"],0)

    def test_same_samples_when_order_changes(self):
        cards = deck("{2}{U}",land("C",25),land("U",10),land("WUBRG",2,OTHER),
                     spell("rock","{2}",OTHER,"WUBRG"))
        def table(row):
            return m.opponent_table(row,m.evaluate(row))
        self.assertEqual(table(cards),table(cards[::-1]))
        none,base,high = table(cards).values()
        self.assertLess(none["paid"],base["paid"])
        self.assertLess(base["paid"],high["paid"])

    def test_generic_cannot_fill_any_missing_symbol_even_all_six(self):
        cards = deck("{1}{W}{U}{B}{R}{G}{C}",land("WUBRGC",5),land("WUBRG",2,OTHER))
        with patch.object(m,"_hands",return_value=[[lands.FULL]*7 for _ in range(8)]):
            result = m.opponent_table(cards,m.evaluate(cards))
        self.assertEqual(result["generic"]["enough"],1)
        self.assertEqual(result["generic"]["paid"],0)
        self.assertEqual(result["colors"]["paid"],1)


class RestrictedSpending(TestCase):
    def test_life_and_treasure_require_paid_sources(self):
        for line in ("{T}, Pay 2 life: Add one mana of any color.",
                     "{T}: Create a Treasure token. ({T}, Sacrifice this token: Add one mana of any color.)"):
            source = spell("mana","{3}",line)
            self.assertEqual(fixed_draw("{3}{R}",source,ordinary=3),1)
            self.assertEqual(fixed_draw("{2}{R}",source,ordinary=3),0)
            self.assertEqual(fixed_draw("{2}{R}{R}",source,ordinary=3),0)
            self.assertEqual(fixed_draw("{3}{R}",source,ordinary=3,first_seen=4),0)
            self.assertEqual(fixed_draw("{C}{C}{C}{C}",source,ordinary=3),0)
            condition = dict(source,text=line.split(" (")[0]+" Activate only during combat.")
            self.assertEqual(pay_cost("{4}{R}",land("C",38),condition)["paid"],0)

    def test_minimum_value_and_x_clause(self):
        text = ("{T}: Add {G}{U}. Spend this mana only to cast spells with mana value 5 or greater "
                "or spells with {X} in their mana costs.")
        source = spell("maker","{3}",text,kind="Creature")
        self.assertEqual(fixed_draw("{3}{G}",source,ordinary=3),0)
        self.assertEqual(fixed_draw("{3}{G}{U}",source,ordinary=3),1)
        self.assertEqual(fixed_draw("{3}{U}{U}",source,ordinary=3),0)
        self.assertEqual(fixed_draw("{3}{G}{U}",source,first_seen=5),0)
        rule = mana_support._restriction(text.lower())
        self.assertTrue(mana_support._matches(rule,spell("x","{X}{G}")))
        self.assertFalse(mana_support._matches(rule,spell("y","{3}{G}")))
        self.assertFalse(mana_support._matches(rule,spell("z","{4}{U}",kind="Land")))

    def test_colored_only_mana_needs_distinct_sources_for_every_pip_and_generic(self):
        text = "{T}: Add {W}{U}{B}{R}{G}. This mana can't be spent to pay generic mana costs."
        source = spell("five","{2}",text,kind="Creature")
        rule = mana_support._restriction(text.lower())
        self.assertFalse(mana_support._matches(rule,spell("generic","{5}{C}")))
        self.assertTrue(mana_support._matches(rule,spell("hybrid","{3}{W/U}")))
        # Check against a physical assignment independent of the solver.
        def can_pay(needs,pool):
            return not needs or any(needs[0]&available and can_pay(needs[1:],pool[:i]+pool[i+1:])
                                    for i,available in enumerate(pool))
        for lands_in_hand in (["C","C"],["WU","W"],["W","C"]):
            resources = [set(x+"1") for x in lands_in_hand]+[set(c) for c in "WUBRG"]
            with patch.object(m,"_hands",return_value=[[lands.FULL]*3 for _ in range(8)]):
                for pips in combinations_with_replacement(("1","W","U","C","W/U"),4):
                    code = "".join("{"+p+"}" for p in pips)
                    row = pay_cost(code,*(land(k) for k in lands_in_hand),source)
                    expected = can_pay([set(p) for p in pips],resources)
                    self.assertEqual(row["paid"],float(expected),(code,lands_in_hand))
                    self.assertLessEqual(row["paid"],row["enough"])
