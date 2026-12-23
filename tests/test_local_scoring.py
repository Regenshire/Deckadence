"""Regression checks for the opt-in, local Commander scoring provider."""
import copy
from math import comb
from unittest import TestCase

from commander import local_scoring as model


def fixture(size=99):
    def card(i):
        land = i >= 63
        return dict(card_name="Sample "+str(i), oracleId=str(i), role="main", quantity=1,
                    type_line="Basic Land" if land else "Creature", mana_value=0 if land else (i % 6 + 1),
                    mana_cost="" if land else "{1}", roleTags={}, text="", keywords=[])
    cards = [card(i) for i in range(size+1)]
    cards[0]["role"] = "commander"
    return dict(cards=cards, isCommander=True, tagsUpdated="test", construction=[], patterns=[],
                combos=dict(identified=len(cards), included=[], pairs=[], setupPairs=[], opponentPairs=[]),
                guidance=dict(current=dict(over=[]), listed=[], fast=[]))


class LocalScoreTests(TestCase):
    def test_unavailable(self):
        for key in ("tagsUpdated", "combos", "guidance"):
            data = fixture()
            del data[key]
            self.assertIsNone(model.evaluate(data))
        self.assertIsNone(model.evaluate(fixture(98)))
        data = fixture()
        data["cards"][1]["oracleId"] = None
        self.assertIsNone(model.evaluate(data))

    def test_same_rules_with_partners_and_no_report_metadata(self):
        data = fixture()
        data["cards"][1]["role"] = "partner"
        first = model.evaluate(data)
        data.update(name="[05] Imported", bracketOverride=5, providers={"arcmind":{"power":10}})
        second = model.evaluate(data)
        for out in (first, second):
            out.pop("checked")
        self.assertEqual(first,second)
        weighted = (34*first["speed"] + 28*first["consistency"] +
                    19*first["interaction"] + 19*first["winCondition"])/100
        self.assertAlmostEqual(first["weightedScore"], weighted)
        self.assertEqual(first["power"], round(1.13425*weighted - .39538, 2))

    def test_cards_change_the_corresponding_profile(self):
        data = fixture()
        first = model.evaluate(data)
        for tag, key in [("Ramp","speed"),("Card draw","consistency"),("Protection","resilience"),
                         ("Recursion","resilience"),("Board wipes","interaction"),("Interaction","interaction")]:
            change = copy.deepcopy(data)
            change["cards"][6]["roleTags"] = {tag:["test"]}
            out = model.evaluate(change)
            self.assertGreater(out[key],first[key])
            # Check propagation through the current formula without tying
            # the result to any particular earlier power value.
            weighted=sum(out[k]*w for k,w in model.WEIGHTS.items())/100
            self.assertEqual(out["power"],model._power(weighted))

    def test_pair_exclusions_and_bottlenecks(self):
        data = fixture()
        for field in ("conditional","opponentPairs","missing"):
            data["combos"][field] = [dict(ids=["1","2"])]
        self.assertLess(model.evaluate(data)["bracket"],4)
        data["combos"]["pairs"] = [dict(ids=["1","2"])]
        one = model.evaluate(data)
        self.assertEqual(one["bracket"],4)
        data["combos"]["setupPairs"] = [dict(ids=["2","3"])]
        two = model.evaluate(data)
        self.assertEqual(two["winCondition"],one["winCondition"])
        self.assertEqual(len(two["restrictions"]),2)
        data["combos"]["pairs"] = []
        self.assertEqual(model.evaluate(data)["bracket"],4)
        data["patterns"]=[dict(kind="land",index=5,rule="")]
        self.assertEqual(model.evaluate(data)["bracket"],5)

    def test_prior_casts_never_count_as_an_independent_win_or_pair(self):
        data = fixture()
        before = model.evaluate(data)
        line = dict(id="storm", pieces=[dict(oracleId=k, name=k, quantity=1) for k in ("1","2")],
                    prerequisites=["You have cast at least three spells this turn."],
                    results=["Infinite damage"], setupRequirement=dict(kind="priorCasts", count=3))
        data["combos"]["included"] = [line]
        self.assertEqual(model._combos(data), ([], 0))
        after = model.evaluate(data)
        for key in ("power","bracket","winCondition","restrictions"):
            self.assertEqual(before[key], after[key])
        self.assertFalse(after["evidence"]["combo"])

    def test_bracket_explains_the_binding_limit_even_at_low_power(self):
        data=fixture()
        rules=dict(limits=[0,0,3,6,None],fast=[0,0,0,3,None],total=5,fastCount=4,over=[1,2,3,4])
        data["guidance"]["current"]=rules
        b,why=model._bracket(data,5.4,[])
        self.assertEqual(b,5)
        self.assertIn("4 Permanent Fast Mana (limit 3)",why[0])
        self.assertNotIn("Game Changers",why[0])
        rules.update(total=7,fastCount=6)
        self.assertIn("7 Game Changers (limit 6) and 6 Permanent Fast Mana (limit 3)",model._bracket(data,5.4,[])[1][0])
        rules.update(total=4,fastCount=3,over=[1,2,3])
        self.assertEqual(model._bracket(data,5.4,[])[0],4)

    def test_caps_and_multiple_turns(self):
        for high in (2,3,4):
            data=fixture()
            data["guidance"]["current"]["over"]=list(range(1,high+1))
            self.assertEqual(model.evaluate(data)["bracket"],high+1)
        data=fixture()
        data["patterns"]=[dict(kind="turn",index=2,rule="Take an extra turn.")]
        self.assertLess(model.evaluate(data)["bracket"],4)
        data["patterns"].append(dict(kind="turn",index=4,rule="Take an extra turn."))
        self.assertEqual(model.evaluate(data)["bracket"],4)

    def test_payoffs_follow_the_commander_text_and_card_role(self):
        spell = fixture()["cards"][1]
        spell.update(mana_value=2, type_line="Enchantment")
        examples = [
            ("If tokens would be created under your control, create those tokens plus another.",
             "At the beginning of your upkeep, create a 1/1 green creature token."),
            ("Whenever a token you control enters, put a counter on each creature you control.",
             "Whenever you attack, create a Treasure token."),
            ("Put two charge counters on target artifact.",
             "Remove three charge counters from this artifact: Create a 3/3 Golem artifact creature token."),
            ("Draw for each of the opponents you attacked.", "Melee"),
            ("Whenever you cast a noncreature spell with mana value 2 or greater, deal 2 damage to each opponent.",
             "Draw two cards."),
        ]
        for lead, text in examples:
            with self.subTest(text=text):
                spell.update(text=text, type_line="Artifact" if "charge counters" in text else "Enchantment",
                             roleTags={"Card draw": ["test"]} if "Draw" in text else {})
                self.assertIsNone(model._closing_cost(spell, "", 4))
                self.assertEqual(model._closing_cost(spell, lead.lower(), 4), 4)
        spell.update(text="Whenever this creature dies, each opponent loses 1 life.")
        self.assertIsNone(model._closing_cost(spell, "whenever an opponent loses life for the first time", 4))
        spell.update(text="Each opponent loses X life, where X is your devotion to black.")
        self.assertEqual(model._closing_cost(spell, "", 4), 2)

    def test_payoff_access_requires_both_ramp_and_a_payoff(self):
        self.assertEqual(model._pressure_access(99, 37, [8], []), 0)
        self.assertEqual(model._pressure_access(99, 37, [], [1, 2]), 0)
        self.assertEqual(model._pressure_access(99, 37, [9], [1, 2]), 0)
        self.assertAlmostEqual(model._pressure_access(99, 37, [5, 6], []),
                               model._affordable(99, 37, [5, 6], 7))
        # A single eight-drop and a separate two-mana rock must appear with seven lands.
        expected = sum(comb(37, n)*comb(60, 12-n) for n in range(7,13)) / comb(99,14)
        self.assertAlmostEqual(model._pressure_access(99, 37, [8], [2]), expected)

    def test_free_spell_needs_a_legal_hit_and_time_to_attack(self):
        leader = dict(text="Whenever this creature attacks, reveal the top card of your library. "
                           "Cast it without paying its mana cost if its mana value is odd.", mana_value=5)
        def access(cost):
            return model._top_cast(99, 37, [dict(mana_value=cost)], [], [leader])
        self.assertEqual(access(8), 0)
        self.assertGreater(access(7), 0)
        leader["mana_value"] = 7
        self.assertEqual(access(7), 0)
        leader["mana_value"] = 6
        self.assertAlmostEqual(access(7), model.land_drops(99,37,13,6)/99)

    def test_power_boundaries_and_restrictions_are_independent(self):
        data = fixture()
        for power, expected in ((6.59, 2), (6.60, 3), (7.89, 3), (7.90, 3)):
            self.assertEqual(model._bracket(data, power, [])[0], expected)
        rapid = dict(chance=.3,reference=.15,supported=True)
        slow = dict(chance=.05,reference=.15,supported=False)
        self.assertEqual(model._bracket(data, 7.89, [], rapid)[0], 3)
        self.assertEqual(model._bracket(data, 7.90, [], rapid)[0], 4)
        self.assertEqual(model._bracket(data, 8.20, [], slow)[0], 3)
        self.assertEqual(model._bracket(data, 5.7, ["One + Two"], slow)[0], 4)
        data["guidance"]["current"]["over"] = [1,2,3,4]
        self.assertEqual(model._bracket(data, 5.7, [], slow)[0], 5)

    def test_joint_access(self):
        self.assertEqual(model._affordable(99,36,[8],7),0)
        self.assertEqual(model._affordable(99,0,[1],7),0)
        self.assertAlmostEqual(model._affordable(99,36,[0],7),14/99)

