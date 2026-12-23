"""Conditional faces and the timing of repeatable Saga effects."""
from copy import deepcopy
from itertools import combinations
from unittest import TestCase

from commander import local_scoring as model, score_faces, score_timing, saga_timing, score_trial
from test_local_scoring import fixture

ATTACK="Whenever the commander attacks, you may remove a lore counter from each of any number of Sagas you control."
FIRST="I \u2014 Exile up to one target creature.\nII \u2014 Draw a card.\nIII \u2014 Return the exiled card."
BLINK=("Whenever this creature attacks, exile up to one other target nonland permanent. "
       "At the beginning of the next end step, return that card to the battlefield under its owner's control.")
COPY=("Whenever this creature or an enchanted creature you control deals combat damage to a player, "
      "you may create a token that's a copy of a nonlegendary enchantment you control.")
HARNESS=("{T}: Add {W}.\n{5}{W}, {T}: Harness this artifact.\n"
         "\u221e \u2014 At the beginning of your end step, exile up to one other target nonland permanent you control, "
         "then return that card to the battlefield under its owner's control.")


def example():
    s=fixture()
    s["commander"]="Example"
    c=s["cards"]
    c[0].update(mana_value=2, mana_cost="{G}{W}",text=ATTACK)
    c[1].update(mana_value=3,type_line="Enchantment \u2014 Saga",text=FIRST)
    c[2].update(mana_value=2,text=BLINK)
    c[3].update(mana_value=3,text=COPY)
    c[4].update(mana_value=2,type_line="Artifact",text=HARNESS)
    return s


def faces(s,front,back,layout="transform",kind="Enchantment \u2014 Saga"):
    c=s["cards"][1]
    c.update(type_line="Creature // "+kind,text=front+"\n"+back,mana_value=2,layout=layout,
             faces_json=[dict(face_name="First",mana_cost="{1}{B}",mana_value=2,oracle_text=front,type_line="Creature",power="2"),
                         dict(face_name="Later",mana_cost="{X}{B}",mana_value=1,oracle_text=back,type_line=kind)])
    return c


class Faces(TestCase):
    def test_payoff_on_the_back_requires_a_transform(self):
        s=example()
        c=faces(s,"{4}{W}{W}, {T}: Exile this creature, then return it to the battlefield transformed.",FIRST)
        c["roleTags"]={"Interaction":["spot-removal"]}
        before=deepcopy(s)
        v=model.evaluate(s)
        self.assertEqual(s,before)
        self.assertNotIn("1",v["evidence"].get("payoff",[]))
        self.assertNotIn("1",v["evidence"].get("spot",[]))
        self.assertNotIn("chapters",score_timing.timeline(s,v))
        self.assertIn("{4}{W}{W}",v["conditionalFaces"]["1"]["condition"])
        self.assertEqual(v["conditionalFaces"]["1"]["axes"],["interaction","winCondition"])
        self.assertEqual(score_trial._summarize(s,v,1)["conditionalFace"]["name"],"Later")

    def test_front_keeps_real_discount_and_transform_is_separate(self):
        s=example()
        c=faces(s,"Legendary creature spells you cast cost {1} less to cast.\n"
                  "At the beginning of combat on your turn, if you control two or more other legendary creatures, you may transform this creature.",
                "Legendary creatures you control get +2/+2.",kind="Artifact")
        c["roleTags"]={"Ramp":["cost-reducer-legendary"]}
        out=model.evaluate(s)
        self.assertIn("1",out["evidence"]["ramp"])
        self.assertNotIn("1",out["evidence"].get("team",[]))
        self.assertIn("two or more",out["conditionalFaces"]["1"]["condition"])

    def test_flashback_gate_and_original_replay(self):
        s=example()
        c=faces(s,"You gain 2 life. If this spell was cast from a graveyard, return it transformed.\nFlashback {3}{G}",
                "I \u2014 Draw a card.\nII \u2014 Add {G}{G}.\nIII \u2014 Creatures you control get +2/+2.")
        c["roleTags"]={"Ramp":["mana-producer"]}
        out=model.evaluate(s)
        self.assertNotIn("1",out["evidence"].get("ramp",[]))
        self.assertIn("1",out["evidence"]["replay"])
        self.assertIn("{3}{G}",out["conditionalFaces"]["1"]["condition"])

    def test_prepared_spell_requires_setup_and_separate_mana(self):
        s=example()
        c=faces(s,"When this creature deals combat damage to a player, it becomes prepared.",
                "Each opponent loses X life. You gain that much life.","prepare","Sorcery")
        c["keywords"]=["Flying","Prepared"]
        out=model.evaluate(s)
        self.assertFalse(out["evidence"].get("payoff"))
        self.assertFalse(out["evidence"].get("life"))
        self.assertIn("combat damage",out["conditionalFaces"]["1"]["condition"])
        self.assertEqual(out["conditionalFaces"]["1"]["cost"],"{X}{B}")
        self.assertNotIn("Flying",score_faces.project([c])[0][0]["keywords"])

    def test_playable_alternate_faces_remain_intact(self):
        for layout in ("split","adventure","modal_dfc"):
            c=faces(example(),"Flying","Counter target spell.",layout,"Instant")
            view,notes=score_faces.project([c])
            self.assertIs(view[0],c)
            self.assertFalse(notes)

    def test_front_keyword_and_power_only(self):
        c=faces(example(),"Flying, vigilance","Trample",kind="Dragon")
        c["keywords"]=["Trample","Flying","Vigilance"]
        c["power"]="7"
        v=score_faces.project([c])[0][0]
        self.assertEqual(v["keywords"],["Flying","Vigilance"])
        self.assertEqual(v["power"],"2")


