"""Payment-aware progress on synthetic holdings. No service or commander identities."""
from itertools import permutations
import json
from unittest import TestCase
from unittest.mock import patch

from commander import competitive, finish_pace as pace, local_scoring as scoring
from test_competitive import sample
from test_win_outlets import base, ballista


def report(s):
    x=scoring.evaluate(s)
    assert x["finishPace"] is not None
    return x


def window(s):
    return report(s)["finishPace"]["windows"][-1]


class PaceTests(TestCase):
    def test_speed_and_pressure_are_two_observations(self):
        for reach,speed in ((0,7),(.25,7.5),(.5,8),(1,9)):
            x=pace.assess([],reach,None,{},9,5)
            self.assertEqual(x["speed"],speed)
            self.assertEqual(x["pressure"],5+reach*4)
        self.assertEqual(pace.assess([],0,None,{},5,9)["speed"],5)

    def test_overlapping_ways_to_finish_use_best_coverage(self):
        windows=[dict(progress=.5)]
        x=pace.assess(windows,.4,dict(kind="typedTeam",team=.6),{"x":{"bySeven":.3}},9,5)
        self.assertEqual(x["coverage"],.6)
        self.assertEqual(x["basis"],"Commander pressure")
        self.assertEqual(x["speed"],8.2)
        self.assertEqual(pace.assess([],0,dict(kind="second",hit=1),{},9,5)["coverage"],0)

    def test_distinct_draws_exhaustive_matching(self):
        # Compare parallel matching to exhaustive assignments for every
        # subset of five draws. One flexible search cannot buy two cards.
        roles=({0,1,2},{1,2,3},{2,4},{0,3,4})
        sources=[{j:sum(1<<h for h in range(32) if h&(1<<j)) for j in group} for group in roles]
        expected=0
        for h in range(32):
            seen=[i for i in range(5) if h&(1<<i)]
            if any(all(j in r for j,r in zip(order,roles)) for order in permutations(seen,len(roles))):
                expected|=1<<h
        self.assertEqual(pace._available(sources),expected)
        self.assertEqual(pace._available([{1:7},{1:7}]),0)
        self.assertEqual(pace._available([{1:7,2:3},{1:6}]),2)

    def test_real_draws_share_the_mana_trials(self):
        s=sample()
        v=report(s)
        t=v["finishPace"]
        seen=competitive.evidence(s,v["evidence"],v["responses"])
        self.assertEqual(t["windows"],pace.measure(s,seen,v["evidence"]))
        self.assertEqual([w["turn"] for w in t["windows"]],[5,7])
        self.assertEqual(json.loads(json.dumps(t)),t)
        self.assertEqual(v["speed"],t["speed"])
        self.assertAlmostEqual(sum(num for _,num in v["components"]["speed"]),v["speed"],delta=.006)
        for w in t["windows"]:
            self.assertGreater(w["parts"],0)
            self.assertGreaterEqual(w["parts"],w["response"])
            self.assertGreater(w["response"],0)
            self.assertEqual(w["direct"]+w["search"],w["progress"])
            self.assertLessEqual(w["progress"],w["payable"])

    def test_unpayable_second_card_blocks_resource_credit(self):
        s=sample()
        s["cards"][17].update(mana_cost="{U}",mana_value=1)
        s["cards"][18].update(mana_cost="{R}",mana_value=1)
        v=report(s)
        self.assertGreater(v["competitive"]["colorCoverage"],0)
        self.assertEqual(v["competitive"]["routePayment"],0)
        self.assertEqual(v["competitive"]["fraction"],0)
        self.assertEqual(v["power"],v["basePower"])
        self.assertEqual(window(s)["progress"],0)
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c.update(type_line="Land",produces=["U","R"],text="{T}: Add {U} or {R}.")
        self.assertGreater(window(s)["parts"],0)
        self.assertGreater(report(s)["competitive"]["fraction"],0)

    def test_unrelated_route_cannot_pay_for_selected_one(self):
        w=[dict(payable=.9,routes=[dict(name="a",payable=.2),dict(name="b",payable=.9)])]
        c=dict(routes=["a"],colorCoverage=.8,fraction=.4)
        pace.constrain(c,w)
        self.assertEqual((c["routePayment"],c["fraction"]),(.2,.1))
        c=dict(routes=["b"],colorCoverage=.8,fraction=.4)
        pace.constrain(c,w)
        self.assertEqual(c["fraction"],.4)

    def test_pay_partner_without_drawing_it(self):
        s=sample()
        s["cards"][17].update(role="partner",mana_cost="{G}")
        self.assertEqual(window(s)["progress"],0)
        s["cards"][17]["mana_cost"]="{U}"
        w=window(s)
        self.assertGreater(w["progress"],0)
        self.assertEqual(w["parts"],w["progress"])

    def test_direct_search_and_top_delay(self):
        s=sample()
        c=s["cards"][24]
        c.update(type_line="Sorcery",mana_cost="{U}",mana_value=1)
        plans=[("test",(("17",),("18",)))]
        def test(rule):
            c["text"]=rule
            return pace._measure(s["cards"],plans,{"tutor":["24"]},set())[-1]
        hand=test("Search your library for a card, put it into your hand, then shuffle.")
        top=test("Search your library for a card, then shuffle and put that card on top.")
        wrong=test("Search your library for an enchantment card, put it into your hand, then shuffle.")
        self.assertGreater(hand["search"],top["search"])
        self.assertGreater(top["search"],0)
        self.assertEqual(wrong["search"],0)
        self.assertEqual(wrong["direct"],hand["direct"])
        self.assertGreater(hand["parts"],wrong["parts"])

    def test_activation_and_search_costs(self):
        c=sample()["cards"][23]
        c.update(mana_cost="{X}{G}",mana_value=1,text="Search your library for a creature card with mana value X or less.")
        self.assertEqual(pace._search_price(c,{"mana_value":4})[0],"{4}{G}")
        c.update(text="Transmute {1}{U}{U}")
        self.assertEqual(pace._search_price(c,{}),("{1}{U}{U}","ability",0))
        c.update(text="Sacrifice five Treasures: Search your library for an artifact card and put it onto the battlefield.")
        self.assertFalse(competitive._tutor(c,dict(c,oracleId="other",type_line="Artifact"),False))
        c.update(mana_cost="{1}{B}",text="{1}, {T}, Remove a wish counter from this artifact: Search your library for a card.")
        self.assertEqual(pace._search_price(c,{})[0],"{1}{B}{1}")

    def test_mana_outlets_and_redundancy(self):
        s,c,l=base()
        w=window(s)
        self.assertGreater(w["parts"],0)
        ballista(c[21])
        extra=window(s)
        self.assertGreater(extra["parts"],w["parts"])
        self.assertGreater(extra["progress"],w["progress"])
        c[20]["text"]=c[20]["text"].replace("{2}:","{2}, {T}:")
        self.assertLess(window(s)["parts"],extra["parts"])
        c[21]["text"]=""
        self.assertFalse(report(s)["finishPace"]["windows"])

    def test_same_line_twice_has_identical_masks(self):
        s=sample()
        first=window(s)
        s["combos"]["included"]*=2
        self.assertEqual(window(s),first)
        s["cards"].reverse()
        self.assertEqual(window(s),first)

    def test_loyalty_exchange_requires_spare_draw_and_two_activations(self):
        s=sample()
        cards=s["cards"]
        cards[0].update(type_line="Legendary Planeswalker",loyalty="3",mana_cost="{3}{U}",
            text="+2: Discard up to two cards, then draw that many cards.\n"
                 "−2: Sacrifice an artifact. If you do, return target artifact card from your graveyard to the battlefield.")
        cards[17].update(type_line="Artifact",mana_cost="{6}",mana_value=6)
        def early():
            return report(s)["finishPace"]["windows"][0]
        cards[18].update(type_line="Artifact",mana_cost="{1}")
        self.assertEqual(early()["exchange"],0)
        for c in cards[23:40]:
            c.update(type_line="Artifact",mana_cost="{1}",mana_value=1)
        w=early()
        self.assertGreater(w["exchange"],0)
        self.assertGreater(w["parts"],0)
        self.assertLessEqual(w["exchange"],w["direct"])
        cards[0]["mana_cost"]="{4}{U}"
        self.assertEqual(early()["exchange"],0)
        cards[0]["mana_cost"]="{3}{U}"
        cards[0]["text"]=cards[0]["text"].replace("−2","−6")
        self.assertEqual(early()["exchange"],0)
        cards[0]["text"]=cards[0]["text"].replace("−6","−2")
        cards[18].update(mana_cost="{6}",mana_value=6)
        self.assertEqual(early()["exchange"],0)

    def test_strict_physical_assignment_for_an_answer(self):
        s=sample()
        v=pace._measure(s["cards"],[("pair",(("17",),("18",)))],{},{"17","18"})[-1]
        self.assertGreater(v["parts"],0)
        self.assertEqual(v["response"],0)

    def test_five_treasure_sacrifice_is_not_a_free_tutor(self):
        s=sample()
        s["cards"][17]["type_line"]="Artifact"
        s["cards"][20].update(mana_cost="{1}{U}",mana_value=2,
            text="Sacrifice five Treasures: Search your library for an artifact or Dragon card, put it onto the battlefield, then shuffle.")
        self.assertFalse(competitive._tutor(s["cards"][20],s["cards"][17],True))
        plan=[("artifact",(("17",),))]
        row=pace._measure(s["cards"],plan,{"tutor":["20"]},set())[-1]
        self.assertEqual(row["search"],0)

    def test_command_zone_draw_pressure_needs_both_halves(self):
        s=sample()
        s["combos"]["included"]=[]
        c=s["cards"][0]
        c.update(mana_cost="{3}{U}",mana_value=4,
            text="At the beginning of each player's draw step, that player draws an additional card.\n"
                 "Whenever an opponent draws a card, this creature deals 1 damage to that player.")
        p=report(s)["finishPace"]
        self.assertGreater(p["windows"][-1]["drawDamage"],0)
        self.assertEqual(p["windows"][-1]["progress"],0)
        c["mana_cost"]="{7}"
        self.assertEqual(window(s)["drawDamage"],0)
        c["mana_cost"]="{3}{U}"
        c["text"]=c["text"].splitlines()[1]
        self.assertFalse(report(s)["finishPace"]["windows"])

    def test_distinct_printings_of_one_basic_keep_all_physical_slots(self):
        s=sample()
        land=s["cards"][-1]
        s["cards"][-2].update(oracleId=land["oracleId"],card_name=land["card_name"])
        split=window(s)
        s["cards"].pop(-2)
        land["quantity"]=2
        self.assertEqual(window(s),split)
        self.assertGreater(split["progress"],0)

    def test_tapped_mana_lags_and_missing_tables_fail_softly(self):
        s=sample()
        for k in (17,18):
            s["cards"][k].update(mana_cost="{5}",mana_value=5)
        def earliest():
            return report(s)["finishPace"]["windows"][0]
        self.assertGreater(earliest()["parts"],0)
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c.update(type_line="Land",text="This land enters tapped.\n{T}: Add {U}.")
        self.assertEqual(earliest()["progress"],0)
        with patch.object(pace,"measure",side_effect=KeyError("missing")):
            v=scoring.evaluate(s)
            self.assertIsNone(v["finishPace"])
            self.assertTrue(v["power"] and v["manaBase"])
