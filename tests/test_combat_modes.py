"""Required modes and timing, including alternative payments on the same deal."""
from copy import deepcopy
from itertools import permutations
from unittest import TestCase

from commander import (finish_windows as win, local_scoring as score, mana_base,
                       score_timing, scoring_profile, spell_modes, strategy_support)
from test_finish_windows import card
from test_local_scoring import fixture
from test_mana_base import land, deck, spell


SPREE = ("Spree (Choose one or more additional costs.)\n"
         "+ {2}{R} — Untap all creatures you control. If it's your combat phase, there is an additional combat phase after this phase.\n"
         "+ {2} — Creatures you control get +1/+0 and gain first strike until end of turn.\n"
         "+ {R} — Create a tapped Treasure token.")
ATTACK = "Whenever this creature attacks, untap all other creatures you control. After this phase, there is an additional combat phase."
OPPONENT = ("Cast this spell only during combat on an opponent's turn.\n"
            "Untap all attacking creatures and goad them. After this phase, there is an additional combat phase.")


def prepare(text,code="{R}",value=1):
    data = fixture()
    item = data["cards"][1]
    item.update(text=text,mana_cost=code,mana_value=value,type_line="Instant")
    return data,item


class SpreeTests(TestCase):
    def test_printed_value_and_each_required_payment(self):
        data,item = prepare(SPREE)
        for c in data["cards"]:
            if "Land" in c["type_line"]:
                c["produces"] = ["R"]
        saved = deepcopy(data)
        result = score.evaluate(data)
        test = result["manaBase"]["tests"]["1"]
        self.assertEqual(test["cost"],"{R}{R}")
        self.assertEqual(test["turn"],2)
        self.assertEqual(test["paid"],test["choices"][2]["paid"])
        self.assertEqual([(r["turn"],r["cost"]) for r in test["choices"]],
                         [(4,"{2}{R}{R}"),(3,"{2}{R}"),(2,"{R}{R}")])
        gate = result["finishWindows"]["1"]
        self.assertEqual((gate["kind"],gate["price"]),("spree",4))
        self.assertLess(gate["weight"], result["roleWeights"]["1"])
        self.assertIn("{R} + {2}{R}",gate["rule"])
        self.assertEqual(score_timing._cost(item),2)
        row = score_timing.timeline(data,result)["finishWindows"][0]
        self.assertEqual(row["chances"][:2],[0,0])
        self.assertGreater(row["chances"][2],0)
        self.assertEqual(data,saved)
        self.assertEqual(item["mana_value"],1)

    def test_equal_price_options_form_a_union_without_extra_slots(self):
        choice = spell("flex","{1}","Spree\n+ {G} — Draw a card.\n+ {U} — Scry 1.",kind="Instant")
        lands = (land("G",18),land("U",18))
        result = mana_base.evaluate(deck("{2}",*lands,choice))
        test = result["tests"]["flex"]
        self.assertEqual(result["slots"],2)
        self.assertEqual(test["costOptions"],["{1}{G}","{1}{U}"])
        self.assertGreater(test["paid"],max(row["paid"] for row in test["choices"]))
        self.assertEqual(test["paid"],result["tests"]["commander"]["paid"])
        self.assertEqual(test["paid"],result["paid"])

    def test_unpriced_mode_does_not_leave_a_one_mana_spell(self):
        for text in ("Spree\n+ {X} — Deal X damage.", "Spree\n+ ??? — Draw.", "Spree"):
            item = spell("variable","{W}",text)
            self.assertIsNone(spell_modes.minimum(item))
            self.assertNotIn("variable",mana_base.evaluate(deck("{W}",land("W",36),item))["tests"])
        self.assertEqual(spell_modes.minimum(spell("other","{1}","Draw a card. Go on a spree.")),1)

    def test_no_free_base_or_approval_of_all_colors(self):
        item = spell("blue","{1}{U}","Spree\n+ {2}{G} — Draw two cards.",kind="Sorcery")
        result = mana_base.evaluate(deck("{1}",land("U",36),item))["tests"]["blue"]
        self.assertEqual((result["cost"],result["turn"],result["paid"]),("{3}{U}{G}",5,0))
        self.assertGreater(result["enough"],0)
        self.assertEqual(spell_modes.minimum(dict(item,faces_json=[item,{}])),5)


