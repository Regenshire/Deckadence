"""Independent synthetic fixtures for the live competitive scoring route."""
import copy
import json
from unittest import TestCase
from unittest.mock import patch

from commander import competitive, local_scoring
from test_local_scoring import fixture


def sample():
    s=fixture()
    # Early access is scored only to the extent that the mana can pay
    # the spell symbols. Supply the generic fixture's untyped lands.
    for c in s["cards"]:
        if "Land" in c["type_line"]:
            c.update(type_line="Basic Land — Island",produces=["U"],text="{T}: Add {U}.")
    s['guidance']['fast']=list(range(1,9))
    for c in s['cards'][9:17]:
        c.update(type_line='Instant',mana_cost='{U}',mana_value=1,text='Counter target spell.')
    s['combos']['included']=[dict(id='example',pieces=[dict(oracleId=str(j),quantity=1)
                       for j in (17,18)],results=['Win the game'],prerequisites=[])]
    return s


class CompetitiveTests(TestCase):
    def test_integrated_and_serializable(self):
        s=sample()
        v=local_scoring.evaluate(s)
        self.assertGreater(v['power'],v['basePower'])
        detail=v['competitive']
        self.assertEqual(detail['power'],v['power'])
        self.assertAlmostEqual(detail['delta'],v['power']-v['basePower'])
        self.assertEqual(detail['routes'],['Direct finish'])
        self.assertEqual(detail['pieces'],['17','18'])
        self.assertGreater(detail['probability'],0)
        self.assertEqual(v['bracket'],local_scoring._bracket(s,v['power'],[],v["bracketPace"])[0])
        self.assertEqual(json.loads(json.dumps(v))['competitive'],detail)

    def test_optional_entry_payment_matches_open_land_in_both_terms(self):
        s=sample()
        open_land=local_scoring.evaluate(s)
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c["text"]="As this land enters, you may pay 2 life. If you don't, it enters tapped.\n{T}: Add {U}."
        optional=local_scoring.evaluate(s)
        for key in ("speed","consistency","power"):
            self.assertEqual(open_land[key],optional[key])
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c["text"]="This land enters tapped.\n{T}, Pay 2 life: Add {U}."
        tapped=local_scoring.evaluate(s)
        self.assertLess(tapped["speed"],optional["speed"])
        self.assertLess(tapped["consistency"],optional["consistency"])

    def test_mana_symbols_change_credit_without_changing_what_was_drawn(self):
        s=sample()
        for c in s["cards"]:
            if "Land" not in c["type_line"]:
                c.update(mana_value=1,mana_cost="{U}")
        blue=local_scoring.evaluate(s)
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c.update(type_line="Basic Land",text="{T}: Add {C}.",produces=["C"])
        wastes=local_scoring.evaluate(s)
        for key in ("probability","acceleration","responses","access"):
            self.assertEqual(blue["competitive"][key],wastes["competitive"][key])
        self.assertEqual(blue["competitive"]["colorCoverage"],1)
        self.assertEqual(wastes["competitive"]["colorCoverage"],0)
        self.assertEqual(wastes["power"],wastes["basePower"])
        self.assertLess(wastes["speed"],blue["speed"])
        self.assertLess(wastes["consistency"],blue["consistency"])
        self.assertLess(wastes["power"],blue["power"])

    def test_no_actual_mana_cannot_raise_power(self):
        s=sample()
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c.update(type_line="Land",produces=[],text="")
        report=local_scoring.evaluate(s)
        self.assertEqual(report["manaBase"]["enough"],0)
        self.assertEqual(report["competitive"]["fraction"],0)
        self.assertEqual(report["basePower"],report["power"])

    def test_measure_progress_cards_and_fall_back_if_no_payment_test(self):
        s=sample()
        v=local_scoring.evaluate(s)
        def adjust(tests):
            return competitive.adjustment(s,v["evidence"],v["responses"],
                                          color_coverage=.7,payment_tests=tests)
        tests={"17":dict(enough=.5,paid=.5),"18":dict(enough=1.,paid=.25),
               "19":dict(enough=1.,paid=1.)}
        x=adjust(tests)
        self.assertEqual(x["colorCards"],["17","18"])
        self.assertEqual(x["colorCoverage"],.5)
        tests["19"]["paid"]=0.
        self.assertEqual(adjust(tests),x)
        self.assertEqual(adjust({})["colorCoverage"],.7)
        self.assertEqual(adjust({"17":dict(enough=0.,paid=0.)})["colorCards"],[])

    def test_colorless_deck_uses_colorless_mana_normally(self):
        s=sample()
        for c in s["cards"]:
            if "Land" in c["type_line"]:
                c.update(type_line="Basic Land",text="{T}: Add {C}.",produces=["C"])
            else:
                c.update(mana_cost="{C}",mana_value=1)
        result=local_scoring.evaluate(s)
        self.assertEqual(result["manaBase"]["colors"],1)
        self.assertGreater(result["competitive"]["fraction"],0)

    def test_no_role_no_adjustment(self):
        for group in ['fast','answers','extra spells','opponent','wrong zone']:
            s=sample()
            line=s['combos']['included'][0]
            if group=='fast':
                s['guidance']['fast']=[]
            elif group=='answers':
                for c in s['cards'][9:17]:
                    c.update(text='')
            elif group=='extra spells':
                line['setupRequirement']=dict(kind='spells',count=3)
            elif group=='opponent':
                line['pairType']='opponent'
            else:
                line['wrongZone']=True
            v=local_scoring.evaluate(s)
            self.assertIsNone(v['competitive'],group)
            self.assertEqual(v['basePower'],v['power'],group)

    def test_no_deck_name_or_provider_bonus(self):
        s=sample()
        v=local_scoring.evaluate(s)
        changed=copy.deepcopy(s)
        changed.update(name='Deck',providers={'arcmind':{'power':1}},bracketOverride=2)
        changed['combos']['included']*=3
        self.assertEqual(v['competitive'],local_scoring.evaluate(changed)['competitive'])

    def test_optional_fallback_keeps_underlying_result(self):
        s=sample()
        before=local_scoring.evaluate(s)
        with patch.object(competitive,'adjustment',side_effect=KeyError("Missing catalog field")):
            result=local_scoring.evaluate(s)
        self.assertIsNone(result['competitive'])
        self.assertEqual(result['power'],before['basePower'])
        self.assertEqual(result['manaBase'],before['manaBase'])

    def test_access_cannot_reuse_single_slot(self):
        rows=[dict(oracleId=k,quantity=1) for k in range(10)]
        self.assertEqual(competitive.opportunity(rows,{0},{0},{1}),0)
        self.assertEqual(competitive.opportunity(rows,{0},{0,2},{1}),1)
