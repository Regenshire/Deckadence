"""Behavior checks for local interaction, protection and mana estimates."""
from math import sqrt
from unittest import TestCase

from commander import local_scoring, score_timing
from commander.stack_answers import response
from test_local_scoring import fixture


def spell(text, **changes):
    return dict(dict(type_line="Instant", mana_value=2, mana_cost="{1}{U}", text=text), **changes)


def slot(**fields):
    data = fixture()
    data["cards"][1].update(fields)
    return data, local_scoring.evaluate(data)


def reserve(snapshot, score):
    rows = score_timing.timeline(snapshot, score)["sections"][0]["rows"]
    return next((r for r in rows if r["kind"] == "reserve"), None)


class StackAnswerTests(TestCase):
    def test_limited_targets_are_not_unconditional(self):
        self.assertTrue(response(spell("Counter target spell. Draw a card.")).broad)
        for text in ("Counter target noncreature spell.", "Counter target spell unless its controller pays {3}.",
                     "Counter target spell with mana value 4 or greater.", "Counter all other spells.",
                     "Counter target creature spell. If the gift was promised, instead counter target spell."):
            with self.subTest(text=text):
                answer = response(spell(text))
                self.assertEqual(answer.method, "counter")
                self.assertFalse(answer.broad)

    def test_ability_only_not_counted_as_spell_counter(self):
        for text in ("Counter target activated or triggered ability.",
                     "Counter target activated ability of a spell."):
            _, score = slot(**spell(text))
            self.assertNotIn("counter", score["evidence"])
            self.assertEqual(score["evidence"]["abilityCounter"], ["1"])
            self.assertEqual(score["responses"]["1"]["method"], "ability")
        _, score = slot(**spell("Counter target spell, activated ability, or triggered ability."))
        self.assertIn("1", score["evidence"]["counter"])
        self.assertIn("1", score["evidence"]["abilityCounter"])
        self.assertNotIn("otherStack", score["evidence"])
        self.assertIn("Answers 1 ", score["details"]["interaction"])

    def test_passive_self_protection_is_not_an_answer(self):
        for text in ("Ward {2} (Whenever this creature becomes the target of a spell or ability "
                     "an opponent controls, counter it unless that player pays {2}.)",
                     "Whenever this creature becomes the target of a spell or ability an opponent "
                     "controls, counter that spell or ability unless its controller pays {2}.",
                     "Whenever you cast a spell, put a +1/+1 counter on target creature.",
                     "Return target creature to its owner's hand. This spell can't be countered."):
            _, score = slot(**spell(text, type_line="Creature"))
            self.assertFalse(score["responses"])
            self.assertNotIn("tax", score["evidence"])
            self.assertEqual(score["interaction"], 0)

    def test_other_stack_methods(self):
        for text, method in [
            ("Return target spell or creature to its owner's hand.", "return"),
            ("Copy target instant or sorcery spell, then return it to its owner's hand.", "return"),
            ("Exile any number of target spells.", "exile"),
            ("The owner of target spell puts it on the top or bottom of their library.", "library"),
            ("Change the target of target spell or ability with a single target.", "redirect"),
            ("End the turn. (Exile all spells and abilities.)", "turn"),
        ]:
            data, score = slot(**spell(text,roleTags={"Interaction":["sample"]}))
            self.assertEqual(score["responses"]["1"]["method"], method)
            self.assertNotIn("counter", score["evidence"])
            self.assertNotIn("spot", score["evidence"])
            self.assertEqual(reserve(data, score)["count"], 1)

    def test_activated_morph_and_variable_cost_are_outside_mana_estimate(self):
        for card in [
            spell("{U}, Sacrifice this creature: Counter target triggered ability.", type_line="Creature"),
            spell("When this creature is turned face up, change the target of target spell.", type_line="Creature"),
            spell("Counter target spell unless its controller pays {X}.", mana_cost="{X}{U}"),
            spell("Counter target spell.", mana_value=0, mana_cost=""),
        ]:
            data, score = slot(**card)
            self.assertIn("1", score["responses"])
            self.assertIsNone(reserve(data, score))

    def test_flash_entrance_can_be_held_in_reserve(self):
        data, score = slot(**spell("Flash\nWhen this creature enters, counter target spell.", type_line="Creature"))
        self.assertEqual(reserve(data, score)["indices"], [1])
        self.assertFalse(response(spell("Flash\n{T}: Counter target spell.", type_line="Creature")).ready)

    def test_answer_face_used_for_weight_and_timing(self):
        front = dict(type_line="Creature", mana_cost="{U}", mana_value=1, oracle_text="Flying")
        back = dict(type_line="Instant", mana_cost="{2}{U}", mana_value=3, oracle_text="Counter target creature spell.")
        for layout in ("adventure", "split", "modal_dfc"):
            data, score = slot(**spell("", type_line="Creature // Instant", mana_value=1,
                                       mana_cost="{U}", layout=layout, faces_json=[front, back]))
            answer = score["responses"]["1"]
            self.assertEqual(answer["face"], 1)
            self.assertAlmostEqual(answer["weight"], sqrt(3/4), places=6)
            self.assertAlmostEqual(score["roleWeights"]["1"], sqrt(3/2), places=6)
            row = reserve(data, score)
            self.assertEqual(row["indices"], [1])
            # One-mana commander plus a three-mana counter.
            self.assertEqual(row["chances"][:2], [0.,0.])
            self.assertGreater(row["chances"][2], 0.)
        self.assertIsNone(response(dict(layout="transform", faces_json=[front, back])))

    def test_two_counter_faces_still_one_slot(self):
        faces = [dict(type_line="Instant", mana_cost=cost, mana_value=mv, oracle_text="Counter target spell.")
                 for cost,mv in (("{3}{U}",4),("{U}{U}",2))]
        data, score = slot(**spell("", layout="split", faces_json=faces))
        self.assertEqual(score["responses"]["1"]["face"], 1)
        self.assertEqual(reserve(data, score)["count"], 1)
        self.assertEqual(score["evidence"]["counter"], ["1"])
