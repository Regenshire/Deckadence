"""Commander mana discounts. Each example uses a synthetic board or deal."""
from itertools import permutations, product
from unittest import TestCase
from unittest.mock import patch

from commander import commander_discounts as cd, discount_lands as drops
from commander import mana_base as mb, mana_lands as ml, local_scoring as score
from test_local_scoring import fixture


def deck():
    s = fixture()
    c = s["cards"]
    c[0].update(card_name="Instructor, the Patient", type_line="Legendary Creature", power="1",
                mana_cost="{1}{U}",mana_value=2, colors=["U"], color_identity_json=["U"],
                text="Instant and sorcery spells you cast cost {1} less to cast.")
    for card in c[1:63]:
        card.update(type_line="Sorcery",mana_value=2,mana_cost="{1}{U}",text="Draw a card.",colors=["U"])
    for card in c[63:]:
        card.update(type_line="Basic Land — Island",mana_cost="",produces=["U"],text="{T}: Add {U}.")
    return s


def evaluate(s):
    cards=s["cards"]
    leaders=[c for c in cards if c["role"]!="main"]
    return cd.estimate(cards,leaders,100-len(leaders))


def land(symbols,entry="open",**kw):
    return ml.Land(ml.mask(symbols),entry,kw.pop("types",()),**kw)


def pay(lands, turns, leader, follow):
    price=mb.cost(leader)
    hands=tuple(tuple(ml.FULL if t>=turn else 0 for turn in turns) for t in range(8))
    active, later=drops.sequence(lands,hands,price,"legendary creature")
    return bool(active), bool(active & later(mb.cost(follow)))


class DiscountLandTests(TestCase):
    def test_grid_agrees_with_exhaustive_distinct_sources(self):
        lands=(ml.mask("U"),ml.mask("UR"),ml.mask("C"),ml.GENERIC)
        check=drops._payer([{m:ml.FULL} for m in lands])
        for n in range(1,5):
            for pips in product((ml.mask("U"),ml.mask("R"),ml.mask("UR"),ml.mask("C")),repeat=n):
                ok=any(all(color & source for color,source in zip(pips,ordering))
                       for ordering in permutations(lands,n))
                self.assertEqual(bool(check((n,pips))),ok,pips)

    def test_tapped_lands_must_have_time_to_untap(self):
        a,b,c=land("R","tapped"),land("U"),land("U","tapped")
        self.assertEqual(pay([a,b,c],[1,2,3],"{U}{R}","{U}{U}"),(True,False))
        self.assertEqual(pay([a,b,c],[1,2,3],"{U}{R}","{R}{U}"),(True,True))
        self.assertEqual(pay([a,b,c],[2,1,3],"{U}{R}","{R}{U}"),(False,False))

    def test_face_selection_is_permanent(self):
        self.assertEqual(pay([land("RU",fixed_choice=True)],[1],"{R}","{U}"),(True,False))
        self.assertEqual(pay([land("RU")],[1],"{R}","{U}"),(True,True))

    def test_legendary_mana_is_restricted(self):
        source=land("C",extra=ml.mask("U"),restrict="legendary")
        self.assertEqual(pay([source],[1],"{U}","{U}"),(True,False))
        self.assertEqual(pay([source],[1],"{U}","{1}"),(True,True))

    def test_land_cannot_move_between_turns_or_pay_twice(self):
        self.assertEqual(pay([land("R"),land("U")],[1,1],"{R}","{U}{U}"),(True,False))
        self.assertEqual(pay([land("R"),land("U")],[1,2],"{R}","{1}{U}"),(True,True))
        self.assertEqual(pay([land("R"),land("U")],[2,2],"{R}","{1}{U}"),(False,False))

    def test_fetch_consumes_one_physical_target(self):
        fetch=land("",search=("island",))
        target=land("U",types=("basic","island"))
        self.assertEqual(pay([fetch,fetch,target],[1,1,7],"{U}{U}","{2}"),(False,False))
        self.assertEqual(pay([fetch,fetch,target,target],[1,1,7,7],"{U}{U}","{2}"),(True,True))
        self.assertEqual(pay([fetch,target],[1,2],"{U}{U}","{2}"),(False,False))

    def test_distinct_coverage_across_deals(self):
        blue, red=land("U"),land("R")
        hands=((0,0),(1,2),(3,3))
        live,after=drops.sequence((blue,red),hands,mb.cost("{U}"),"creature")
        self.assertEqual(live,1)
        self.assertEqual(after(mb.cost("{U}{R}")),3)
        self.assertEqual(after(mb.cost("{U}{U}")),0)


