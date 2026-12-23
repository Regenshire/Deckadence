"""Direct return, timing and compatible discard are different events."""
from itertools import combinations
from math import comb
from unittest import TestCase

from commander import graveyard_routes as routes, local_scoring as score, score_trial
from test_local_scoring import fixture


RETURN = "Put target creature card from a graveyard onto the battlefield under your control."
TITAN = "Whenever this creature enters or attacks, return target permanent card with mana value 3 or less from your graveyard to the battlefield."
TRADE = ("+2: Discard up to two cards, then draw that many cards.\n"
         "\u22122: Sacrifice an artifact. If you do, return target artifact card from your graveyard to the battlefield.")
ARTIFACTS = ("Each player exiles all artifact cards from their graveyard, then sacrifices all artifacts they control, "
             "then puts all cards they exiled this way onto the battlefield.")


def sample(text=RETURN, kind="creature", cost=1):
    snap = fixture()
    snap["commander"] = "Sample 0"
    snap["cards"][1].update(text=text, mana_cost="{B}", mana_value=cost, type_line="Sorcery",
                            roleTags={"Recursion":["reanimate-"+kind]})
    return snap


def read(deck):
    return score.evaluate(deck)["engines"]["1"]["recovery"]


class RecoveryTests(TestCase):
    def test_rules_and_tags_both_required(self):
        for t in ("Return target creature card from your graveyard to your hand.",
                  "Put target creature card from that player's graveyard onto the battlefield.",
                  "You may cast a creature card from your graveyard.",
                  "Create a token that's a copy of target creature card in your graveyard.",
                  "Return this card from your graveyard to the battlefield.",
                  "Target opponent may put a creature card from a graveyard onto the battlefield.",
                  "Sacrifice a creature. "+RETURN, TRADE):
            self.assertIsNone(routes.detect(t.lower(), frozenset(["reanimate-creature","reanimate-artifact"])),t)
        for tags in ([], ["reanimate-land"], ["reanimate-creature","reanimate-cast"]):
            self.assertIsNone(routes.detect(RETURN.lower(), frozenset(tags)))

    def test_target_count_zone_and_limit(self):
        deck=sample(TITAN,"permanent",6)
        c=deck["cards"]
        c[1]["type_line"]="Creature"
        c[2].update(type_line="Artifact", mana_value=3)
        c[3].update(type_line="Instant", mana_value=2)
        c[4].update(type_line="Creature", mana_value=4)
        r=read(deck)
        self.assertEqual((r["timing"],r["maximum"]),("On entry",3))
        self.assertIn("2",r["targets"])
        self.assertFalse(set(["0","1","3","4","99"]) & set(r["targets"]))
        self.assertIsNone(r["discard"])

    def test_reanimate_is_not_casting_a_creature(self):
        data=sample()
        out=score.evaluate(data)
        self.assertEqual(out["engines"]["1"]["labels"],["Return from graveyard to battlefield"])
        self.assertEqual(out["evidence"]["casting"],["1"])
        self.assertIn("1",out["evidence"]["recur"])
        self.assertEqual(score_trial._summarize(data,out,1)["engine"],out["engines"]["1"])
        self.assertNotIn("1",out["evidence"].get("ramp",()))
        self.assertEqual(read(data)["matches"],61)

    def test_no_matching_permanent_no_early_credit(self):
        data=sample(ARTIFACTS,"artifact",5)
        out=score.evaluate(data)
        self.assertEqual(read(data)["access"],0)
        self.assertNotIn("1",out["evidence"].get("casting",()))
        self.assertIn("1",out["evidence"]["recur"])

    def test_multi_player_exchange_and_commander_setup(self):
        data=sample(ARTIFACTS,"artifact",5)
        data["cards"][0].update(type_line="Legendary Planeswalker",mana_value=4,text=TRADE)
        data["cards"][2].update(type_line="Artifact Creature",mana_value=8)
        data["cards"][3].update(type_line="Artifact",mana_value=2,text="When this artifact enters, draw a card.")
        x=read(data)
        self.assertEqual((x["mass"],x["scope"],x["outlets"]),(True,"each player",["Sample 0"]))
        self.assertGreater(x["discard"],0)
        self.assertLess(x["discard"],x["access"])
        self.assertNotIn("0",score.evaluate(data)["engines"])

    def test_scope_and_chapter_delay(self):
        text="Return all artifact and enchantment cards from all graveyards to the battlefield under their owners' control."
        result=routes.detect(text.lower(),frozenset(["reanimate-artifact"]))
        self.assertEqual(result.scope,"each player")
        self.assertTrue(result.multi)
        data=sample("I \u2014 Draw a card.\nIII \u2014 "+RETURN,cost=5)
        later=read(data)
        self.assertEqual(later["timing"],"Chapter III")
        self.assertGreater(later["access"],0)
        self.assertLess(later["access"],read(sample(cost=5))["access"])
        self.assertEqual(read(sample("At the beginning of your upkeep, "+RETURN,cost=7))["access"],0)

    def test_unknown_activation_does_not_get_casting_cost_alone(self):
        for cond in ("{3}, {T}: ","Whenever you cast a historic spell, ","{2}{B}: Choose one \u2014\n\u2022 "):
            data=sample(cond+RETURN)
            self.assertIsNone(read(data)["access"])
            self.assertNotIn("1",score.evaluate(data)["evidence"].get("casting",()))
        data=sample(RETURN,cost=0)
        data["cards"][1]["mana_cost"]="{X}{B}"
        self.assertIsNone(read(data)["access"])

    def test_front_face_only(self):
        data=sample()
        data["cards"][1]["faces_json"]=[dict(type_line="Creature",mana_cost="{G}",mana_value=1,oracle_text="Haste"),
                                         dict(type_line="Sorcery",mana_cost="{3}{B}",mana_value=4,oracle_text=RETURN)]
        self.assertNotIn("1",score.evaluate(data)["engines"])
        data["cards"][1]["faces_json"].reverse()
        self.assertEqual(read(data)["cost"],4)

    def test_castable_split_half_and_transform(self):
        data=sample()
        c=data["cards"][1]
        c.update(layout="split",faces_json=[
            dict(type_line="Sorcery",mana_cost="{G}",mana_value=1,oracle_text="Draw a card."),
            dict(type_line="Sorcery",face_name="Restore",mana_cost="{3}{B}",mana_value=4,oracle_text=RETURN)])
        r=read(data)
        self.assertEqual((r["face"],r["cost"]),("Restore",4))
        c["layout"]="transform"
        c["text"]="Draw a card.\nReturn target creature card from your graveyard to the battlefield."
        self.assertNotIn("1",score.evaluate(data)["engines"])

    def test_legendary_and_power_limit(self):
        data=sample("Return target legendary creature card with power 2 or less from your graveyard to the battlefield.")
        c=data["cards"]
        for i,power in enumerate(["-1","2","3","*"], start=2):
            c[i].update(type_line="Legendary Creature",power=power)
        c[6].update(type_line="Creature",power="1")
        self.assertEqual(read(data)["targets"],["2","3"])
        c[1]["text"]=c[1]["text"].replace("legendary","nonlegendary")
        self.assertEqual(read(data)["targets"],["6"])

    def test_opponent_gets_it_back(self):
        data=sample("Return target creature card from an opponent's graveyard to the battlefield under their control.")
        self.assertNotIn("1",score.evaluate(data)["engines"])

    def test_multiple_copies_and_lands_on_back(self):
        data=sample()
        cards=data["cards"]
        cards[2].update(quantity=2)
        cards.pop(3)
        cards[3].update(layout="modal_dfc",type_line="Creature // Land",faces_json=[
            dict(type_line="Creature",mana_value=1),dict(type_line="Land",mana_value=0)])
        r=read(data)
        self.assertEqual((r["matches"],len(r["targets"])),(61,60))
        self.assertLessEqual(r["access"],1)

    def test_multiple_functions_use_one_slot(self):
        data=sample(RETURN+"\nCopy target instant or sorcery spell.")
        out=score.evaluate(data)
        self.assertEqual(out["evidence"]["casting"],["1"])
        self.assertEqual(len(out["engines"]["1"]["labels"]),2)
        self.assertEqual(out["engines"]["1"]["weight"],1)

    def test_outlets_require_player_choice(self):
        data=sample()
        c=data["cards"][2]
        c.update(type_line="Sorcery",mana_value=2)
        for t in ("Cycling {1} ({1}, Discard this card: Draw a card.)","Each opponent discards a card.",
                  "Discard a card at random.", "Draw a card, then discard a card at random."):
            c["text"]=t
            self.assertIsNone(read(data)["discard"])
        c["text"]="Draw two cards, then discard two cards."
        self.assertGreater(read(data)["discard"],0)
        self.assertEqual(read(data)["outlets"],["Sample 2"])

    def test_overlapping_outlet_cannot_discard_itself(self):
        data=sample(ARTIFACTS,"artifact",5)
        data["cards"][2].update(type_line="Artifact Creature",mana_value=3,text="When this creature enters, discard a card.")
        self.assertGreater(read(data)["access"],0)
        self.assertEqual(read(data)["discard"],0)
        data["cards"][3]["type_line"]="Artifact"
        self.assertGreater(read(data)["discard"],0)

    def test_both_odds_against_exhaustive_draws(self):
        # 12 remaining cards. 5 lands, 2 targets, 2 outlets. One is both.
        size,turn=12,3
        draws=6+turn
        for cost,leader in ((2,None),(3,None),(3,2),(2,3)):
            hits=ready=total=0
            for hand in combinations(range(size),draws):
                for last in hand:
                    total+=1
                    before=set(hand)-{last}
                    if len(set(hand)&set(range(5)))<cost or not set(hand)&{5,6}:
                        continue
                    hits+=1
                    budget=min(turn-1,len(set(range(5))&before))
                    outlets={x for x,v in ((5,1),(7,2)) if x in before and budget>=v}
                    if leader and budget>=leader:
                        outlets.add(-1)
                    ready+=any(outlets-{x} for x in before&{5,6})
            self.assertEqual(total,draws*comb(size,draws))
            odds=routes._odds(size,5,cost,turn,2,((1,1,1),(2,1,0)),leader)
            self.assertAlmostEqual(odds[0],hits/total)
            self.assertAlmostEqual(odds[1],ready/total)
