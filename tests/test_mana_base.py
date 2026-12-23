"""Mana base tests use synthetic costs, independent payments and draw counts."""
from itertools import product, permutations
from math import comb
from unittest import TestCase

from commander import mana_base as m


def land(colors, n=1, text="", kind="Land"):
    return dict(role="main",quantity=n,type_line=kind,produces=list(colors),text=text,
                mana_cost="",oracleId=colors+str(n)+text)


def spell(key, code, text="", colors="", kind="Artifact", main=True):
    return dict(role="main" if main else "commander",quantity=1,oracleId=key,
                mana_cost=code,mana_value=(m.cost(code) or (0,))[0],
                text=text,produces=list(colors),type_line=kind,color_identity_json=["U","W"])


def deck(code, *cards, leader="Legendary Creature"):
    return [spell("commander",code,kind=leader,main=False),*cards,
            dict(spell("filler",""),quantity=99-sum(x["quantity"] for x in cards))]


def pay_cost(code,*cards,leader="Legendary Creature"):
    return m.evaluate(deck(code,*cards,leader=leader))["tests"]["commander"]


class ManaBaseTests(TestCase):
    def test_exact_symbol_matching_including_hybrid_and_colorless(self):
        options = [m.mask(s) for s in ("U","R","C","UR","W","WU")]
        for code in ("{U}{U}","{W}{U}","{1}{U/R}{U}","{C}{U/W}{U/R}","{3}"):
            price=m.cost(code)
            for pool in product(options,repeat=price[0]):
                possible=any(all(a & b for a,b in zip(order,price[1])) for order in permutations(pool))
                self.assertEqual(possible,all(sum(bool(a & u) for a in pool)>=k
                                              for u,k in m.requirements(price)),(code,pool))

    def test_fixed_cost_front_and_skip_special(self):
        for code in ("","{X}{U}","{2/W}","{S}","{W/P}","???"):
            self.assertIsNone(m.cost(code))
        self.assertIsNone(m.evaluate(deck("{9}",land("U",32))))
        self.assertIsNone(m.evaluate([land("W")]))
        self.assertEqual(m.cost("{2}{W/U}{W}")[0],4)

    def test_one_dual_cannot_pay_two_pips(self):
        result=pay_cost("{U}{W}",land("WU"),land("C",38))
        self.assertGreater(result["enough"],.8)
        self.assertEqual(result["paid"],0)
        self.assertEqual(pay_cost("{C}",land("WU",37))["paid"],0)
        self.assertGreater(pay_cost("{U/W}",land("W",37))["paid"],.9)

    def test_life_on_entry_can_make_land_available_immediately(self):
        fee = "As this land enters, you may pay 2 life. If you don't, it enters tapped."
        source = land("UW",36,fee,"Land — Plains Island")
        estimate = m.evaluate(deck("{W}",source))
        self.assertEqual(estimate["tests"]["commander"]["paid"],pay_cost("{W}",land("UW",36))["paid"])
        self.assertIn("2 life",estimate["landModes"][source["oracleId"]]["note"])

    def test_pay_to_tap_is_different_from_pay_to_enter(self):
        tap = "This land enters tapped.\n{T}, Pay 2 life: Add {U}."
        self.assertEqual(pay_cost("{U}",land("U",36,tap))["paid"],0)
        self.assertEqual(m.mana_lands.entry_life(tap.lower()),0)
        self.assertEqual(m.mana_lands.entry_life("you may pay 3 life. if you don’t, it enters tapped."),3)

    def test_tapped_land_must_have_an_earlier_drop(self):
        tapped=land("W",36,"This land enters tapped.")
        self.assertEqual(pay_cost("{W}",tapped)["paid"],0)
        self.assertEqual(pay_cost("{W}{W}",tapped)["paid"],0)
        self.assertEqual(pay_cost("{W}{W}",tapped,land("C",20))["paid"],0)
        self.assertGreater(pay_cost("{W}{W}",tapped,land("W",20))["paid"],.8)

    def test_filters_need_a_compatible_second_source(self):
        filter_land=land("URC",20,"{T}: Add {C}.\n{U/R}, {T}: Add {U}{U}, {U}{R}, or {R}{R}.")
        self.assertEqual(pay_cost("{U}",filter_land)["paid"],0)
        self.assertEqual(pay_cost("{U}{U}",filter_land,land("C",20))["paid"],0)
        self.assertGreater(pay_cost("{U}{U}",filter_land,land("R",20))["paid"],.5)
        conversion=land("WU",20,"{1}, {T}: Add {W}{U}.")
        self.assertEqual(pay_cost("{U}{U}",conversion,land("C",20))["paid"],0)
        self.assertGreater(pay_cost("{W}{U}",conversion,land("C",20))["paid"],.5)

    def test_rock_needs_setup_and_cannot_pay_for_itself(self):
        rock=spell("rock","{2}","{T}: Add one mana of any color.","WUBRG")
        self.assertEqual(pay_cost("{1}{U}",land("W",37),rock)["paid"],0)
        result=pay_cost("{2}{U}",land("W",37),rock)
        self.assertEqual(result["lands"],0)
        self.assertGreater(result["paid"],0)
        self.assertEqual(pay_cost("{2}{U}",dict(rock,mana_cost="{U}",mana_value=1),land("W",37))["paid"],0)

    def test_legendary_requirement(self):
        elf=spell("elf","{W}","{T}: Add {C}.\n{T}: Add one mana of any color. Spend this mana only to cast a legendary spell, and that spell can't be countered.","WUBRGC","Creature")
        self.assertGreater(pay_cost("{1}{U}",land("W",36),elf)["paid"],0)
        self.assertEqual(pay_cost("{1}{U}",land("W",36),elf,leader="Creature")["paid"],0)

    def test_fetch_checks_for_real_targets(self):
        fetch=land("",20,"{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.")
        self.assertEqual(pay_cost("{1}{U}",fetch,land("W",30))["paid"],0)
        self.assertGreater(pay_cost("{1}{U}",fetch,land("U",20,kind="Basic Land Island"))["paid"],.8)

    def test_land_only_matches_hypergeometric_with_free_redraw(self):
        result=pay_cost("{2}{U}",land("U",36))
        def exactly(n,k,s,w):
            return comb(k,w)*comb(n-k,s-w)/comb(n,s)
        redraw=sum(exactly(99,36,7,l) for l in (0,1,6,7))
        second=sum(exactly(99,36,10,l) for l in range(3,11))
        first=sum(exactly(99,36,7,l)*sum(exactly(92,36-l,3,d) for d in range(4) if l+d>=3)
                  for l in range(2,6))
        self.assertAlmostEqual(result["paid"],first+redraw*second,delta=.025)

    def test_activation_and_multiple_outputs(self):
        signet=spell("rock","{2}","{1}, {T}: Add {W}{U}.","WU")
        self.assertGreater(pay_cost("{1}{W}{U}",land("C",36),signet)["paid"],0)
        self.assertEqual(pay_cost("{1}{U}{U}",land("C",36),signet)["paid"],0)
        ring=spell("ring","{1}","{T}: Add {C}{C}.","C")
        self.assertGreater(pay_cost("{C}{C}",land("W",36),ring)["paid"],0)

    def test_order_independent_and_curve_sensitive(self):
        cards=deck("{W}{U}",land("W",17),land("U",18),spell("a","{U}"))
        result=m.evaluate(cards)
        self.assertEqual(result,m.evaluate(cards[::-1]))
        self.assertGreater(result["rating"],m.evaluate([*cards[:3],spell("a","{6}{U}"),cards[-1]])["rating"])
        self.assertGreater(result["rating"],m.evaluate([cards[0],land("C",17),*cards[2:]])["rating"])


