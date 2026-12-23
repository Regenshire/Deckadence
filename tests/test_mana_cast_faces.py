"""A split spell or Adventure uses the spell's own mana permissions."""
from unittest import TestCase

from commander import mana_base as m
from test_mana_base import deck, land, spell


def pair(cost1,cost2,layout="adventure",types=("Creature Dragon","Instant — Adventure"),text=""):
    front = spell("front",cost1,kind=types[0])
    back = spell("back",cost2,text=text,kind=types[1])
    return dict(front,layout=layout,faces_json=[dict(front,face_name="Front"),dict(back,face_name="Back")])


class CastFaceTests(TestCase):
    def test_costly_creature_with_cheap_adventure(self):
        result=m.evaluate(deck("{U}",land("UW",36),pair("{5}{U}{U}","{1}{W}")))
        self.assertEqual(result["slots"],2)
        row=result["tests"]["front"]
        self.assertEqual(row["choiceType"],"faces")
        self.assertEqual((row["cost"],row["turn"]),("{1}{W}",2))
        high,low=row["choices"]
        self.assertEqual([high["rule"],low["rule"]],["Front","Back"])
        self.assertEqual(row["paid"],low["paid"])
        self.assertGreater(row["paid"],high["paid"])

    def test_no_creature_mana_for_adventure(self):
        dragon=land("CWUBRG",35,"{T}: Add {C}.\n{T}: Add one mana of any color. Spend this mana only to cast a Dragon creature spell.")
        result=m.evaluate(deck("{U}",dragon,pair("{3}{U}","{U}")))
        row=result["tests"]["front"]
        self.assertEqual(row["paid"],0)
        self.assertGreater(row["choices"][0]["paid"],0)
        self.assertEqual(row["choices"][1]["paid"],0)
        equal=m.evaluate(deck("{U}",dragon,pair("{U}","{U}")))["tests"]["front"]
        self.assertEqual(equal["costOptions"],["{U}"])
        self.assertGreater(equal["paid"],.9)
        self.assertEqual(equal["choices"][1]["paid"],0)

    def test_options_share_the_same_deal(self):
        card=pair("{1}{U}","{1}{W}","split",("Sorcery","Instant"))
        lands=[land("U",9),land("W",9),land("C",18)]
        row=m.evaluate(deck("{U}",*lands,card))["tests"]["front"]
        hybrid=m.evaluate(deck("{U}",*lands,spell("one","{1}{W/U}",kind="Instant")))["tests"]["one"]
        self.assertEqual(row["paid"],hybrid["paid"])
        self.assertEqual(row["costOptions"],["{1}{U}","{1}{W}"])
        self.assertGreater(row["paid"],max(c["paid"] for c in row["choices"]))
        self.assertLess(row["paid"],sum(c["paid"] for c in row["choices"]))

    def test_aftermath_and_transformation_are_not_in_hand(self):
        for card in (pair("{3}{W}","{1}{W}","split",("Sorcery","Sorcery"),"Aftermath (Cast this spell only from your graveyard.)"),
                     pair("{3}{W}","{W}","transform")):
            row=m.evaluate(deck("{U}",land("W",35),card))["tests"]["front"]
            self.assertEqual(row["turn"],4)
            self.assertNotIn("choices",row)

    def test_variable_or_outside_window_preserves_fixed_cost(self):
        for code in ("{X}{W}","{7}{W}",""):
            row=m.evaluate(deck("{U}",land("W",35),pair("{1}{W}",code)))["tests"]["front"]
            self.assertEqual(row["cost"],"{1}{W}")
            self.assertNotIn("choices",row)
            row=m.evaluate(deck("{U}",land("W",35),pair(code,"{1}{W}")))["tests"]["front"]
            self.assertEqual(row["cost"],"{1}{W}")
            self.assertEqual(row["choices"][0]["rule"],"Back")

    def test_modal_spells_and_room_doors(self):
        for layout,types in (("modal_dfc",("Instant","Sorcery")),("split",("Enchantment — Room",)*2)):
            row=m.evaluate(deck("{W}",land("W",35),pair("{4}{W}","{U}",layout,types)))["tests"]["front"]
            self.assertEqual(row["turn"],1)
            self.assertEqual(row["paid"],0)
            self.assertGreater(row["choices"][0]["paid"],0)