class CardQualityTests(TestCase):
    @staticmethod
    def profile(leader, card_text="", **card):
        data = fixture()
        data["cards"][0]["text"] = leader
        data["cards"][1].update({"type_line":"Instant", "text":card_text,
                                 "mana_value":3, "edhrec_rank":9000, **card})
        return model.evaluate(data)

    def test_rank_cutoffs_and_neutral_missing_information(self):
        points = model.profile.rank_points
        self.assertEqual([points(r) for r in (1,100,101,500,501,1500,1501,4000,4001)],
                         [4,4,3,3,2,2,1,1,0])
        for r in (None,0,-1,True,"50"):
            self.assertIsNone(points(r))
        weights = lambda r: self.profile("", mana_value=2, edhrec_rank=r)["roleWeights"]["1"]
        self.assertEqual([weights(r) for r in (8,810,6000,None)], [1.25,1.,.75,1.])
        self.assertEqual(self.profile("",edhrec_rank=None)["rankContext"]["factor"],1.)
        self.assertAlmostEqual(self.profile("")["rankContext"]["factor"],1 - .25/62,places=6)

    def test_missing_rank_does_not_switch_off_the_whole_adjustment(self):
        data = fixture()
        for i,c in enumerate(data["cards"]):
            c["edhrec_rank"] = 100 if i < 8 else 5000
        full = model.evaluate(data)
        del data["cards"][11]["edhrec_rank"]
        partial = model.evaluate(data)
        self.assertAlmostEqual(full["rankContext"]["factor"],.75)
        self.assertLess(full["rankContext"]["factor"],partial["rankContext"]["factor"])
        self.assertLess(partial["rankContext"]["factor"],.76)
        self.assertEqual(model.evaluate(data,use_rank=False)["rankContext"]["factor"],1.)
        self.assertLess(abs(full["power"]-partial["power"]),.05)

    def test_shared_resource_is_stable_across_zones_and_specific_to_the_effect(self):
        data = fixture()
        cards = data["cards"]
        for i, card in enumerate(cards):
            card["edhrec_rank"] = 100 if 3 <= i < 11 else 5000
        cards[0]["text"] = ("Whenever a token you control enters, put a +1/+1 counter "
                            "on each creature you control.")
        cards[1]["text"] = ("If one or more tokens would be created under your control, "
                            "twice that many of those tokens are created instead.")
        for card in cards[15:28]:
            card["text"] = "At the beginning of your upkeep, create a Treasure token."
        original = model.evaluate(data)
        cards[0]["role"], cards[2]["role"] = "main", "commander"
        trial = model.evaluate(data)
        self.assertEqual(trial["rankContext"]["factor"], 1.)
        self.assertEqual(original["rankContext"]["factor"], trial["rankContext"]["factor"])
        self.assertGreater(original["effectiveSupport"], trial["effectiveSupport"])
        self.assertEqual(trial["rankContext"]["shared"],
                         dict(resource="tokens", slots=13, engines=["0", "1"]))
        self.assertIsNone(model.evaluate(data, use_rank=False)["rankContext"]["shared"])
        cards[1]["oracleId"] = cards[0]["oracleId"]
        self.assertEqual(model._shared_engine(cards, 8)[0], 10)
        cards[0]["text"] = cards[1]["text"] = "Whenever a token you control dies, draw a card."
        self.assertEqual(model._shared_engine(cards, 8), (8, None))

    def test_charge_engines_require_matching_support(self):
        cards = fixture()["cards"]
        for card in cards[:2]:
            card["text"] = "{T}: Put a charge counter on target artifact."
        for card in cards[2:14]:
            card["text"] = "At the beginning of your upkeep, create a Treasure token."
        self.assertEqual(model._shared_engine(cards, 9), (9, None))
        for card in cards[2:14]:
            card["text"] = "Whenever this creature attacks, proliferate."
        depth, evidence = model._shared_engine(cards, 9)
        self.assertEqual(depth, 12)
        self.assertEqual(evidence["resource"], "charge counters")
        cards[0]["type_line"] = "Instant"
        self.assertEqual(model._shared_engine(cards, 9)[0], 10.5)

    def test_stack_targets_and_alternatives(self):
        base = self.profile("", "Counter target spell.")
        disallow = self.profile("", "Counter target spell, activated ability, or triggered ability.")
        self.assertGreater(disallow["interaction"],base["interaction"])
        self.assertIn("1",disallow["evidence"]["abilityCounter"])
        self.assertNotIn("abilityCounter",base["evidence"])
        self.assertNotIn("broadCounter",self.profile("", "Counter target noncreature spell.")["evidence"])
        self.assertNotIn("broadCounter",self.profile("", "Counter target spell unless its controller pays {3}.")["evidence"])
        mana = self.profile("", "You may pay 1 life and exile a blue card from your hand rather than pay "
                                "this spell's mana cost. Counter target spell.", mana_value=5)
        self.assertGreater(mana["roleWeights"]["1"],self.profile("", mana_value=5)["roleWeights"]["1"])
        self.assertLess(mana["roleWeights"]["1"],self.profile("", mana_value=0)["roleWeights"]["1"])
        self.assertIn("1",mana["evidence"]["alternative"])
        bounce = self.profile("", "Copy target instant or sorcery spell, then return it to its owner's hand. "
                                  "You may choose new targets for the copy.")
        self.assertIn("1",bounce["evidence"]["stack"])
        self.assertNotIn("counter",bounce["evidence"])

    def test_specialist_depends_on_the_commander(self):
        card = {"type_line":"Enchantment \u2014 Saga","mana_value":3}
        leader = "Whenever this creature attacks, remove a lore counter from each of any number of Sagas you control."
        fit = self.profile(leader, **card)
        other = self.profile("", **card)
        self.assertIn("Saga chapters",fit["commanderSupport"]["1"]["reasons"])
        self.assertGreater(fit["roleWeights"]["1"],other["roleWeights"]["1"])
        self.assertLessEqual(fit["roleWeights"]["1"],self.profile("",edhrec_rank=None,**card)["roleWeights"]["1"])
        self.assertNotIn("1",other["commanderSupport"])
        self.assertEqual(self.profile(leader,edhrec_rank=20,**card)["roleWeights"]["1"],
                         self.profile("",edhrec_rank=20,**card)["roleWeights"]["1"])

    def test_second_spell_restrictions_and_no_double_credit(self):
        leader = "Whenever you cast your second spell each turn, copy that spell if it targets a permanent or player."
        for text in ("Counter target creature spell.","Exile target creature card from a graveyard.",
                     "Counter target spell.","Return target instant card from your graveyard to your hand."):
            self.assertNotIn("1",self.profile(leader,text)["commanderSupport"])
        out=self.profile(leader, "Exile target creature.", mana_value=2)
        match=out["commanderSupport"]["1"]
        self.assertEqual(len(match["reasons"]),2)
        self.assertAlmostEqual(match["access"],self.profile(leader, "Draw a card.",mana_value=2)
                               ["commanderSupport"]["1"]["access"])
        self.assertLessEqual(out["effectiveSupport"],len(out["commanderSupport"]))

    def test_ramp_is_separate_from_the_card_held(self):
        from commander.strategy_support import land_access
        self.assertEqual(land_access(99,36,8,0),0)
        self.assertEqual(land_access(99,36,9,15),0)
        self.assertGreater(land_access(99,36,8,5),0)
        self.assertLess(land_access(99,36,8,5),land_access(99,36,7,0))
        expected=sum(comb(36,i)*comb(62,13-i) for i in range(3,14))/comb(98,13)
        self.assertAlmostEqual(land_access(99,36,3,0),expected)

    def test_types_and_noncreature_cost_restrictions(self):
        text="Whenever another nontoken Dragon you control enters, create a Dragon token."
        self.assertIn("1",self.profile(text,type_line="Creature \u2014 Dragon")["commanderSupport"])
        self.assertNotIn("1",self.profile(text,type_line="Creature \u2014 Drake")["commanderSupport"])
        text="Whenever you cast a noncreature spell with mana value 3 or greater, draw a card."
        self.assertNotIn("1",self.profile(text,mana_value=2)["commanderSupport"])
        self.assertIn("1",self.profile(text,mana_value=3)["commanderSupport"])

    def test_support_does_not_use_provider_scores_or_card_names(self):
        data=fixture()
        data["cards"][0]["text"]="Whenever you cast an artifact spell, draw a card."
        data["cards"][1].update(type_line="Artifact", edhrec_rank=8000)
        first=model.evaluate(data)
        data["providers"]={"arcmind":{"power":1},"edh":{"bracket":5}}
        for c in data["cards"]:
            c["card_name"]="Other"
        data["cards"].reverse()
        second=model.evaluate(data)
        for key in (*model.WEIGHTS,"resilience","power","bracket","commanderSupport","roleWeights"):
            self.assertEqual(first[key],second[key])
        for key,terms in first["components"].items():
            self.assertAlmostEqual(sum(n for _,n in terms),first[key],delta=.0051)
        self.assertAlmostEqual(model.chance(99,8,11),1-comb(91,11)/comb(99,11))