class CommanderDiscountTests(TestCase):
    def test_same_hand_comparison_and_serialization(self):
        s=deck()
        d=evaluate(s)
        self.assertGreater(d["gain"],0)
        self.assertEqual(d["turn"],3)
        self.assertEqual(d["two"],0)
        self.assertEqual(d["gain"],d["twoReduced"])
        self.assertLessEqual(d["twoReduced"],d["active"])
        v=score.evaluate(s)
        self.assertEqual(v["commanderDiscount"],d)
        s["cards"][0]["text"]=""
        clean=score.evaluate(s)
        self.assertGreater(v["speed"],clean["speed"])
        self.assertGreater(v["power"],clean["power"])
        self.assertEqual(v["manaBase"],clean["manaBase"])
        self.assertEqual(v["bracket"],score._bracket(s,v["power"],[],v["bracketPace"])[0])

    def test_colorless_hybrid_and_colored_symbols_survive(self):
        for code in ("{U}","{U/R}","{C}","{2}{U}{R}","{2}{C}{C}"):
            n,pips=mb.cost(code)
            self.assertEqual(cd.reduce_price((n,pips),8),(len(pips),pips))

    def test_ineligible_target_and_additional_payments(self):
        s=deck()
        for text in ("Counter target spell.","As an additional cost to cast this spell, discard a card.",
                     "Cast this spell only if a creature died this turn.","Spree\nChoose one or more."):
            for card in s["cards"][1:63]:
                card["text"]=text
            self.assertIsNone(evaluate(s),text)
        for code in ("{X}{U}","{U}{U}","{2/W}","{1}{U} // {2}{R}"):
            for card in s["cards"][1:63]:
                card.update(mana_cost=code,text="Draw a card.")
            self.assertIsNone(evaluate(s),code)

    def test_self_discounts_only_and_unknown_power(self):
        s=deck()
        c=s["cards"][0]
        for rule in ("This spell costs {2} less to cast for each creature you control.",
                     "Instant spells you cast cost {1} less to cast during your turn.",
                     "The first spell you cast each turn costs {1} less to cast.",
                     "Sorcery spells you cast cost {X} less to cast, where X is your life total.",
                     "Instant and sorcery spells you cast cost {X} less to cast, where X is another creature's power."):
            c["text"]=rule
            self.assertIsNone(evaluate(s),rule)
        c.update(power="*",text="Instant and sorcery spells you cast cost {X} less to cast, where X is Instructor's power.")
        self.assertIsNone(evaluate(s))

    def test_printed_power_and_fixed_reduction_agree(self):
        s=deck()
        fixed=evaluate(s)
        s["cards"][0]["text"]="Instant and sorcery spells you cast cost {X} less to cast, where X is Instructor's power."
        self.assertEqual(fixed,evaluate(s))
        s["cards"][0]["power"]="4"
        self.assertEqual(fixed["gain"],evaluate(s)["gain"])

    def test_cannot_fund_its_own_commander(self):
        s=deck()
        s["cards"][0].update(mana_cost="{R}{U}",text="Spells you cast cost {2} less to cast.")
        self.assertIsNone(evaluate(s))

    def test_partner_order_does_not_stack(self):
        s=deck()
        cards=s["cards"]
        cards[1]=dict(cards[0],role="partner",oracleId="other")
        x=evaluate(s)
        self.assertNotIn("other",x["targets"])
        cards.reverse()
        self.assertEqual(x,evaluate(s))
        cards[-2]["text"]=""
        self.assertEqual(x,evaluate(s))

    def test_discount_cannot_generate_a_second_copy(self):
        s=deck()
        for card in s["cards"][2:63]:
            card["type_line"]="Creature"
        self.assertIsNone(evaluate(s))
        s["cards"][1]["quantity"]=2
        del s["cards"][2]
        self.assertGreater(evaluate(s)["twoReduced"],0)

    def test_restricted_types_and_real_colors(self):
        s=deck()
        c=s["cards"][0]
        for group in ("Artifact","Legendary","Red"):
            c["text"]=group+" spells you cast cost {1} less to cast."
            self.assertIsNone(evaluate(s))
        for group in ("Blue","Noncreature","Sorcery"):
            c["text"]=group+" spells you cast cost {1} less to cast."
            self.assertGreater(evaluate(s)["gain"],0)

    def test_existing_commander_advantage_is_not_counted_again(self):
        s=deck()
        c=s["cards"][0]
        c["text"]+="\nCopy target instant or sorcery spell."
        self.assertIsNone(score.evaluate(s)["commanderDiscount"])

    def test_missing_optional_data_preserves_power_and_reports(self):
        s=deck()
        with patch.object(cd,"estimate",side_effect=KeyError("missing")):
            x=score.evaluate(s)
        self.assertIsNone(x["commanderDiscount"])
        self.assertIsNotNone(x["manaBase"])
        self.assertGreater(x["power"],0)