class SagaTests(TestCase):
    def test_repeat_waits_for_next_counter(self):
        s=example()
        v=model.evaluate(s)
        t=score_timing.timeline(s,v)
        rows={r["kind"]:r for r in t["sections"][0]["rows"]}
        self.assertEqual(rows["repeat"]["chances"],[0.,*rows["rewind"]["chances"][:-1]])
        self.assertEqual(rows["rewind"]["chances"][0],0)
        self.assertGreater(rows["rewind"]["chances"][1],0)
        self.assertEqual(rows["repeatRemoval"]["indices"],[1])
        self.assertIn("Exile",t["chapters"]["1"])

    def test_removal_must_be_the_first_chapter(self):
        s=example()
        c=s["cards"][1]
        for line in ("Draw two cards.","Exile target creature you control.","Choose one at random.",
                     "Create a Treasure token."):
            c["text"]="I \u2014 "+line+"\nII \u2014 Exile target creature."
            self.assertFalse(saga_timing.chapter(c)["removal"])
        c["text"]="I, II \u2014 Destroy target nonland permanent."
        self.assertTrue(saga_timing.chapter(c)["removal"])
        c["text"]="I \u2014 Exile target creature."
        self.assertIsNone(saga_timing.chapter(c))

    def test_independent_effects_have_distinct_costs(self):
        s=example()
        v=model.evaluate(s)
        t=score_timing.timeline(s,v)
        rows={r["kind"]:r for r in t["sagaEngines"]}
        self.assertEqual(set(rows),{"blink","copy","harness"})
        self.assertEqual(rows["harness"]["fee"],6)
        self.assertEqual(rows["harness"]["chances"][:4],[0]*4)
        self.assertGreater(rows["harness"]["chances"][4],0)
        self.assertGreater(rows["blink"]["chances"][1],0)
        self.assertEqual(rows["copy"]["chances"][1],0)
        self.assertEqual(v["evidence"]["sagaEngine"],["2","3","4"])
        for key,r in rows.items():
            info=v["sagaEngines"][str(r["index"])]
            self.assertEqual(info["kind"],key)
            self.assertAlmostEqual(info["chance"],r["chances"][5])
            self.assertAlmostEqual(info["support"],info["chance"]*99/14)
            self.assertNotIn(str(r["index"]),v["evidence"]["payoff"])

    def test_copy_needs_nonlegendary_enchantment(self):
        s=example()
        s["cards"][1]["type_line"]="Legendary Enchantment \u2014 Saga"
        s["cards"][2]["text"]=BLINK.replace("nonland permanent","creature")
        self.assertEqual(model.evaluate(s)["evidence"]["sagaEngine"],["4"])

    def test_x_or_no_saga_removes_backup(self):
        s=example()
        s["cards"][1]["mana_cost"]="{X}{W}"
        self.assertFalse(model.evaluate(s)["sagaEngines"])
        s=example()
        s["cards"][0]["text"]="Whenever this creature attacks, draw a card."
        self.assertFalse(model.evaluate(s)["sagaEngines"])

    def test_pair_against_ordered_draws_with_activation(self):
        # Exhaustively distinguish a final land, a final target and a late enabler.
        land=set(range(4))
        sources={4,5}
        prices={6:1,7:3}
        for turn,cost,fee in ((3,1,0),(3,2,0),(4,2,0),(4,1,3),(4,2,4),(4,3,2)):
            success=total=0
            prior=turn-1-bool(fee)
            for hand in combinations(range(10),2+prior):
                h=set(hand)
                for draw in set(range(10))-h:
                    for final in (set(range(10))-h-{draw} if fee else [None]):
                        total+=1
                        if not sources & h or min(prior,len(h & land))<cost:
                            continue
                        h2=h|{draw}
                        if not any(i in h2 and v<=min(prior+1,len(h2&land)) for i,v in prices.items()):
                            continue
                        success+=min(turn,len((h2|{final})&land))>=fee
            self.assertAlmostEqual(saga_timing.pair(10,4,turn,2,cost,((1,1),(3,1)),fee,opening=2),
                                   success/total,(turn,cost,fee))
