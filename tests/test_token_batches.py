"""Token production is a role, not a promise of damage or an assembled combo."""
from unittest import TestCase

from commander import local_scoring, score_trial
from commander.token_batches import batches
from test_local_scoring import fixture


def events(rules, name="Saga"):
    return batches({"card_name":name,"text":rules})


KNIGHTS = "I, II, III, IV \u2014 Create three 2/2 white Knight creature tokens."
DALEKS = "I, II, III \u2014 Create a 3/3 black Dalek artifact creature token with menace for each lore counter on Saga."
WURMS = ("When this creature dies, create a 3/3 colorless Wurm artifact creature token with deathtouch "
         "and a 3/3 colorless Wurm artifact creature token with lifelink.")


class TokenTests(TestCase):
    def test_repeated_saga_chapters(self):
        self.assertEqual(events(KNIGHTS),("Chapters I, II, III, IV \u00b7 3 \u00d7 2/2 per chapter",))
        self.assertIn("1, then 2, then 3",events(DALEKS)[0])
        self.assertFalse(events(DALEKS,"A Different Saga"))
        self.assertIn("1, then 2, then 3",events(DALEKS.replace("on Saga","on this Saga"))[0])

    def test_distinct_sizes_and_death(self):
        self.assertEqual(events(WURMS),("On death \u00b7 1 \u00d7 3/3 with deathtouch and 1 \u00d7 3/3 with lifelink",))
        self.assertIn("On entry",events("When this creature enters, create four 1/1 Myr artifact creature tokens.")[0])
        self.assertIn("and 1 \u00d7 4/4",events("I \u2014 Create a 1/1 Human creature token with ward {2} and a 4/4 Alien Rhino creature token.")[0])

    def test_one_batch_per_printed_event(self):
        lines=events("I \u2014 Create a 1/1 white Cat creature token.\nIII \u2014 Create a 2/2 green Wolf creature token.")
        self.assertEqual(len(lines),2)
        self.assertIn("Chapter III",lines[1])
        self.assertIn("per opponent",events("II \u2014 For each opponent, you create a 2/2 Robot artifact creature token.")[0])

    def test_unresolved_and_wrong_controller(self):
        for t in ("Create two Treasure tokens.",
                  "Each opponent creates two 2/2 red creature tokens.",
                  "II \u2014 Its controller creates a 3/3 green creature token.",
                  "At the beginning of combat, choose an opponent. That player creates two 2/2 blue creature tokens.",
                  "An opponent faces a choice \u2014 You draw three cards or you create two 3/3 red creature tokens.",
                  "When this creature enters, if it was kicked, create three 2/2 green creature tokens.",
                  "Create X 1/1 white creature tokens.",
                  "Create a 1/1 white creature token for each Food you control.",
                  "Create a 1/1 white creature token and create two Treasure tokens.",
                  "Create a 3/3 red creature token with \"When this token dies, create a 6/6 blue creature token.\"",
                  "Create two 0/4 colorless Wall creature tokens with defender."):
            self.assertEqual(events(t),(),t)

    def test_back_face_and_missing_text(self):
        self.assertFalse(batches({"text":KNIGHTS,"faces_json":[{"oracle_text":"Flying"},{"oracle_text":KNIGHTS}]}))
        self.assertFalse(batches({"text":None}))

    def test_single_slot_even_if_already_a_payoff(self):
        data=fixture()
        data["commander"]="Example"
        data["cards"][0]["text"]="Remove a lore counter from each Saga you control."
        data["cards"][1].update(type_line="Enchantment \u2014 Saga",text=KNIGHTS)
        score=local_scoring.evaluate(data)
        self.assertEqual(score["evidence"]["army"],["1"])
        self.assertEqual(score["evidence"]["payoff"],["1"])
        self.assertEqual(score_trial._summarize(data,score,1)["tokenBatches"],events(KNIGHTS))

    def test_completed_chapters_do_not_imply_an_immediate_payoff(self):
        data=fixture()
        data["cards"][1].update(type_line="Enchantment \u2014 Saga",text=DALEKS,card_name="Saga")
        data["cards"][2].update(type_line="Artifact Creature",text=WURMS)
        score=local_scoring.evaluate(data)
        self.assertEqual(score["evidence"]["army"],["1","2"])
        self.assertFalse(score["evidence"].get("payoff"))
        self.assertEqual(score["payoffAccess"],0)