class CombatWindowTests(TestCase):
    def test_redirect_is_not_an_additional_attack_for_the_caster(self):
        data,item = prepare(OPPONENT,"{2}{W}{R}",4)
        data["cards"][0].update(text="Whenever this creature attacks, suspect target creature. Then goad all suspected creatures.")
        item["roleTags"]={"Protection":["prevent"]}
        result = score.evaluate(data)
        self.assertIn("1",result["evidence"]["protect"])
        self.assertIn("1",result["evidence"]["conditional"])
        self.assertIn("goad",result["commanderSupport"]["1"]["reasons"][0])
        for role in ("turns","payoff"):
            self.assertNotIn("1",result["evidence"].get(role,()))
        self.assertIsNone(win.window(item))
        for when in ("during the declare blockers step on an opponent's turn", "during combat on an opponent’s turn"):
            item["text"]=OPPONENT.replace("during combat on an opponent's turn",when)
            self.assertIsNone(score._closing_plan(item,"",4))
        item["text"]="After this phase, there is an additional combat phase."
        self.assertEqual(score._closing_plan(item,"",4),(4,False))

    def test_haste_and_attack_cost_are_independent(self):
        example = card(ATTACK)
        self.assertEqual(win.window(example)["earliest"],5)
        self.assertEqual(win.window(dict(example,text="Flying, haste\n"+ATTACK))["earliest"],4)
        named = dict(example,card_name="Aria, First Rider",text=ATTACK.replace("this creature","Aria"))
        self.assertTrue(win.window(named)["wait"])
        payment = ATTACK.replace("attacks, untap","attacks, you may pay {5}{R}{R}. If you do, untap")
        gate = win.window(card("Flying, haste\n"+payment,6,"{4}{R}{R}"))
        self.assertEqual((gate["fee"],gate["wait"],gate["earliest"]),(7,False,7))
        self.assertIsNone(win.window(card(payment.replace("{5}","{X}")))["earliest"])
        self.assertEqual(win.window(card("Other creatures have haste.\n"+ATTACK))["earliest"],5)

    def test_distinguish_another_attacker_and_connection(self):
        aura = card("When enchanted creature deals combat damage to a player, sacrifice this Aura. "
                    "After this phase, there is an additional combat phase.",line="Enchantment — Aura")
        gate=win.window(aura)
        self.assertEqual((gate["wait"],gate["condition"],gate["earliest"]),(False,True,4))
        self.assertIn("combat damage",gate["label"])
        trigger = ATTACK.replace("this creature attacks","you attack")
        self.assertTrue(win.window(card(trigger))["condition"])
        self.assertFalse(win.window(card(trigger))["wait"])
        exert = "If this creature hasn't been exerted this turn, you may exert it as it attacks. When you do, there is an additional combat phase."
        self.assertEqual(win.window(card(exert))["earliest"],5)
        self.assertTrue(win.window(card("Whenever this creature attacks, if you control six or more artifacts, creatures you control get +2/+2."))["condition"])

    def test_end_step_and_upkeep_use_different_deadlines(self):
        upkeep = "At the beginning of your upkeep, each opponent loses X life, where X is the number of artifacts you control."
        self.assertEqual(win.window(card(upkeep))["earliest"],5)
        end = win.window(card(upkeep.replace("your upkeep","each end step")))
        self.assertEqual((end["kind"],end["earliest"],end["condition"]),("endStep",4,True))
        landfall = card("Landfall — Whenever a land you control enters, there's an additional combat phase.")
        self.assertIsNone(win.window(landfall)["earliest"])

    def test_delayed_damage_can_trigger_on_entry_and_attack_support_requires_targets(self):
        enter = card("Whenever this creature enters or attacks, exile a card. At the beginning of your next end step, this creature deals 2 damage to each opponent for each card still exiled.")
        self.assertEqual(win.window(enter)["kind"],"endStep")
        self.assertFalse(win.window(enter)["wait"])
        target = card("Choose two target creatures. Untap them. After this main phase, there is an additional combat phase. Only the chosen creatures can attack during that combat phase.")
        self.assertTrue(win.window(target)["condition"])
        self.assertEqual(win.window(target)["kind"],"targets")
        counters = card("Whenever you attack, put a +1/+1 counter on each of up to X target creatures you control.")
        self.assertEqual(win.window(counters)["kind"],"attack")
        self.assertFalse(win.window(counters)["wait"])
        copy = card("Exile target instant or sorcery card from your graveyard. Creatures you control get +X/+0 until end of turn. Whenever a creature you control deals combat damage to a player, copy that card.")
        self.assertEqual(win.window(copy)["kind"],"damage")

    def test_independent_token_generation_preserves_early_pressure(self):
        payment = "{4}{G}{G}: Until end of turn, creatures you control have base power and toughness X/X, where X is the number of cards in your hand."
        item = card("Whenever you draw your second card each turn, create a 2/2 green Cat creature token.\n"+payment,2,"{1}{G}")
        leader = dict(card(""),role="commander",oracleId="commander")
        report={}
        _,groups=scoring_profile.collect([leader,item],[leader],set(),{id(item)},[],0,report=report)
        self.assertIn(1,groups["earlyThreat"])
        self.assertEqual(report["windows"][1]["earliest"],6)

    def test_attack_support_requires_a_repeatable_trigger_and_another_combat(self):
        data,item=prepare("Untap all creatures you control. After this phase, there is an additional combat phase.","{2}{R}",3)
        leader=data["cards"][0]
        leader.update(text="Whenever you attack, draw a card.",mana_cost="{4}",mana_value=4)
        def matches():
            return strategy_support.support(data["cards"],[leader],37,set())[1].get(1,[])
        self.assertIn(strategy_support.REPEAT_ATTACK,matches())
        result=score.evaluate(data)
        section=score_timing.timeline(data,result)["sections"][0]
        row=next(r for r in section["rows"] if r["kind"]=="repeatAttack")
        self.assertEqual(row["chances"][:3],[0,0,0])
        self.assertGreater(row["chances"][3],0)
        leader["text"]+=" This ability triggers only once each turn."
        self.assertNotIn(strategy_support.REPEAT_ATTACK,matches())
        leader["text"]="Whenever this creature attacks, draw a card."
        item["text"]=OPPONENT
        self.assertNotIn(strategy_support.REPEAT_ATTACK,matches())
        item["text"]="Untap all Samurai you control. There is an additional combat phase."
        self.assertNotIn(strategy_support.REPEAT_ATTACK,matches())

    def test_attacking_copies_do_not_count_as_declared_attackers(self):
        for text in ("Myriad", "Create two 1/1 creature tokens tapped and attacking.",
                     "Each opponent creates two 1/1 creature tokens.", "Your opponents create two creature tokens."):
            self.assertFalse(strategy_support._multi_attack(dict(rules=text.lower())))
        self.assertTrue(strategy_support._multi_attack(dict(rules="create a 1/1 red creature token with haste.")))

    def test_extra_combat_chances_match_every_draw_and_cast_order(self):
        deals = set(permutations("LLLLabcx"))
        options = ((3,0,True,1),(2,1,False,1),(1,3,True,1))
        for t in range(2,6):
            for leader in (1,2,3,4):
                def works(deal):
                    budget = {i:min(i,deal[:2+i].count("L")) for i in range(1,t+1)}
                    for card_id,(price,fee,wait,_) in zip("abc",options):
                        for cast in range(1,t+1-int(wait)):
                            if card_id not in deal[:2+cast]:
                                continue
                            for prior in range(1,t):
                                if all(leader*(prior==i)+price*(cast==i)+fee*(i==t)<=budget[i]
                                       for i in {cast,prior,t}):
                                    return True
                    return False
                hits = sum(works(deal) for deal in deals)
                self.assertAlmostEqual(win.extra_attack(8,4,leader,options,t,2),hits/len(deals))