class LandModeTests(TestCase):
    def test_search_matching_against_all_available_target_subsets(self):
        from commander.mana_lands import _fetch_count
        # Compare all 256 combinations of four drawn search cards and four
        # remaining land targets with an exhaustive assignment of choices.
        choices = [(0,1,2),(1,),(2,3),(1,2)]
        rows,seen = [],[]
        for j,group in enumerate(choices):
            yes = sum(1<<k for k in range(256) if k & (1<<j))
            rows.append((yes,frozenset(group)))
            seen.append(sum(1<<k for k in range(256) if k & (16<<j)))
        actual = _fetch_count(rows,seen,4)
        for k in range(256):
            options = [[None]+[i for i in g if not k & (16<<i)] if k & (1<<j) else [None]
                       for j,g in enumerate(choices)]
            desired = max(len(set(x)-{None}) for x in product(*options))
            self.assertEqual(sum(v>>k & 1 for v in actual),desired,k)

    def test_search_never_duplicates_a_drawn_or_fetched_island(self):
        fetch = land("",20,"{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.")
        island = land("U",kind="Basic Land Island")
        sources = [fetch,island,land("R",20)]
        self.assertEqual(pay_cost("{U}{U}",*sources)["paid"],0)
        self.assertEqual(pay_cost("{1}{U}{U}",*sources)["paid"],0)
        self.assertGreater(pay_cost("{1}{U}{U}",*sources, island)["paid"],.1)

    def test_library_ramp_and_fetches_compete_for_the_same_targets(self):
        ramp = spell("grow","{1}{G}","Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.",kind="Sorcery")
        fetch = land("",7,"{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.")
        sources = [land("U",kind="Basic Land Island"),land("G",26),fetch,ramp]
        self.assertEqual(pay_cost("{1}{U}{U}",*sources)["paid"],0)
        self.assertGreater(pay_cost("{1}{U}{U}",*sources,land("U",kind="Basic Land Island"))["paid"],0)

    def test_sacrifice_on_entry_finds_basic_types_only(self):
        hideout=land("",18,"When this land enters, sacrifice it. When you do, search your library for a basic Forest, Plains, or Island card, put it onto the battlefield tapped, then shuffle.")
        cards=deck("{1}{U}",hideout,land("R",11,kind="Basic Land Mountain"),
                   land("U",8,kind="Land Island"),land("W",3,kind="Basic Land Plains"))
        result=m.evaluate(cards)
        self.assertIn("3 eligible lands",result["landModes"][hideout["oracleId"]]["note"])
        self.assertEqual(pay_cost("{U}",hideout,land("U",kind="Basic Land Island"))["paid"],
                         pay_cost("{U}",land("",18),land("U",kind="Basic Land Island"))["paid"])

    def test_last_drop_needs_an_enabling_land_before_it(self):
        check = land("U",16,"This land enters tapped unless you control a Plains or an Island.\n{T}: Add {U}.")
        plain = land("W",18,"This land enters tapped.","Land Plains")
        self.assertEqual(pay_cost("{W}{U}",check,dict(plain,type_line="Land"))["paid"],0)
        self.assertGreater(pay_cost("{W}{U}",check,plain)["paid"],.55)
        self.assertEqual(pay_cost("{U}",check,plain)["paid"],0)

    def test_control_unlock_keeps_the_base_mode(self):
        verge = land("UW",30,"{T}: Add {W}.\n{T}: Add {U}. Activate only if you control a Plains or an Island.")
        self.assertGreater(pay_cost("{W}",verge)["paid"],.9)
        self.assertEqual(pay_cost("{U}",verge)["paid"],0)
        self.assertEqual(pay_cost("{1}{U}",verge,land("C",10))["paid"],0)
        self.assertGreater(pay_cost("{1}{U}",verge,land("W",10,kind="Basic Land Plains"))["paid"],.5)

    def test_reveal_fast_slow_and_basic_gates(self):
        reveal=land("U",22,"As this land enters, you may reveal a Forest or Island card from your hand. If you don't, this land enters tapped.")
        self.assertEqual(pay_cost("{U}",reveal)["paid"],0)
        self.assertGreater(pay_cost("{U}",reveal,land("G",16,kind="Land Forest"))["paid"],.5)
        fast=land("W",42,"This land enters tapped unless you control two or fewer other lands.")
        slow=land("W",42,"This land enters tapped unless you control two or more other lands.")
        self.assertGreater(pay_cost("{2}{W}",fast)["paid"],.7)
        self.assertEqual(pay_cost("{3}{W}",fast)["paid"],0)
        self.assertEqual(pay_cost("{1}{W}",slow)["paid"],0)
        self.assertGreater(pay_cost("{2}{W}",slow)["paid"],.7)
        gate=dict(slow,text="This land enters tapped unless you control two or more basic lands.")
        self.assertEqual(pay_cost("{2}{W}",gate)["paid"],0)
        self.assertGreater(pay_cost("{2}{W}",gate,land("G",20,kind="Basic Land Forest"))["paid"],.5)

    def test_tribal_and_legendary_lands_preserve_colorless(self):
        typed=land("CWUBRG",34,"{T}: Add {C}.\n{T}: Add one mana of any color. Spend this mana only to cast a Dragon creature spell.")
        self.assertGreater(pay_cost("{U}",typed,leader="Creature Dragon")["paid"],.9)
        self.assertEqual(pay_cost("{U}",typed,leader="Creature Wizard")["paid"],0)
        self.assertEqual(pay_cost("{U}",typed,leader="Kindred Instant Dragon")["paid"],0)
        self.assertGreater(pay_cost("{C}",typed,leader="Artifact")["paid"],.9)
        plaza=dict(typed,text=typed['text'].replace("Dragon creature","legendary"))
        self.assertEqual(pay_cost("{W}",plaza,leader="Creature")["paid"],0)
        self.assertGreater(pay_cost("{W}",plaza,leader="Legendary Artifact")["paid"],.9)

    def test_bounce_cannot_supply_turn_two_or_return_itself(self):
        bounce=land("WU",24,"This land enters tapped.\nWhen this land enters, return a land you control to its owner's hand.\n{T}: Add {W}{U}.")
        self.assertEqual(pay_cost("{1}{U}",bounce,land("C",19))["paid"],0)
        self.assertEqual(pay_cost("{2}{U}",bounce)["paid"],0)
        self.assertGreater(pay_cost("{2}{U}",bounce,land("C",19))["paid"],0)

    def test_rock_and_follow_up_must_fit_the_same_land_drops(self):
        rock=spell("generator","{G}{G}","{T}: Add {R}.","R")
        self.assertEqual(pay_cost("{U}{U}{R}",rock,land("G",20),land("U",20))["paid"],0)
        self.assertGreater(pay_cost("{U}{U}{R}",rock,land("G",15),land("U",10),land("UG",15))["paid"],0)

    def test_modal_land_cannot_change_faces_after_a_cast(self):
        from commander.mana_lands import Land, supply
        green,blue = m.mask("G"),m.mask("U")
        pathway=Land(green|blue,"open",(),fixed_choice=True)
        hands=((1,),(1,),(1,))
        _,_,either=supply((pathway,),hands)
        _,_,dual=supply((pathway._replace(fixed_choice=False),),hands)
        self.assertFalse(either(2,green,1,blue,1,0,0))
        self.assertTrue(dual(2,green,1,blue,1,0,0))

    def test_flexible_output_with_a_fee_is_not_free(self):
        filtered=land("CWUBRG",35,"{T}: Add {C}.\n{1}, {T}: Add one mana of any color.")
        self.assertGreater(pay_cost("{C}",filtered)["paid"],.9)
        self.assertEqual(pay_cost("{W}",filtered)["paid"],0)
