"""Card-level swaps, conditional mana payments and color-pressure controls."""
from unittest import TestCase
from unittest.mock import patch

from commander import competitive, land_quality as q, mana_base as m
from test_mana_base import deck, land, spell
from test_board_mana import forced

TOMB = "{T}: Add {C}{C}. This land deals 2 damage to you."
SHOP = "{T}: Add {C}{C}{C}. Spend this mana only to cast artifact spells."
SANCTUM = "{T}: Add {W} for each enchantment you control."
SHOCK = "As this land enters, you may pay 2 life. If you don't, it enters tapped."
FETCH = "{T}, Pay 1 life, Sacrifice this land: Search your library for a Plains or Island card, put it onto the battlefield, then shuffle."


def quality(cards):
    return m.evaluate(cards)["quality"]


def dual(rule=""):
    return land("WU",1,rule,"Land — Plains Island")


class FastLandTests(TestCase):
    def test_two_colorless_mana_are_one_drop_and_one_permanent(self):
        source=land("C",1,TOMB)
        for price,other,want in [("{2}",[],1),("{C}{C}",[],1),("{3}",[],0),
                                 ("{1}{U}",[],0),("{2}{U}",[land("U")],1)]:
            row=forced(deck(price,source,*other))["commander"]
            self.assertEqual(row["paid"],want)
            self.assertLessEqual(row["paid"],row["enough"])
        # A sacrifice or life activation is not a repeatable Tomb tap.
        self.assertFalse(forced(deck("{2}",land("C",1,TOMB.replace("{T}:","{T}, Sacrifice this land:"))))["commander"]["paid"])

    def test_workshop_never_pays_for_a_nonartifact(self):
        source=land("C",1,SHOP)
        for price,kind,want in [("{3}","Artifact",1),("{3}","Artifact Creature",1),
                                ("{1}","Creature",0),("{C}","Sorcery",0),("{4}","Artifact",0),
                                ("{2}{U}","Artifact",0)]:
            self.assertEqual(forced(deck(price,source,leader=kind))["commander"]["paid"],want)
        self.assertTrue(forced(deck("{3}{U}",source,land("U"),leader="Artifact"))["commander"]["paid"])

    def test_workshop_can_pay_early_rock_but_cannot_pay_its_activation(self):
        source=land("C",1,SHOP)
        rock=spell("rock","{2}","{T}: Add {U}.","U")
        self.assertTrue(forced(deck("{U}{W}",source,rock,land("W")))["commander"]["paid"])
        rock["type_line"]="Creature"
        self.assertFalse(forced(deck("{U}{W}",source,rock,land("W")))["commander"]["paid"])

    def test_sanctum_checks_earlier_permanents(self):
        source=land("W",1,SANCTUM)
        a=spell("a","{0}",kind="Enchantment")
        b=spell("b","{0}",kind="Enchantment Creature")
        for other,want in [([],0),([a],0),([a,b],1),([a,dict(b,type_line="Creature")],0),
                           ([a,spell("b","{W}",kind="Enchantment")],0)]:
            self.assertEqual(forced(deck("{W}{W}",source,*other))["commander"]["paid"],want)
        self.assertFalse(forced(deck("{W}",source,leader="Enchantment Creature"))["commander"]["paid"])
        self.assertFalse(forced(deck("{W}{W}",source,a,b),{"b":3})["commander"]["paid"])

    def test_sanctum_cannot_reuse_a_response_or_piece_as_the_second_enchantment(self):
        cards=deck("{1}",land("W",1,SANCTUM),spell("a","{1}",kind="Enchantment"),
                   spell("b","{2}",kind="Enchantment"),spell("c","{1}"),spell("d","{1}"))[1:-1]
        source={cards[0]["oracleId"]}
        self.assertEqual(competitive.opportunity(cards,source,{"b"},{"c"},5),0)
        self.assertEqual(competitive.opportunity(cards,source,{"d"},{"c"},5),1)

    def test_land_only_acceleration_pays_symbols_by_the_previous_turn(self):
        tomb,shop,holy = land("C",1,TOMB), land("C",1,SHOP), land("W",1,SANCTUM)
        self.assertTrue(forced(deck("{2}",tomb))["commander"]["earlyLand"])
        self.assertFalse(forced(deck("{1}{U}",tomb,land("U")))["commander"]["earlyLand"])
        self.assertTrue(forced(deck("{2}{U}",tomb,land("U")))["commander"]["earlyLand"])
        self.assertTrue(forced(deck("{3}",shop,leader="Artifact"))["commander"]["earlyLand"])
        self.assertFalse(forced(deck("{3}",shop))["commander"]["earlyLand"])
        a=spell("a","{0}",kind="Enchantment")
        b=spell("b","{0}",kind="Enchantment")
        self.assertTrue(forced(deck("{W}{W}",holy,a,b))["commander"]["earlyLand"])
        self.assertFalse(forced(deck("{W}{W}",holy,a))["commander"]["earlyLand"])
        self.assertFalse(forced(deck("{W}{W}",holy,a,b),{"b":2})["commander"]["earlyLand"])

    def test_lucky_land_is_a_separate_drop_on_three_seats(self):
        from test_opening_mana import LUCK
        caverns=land("CWUBRG",1,LUCK)
        self.assertEqual(forced(deck("{U}{W}",caverns,land("U")))["commander"]["earlyLand"],.75)
        self.assertEqual(forced(deck("{C}{U}",caverns,land("U")))["commander"]["earlyLand"],0)
        self.assertEqual(forced(deck("{2}",caverns))["commander"]["earlyLand"],0)
        self.assertEqual(forced(deck("{U}{W}",caverns,land("U",1,"This land enters tapped.")))["commander"]["earlyLand"],0)

    def test_turn_five_support_needs_legal_earlier_casts(self):
        source=land("W",1,SANCTUM)
        def chance(*other):
            cards=deck("{2}",source,*other)
            with patch.dict(q.brackets.GAME_CHANGERS,{source["oracleId"]:(True,"fastmana")}):
                with patch.object(m,"_hands",return_value=[[m.FULL]*99 for _ in range(8)]):
                    return quality(cards)["cards"][source["oracleId"]]["online"]
        a=spell("a","{1}{W}",kind="Enchantment")
        b=spell("b","{2}{W}",kind="Enchantment")
        self.assertEqual(chance(a,b,land("C",4)),0)
        self.assertEqual(chance(a,b,land("W",4)),1)
        self.assertEqual(chance(a,land("W",4)),0)
        self.assertEqual(chance(a,dict(b,type_line="Artifact"),land("W",4)),0)
        self.assertEqual(chance(a,spell("big","{4}{W}",kind="Enchantment"),land("W",6)),0)

    def test_creature_support_cannot_count_creatures_in_hand_without_mana(self):
        source=land("G",1,SANCTUM.replace("{W}","{G}").replace("enchantment","creature"))
        a=spell("a","{G}",kind="Creature")
        b=spell("b","{1}{G}",kind="Creature")
        def result(colors):
            return quality(deck("{2}",source,a,b,land(colors,34)))["cards"][source["oracleId"]]
        with patch.dict(q.brackets.GAME_CHANGERS,{source["oracleId"]:(True,"fastmana")}):
            self.assertEqual(result("C")["online"],0)
            self.assertGreater(result("G")["online"],0)

    def test_restricted_mana_needs_an_appropriate_cost(self):
        source=land("C",1,SHOP)
        with patch.dict(q.brackets.GAME_CHANGERS,{source["oracleId"]:(True,"fastmana")}):
            def credit(kind):
                return quality(deck("{3}",source,land("C",34),leader=kind))["bonus"]
            self.assertEqual(credit("Creature"),0.)
            self.assertGreater(credit("Artifact Creature"),0.)


class FixingTests(TestCase):
    def test_dual_shock_comparison_preserves_payment_rate(self):
        def test(card):
            return m.evaluate(deck("{W}{U}",card,land("W",16),land("U",17)))
        original,shock,tapped=test(dual()),test(dual(SHOCK)),test(dual("This land enters tapped."))
        self.assertEqual(original["paid"],shock["paid"])
        self.assertGreater(original["quality"]["bonus"],shock["quality"]["bonus"])
        self.assertGreater(shock["rating"],tapped["rating"])
        self.assertEqual(tapped["quality"]["bonus"],0)
        self.assertEqual(test(dual("This land enters tapped unless you have two or more opponents."))["quality"]["bonus"],0)

    def test_no_bonus_for_unused_colors_or_for_mono_color(self):
        for colors in ("W","WUBRG",""):
            cards=deck("{W}",land("W",35),dual())
            cards[0]["color_identity_json"]=list(colors)
            self.assertEqual(quality(cards)["bonus"],0)
        cards=deck("{W}",land("W",35),dual(),spell("extra","{U}"))
        cards[0]["color_identity_json"]=["W"]
        self.assertEqual(quality(cards)["bonus"],0)

    def test_costs_and_partner_identity_drive_pressure(self):
        credits=[]
        for count in range(2,6):
            colors="WUBRG"[:count]
            cards=deck("{W}",dual(),land("W",33),*(spell(k,"{"+k+"}") for k in colors))
            cards[0]["color_identity_json"]=list(colors)
            item=quality(cards)
            self.assertEqual(item["colors"],colors)
            credits.append(item["cards"][dual()["oracleId"]]["units"])
        self.assertTrue(all(a<b for a,b in zip(credits,credits[1:])))
        first=spell("first","{W}",main=False)
        second=dict(spell("second","{U}",main=False),role="partner")
        first["color_identity_json"],second["color_identity_json"]=["W"],["U"]
        self.assertEqual(quality([first,second,dual(),land("U",97)])["scale"],.4)

    def test_fetch_requires_targets_and_counts_reuse_once(self):
        fetch=dict(land("",1,FETCH),roleTags={"Land search":["fetch"]})
        cards=deck("{W}{U}",fetch,land("U",35))
        self.assertEqual(quality(cards)["deadSearches"],1)
        def units(target,rule=""):
            cards=deck("{W}{U}",fetch,target,land("U",34))
            cards[0]["text"]=rule
            return quality(cards)["cards"][fetch["oracleId"]]["units"]
        self.assertEqual(units(land("C")),0.)
        self.assertEqual(units(land("U",1,kind="Basic Land — Island")),0.)
        normal=units(dual())
        self.assertGreater(normal,units(dual("This land enters tapped.")))
        trigger="Whenever a land you control enters, draw a card."
        reuse="You may play land cards from your graveyard."
        self.assertGreater(units(dual(),trigger),normal)
        self.assertEqual(units(dual(),trigger),units(dual(),trigger+"\n"+reuse))
        # This deck contains only one legal search target. After the first
        # search there is no second target for a replay.
        self.assertEqual(units(dual(),reuse),normal)
        two=dict(dual(),quantity=2)
        def pair(rule):
            rows=deck("{W}{U}",fetch,two,land("U",33))
            rows[0]["text"]=rule
            return quality(rows)["cards"][fetch["oracleId"]]["units"]
        self.assertGreater(pair(reuse),pair(""))
        self.assertGreater(pair(trigger),pair(reuse))
        self.assertEqual(pair(trigger+"\n"+reuse),pair(trigger))
        self.assertEqual(pair("You may play lands from your graveyard."),pair(reuse))
        self.assertEqual(pair("Return target basic land card from your graveyard to your hand."),pair(""))
        self.assertEqual(units(dual(),"Whenever a land enters under an opponent's control, draw a card."),normal)

    def test_typed_triple_has_value_and_costs_a_turn(self):
        tri=land("WUB",1,"This land enters tapped.","Land — Plains Island Swamp")
        cards=deck("{W}",tri,spell("b","{U}{B}"))
        cards[0]["color_identity_json"]=list("WUB")
        result=m.evaluate(cards)
        self.assertEqual(result["tests"]["commander"]["paid"],0)
        self.assertEqual(result["quality"]["cards"][tri["oracleId"]]["kind"],q.TRIOME)
        self.assertEqual(result["rating"],0)

    def test_cap_and_optional_metadata(self):
        cards=deck("{W}{U}",dict(dual(),quantity=99))
        self.assertEqual(m.evaluate(cards)["rating"],10)
        with patch.object(q,"evaluate",side_effect=ValueError()):
            self.assertEqual(m.evaluate(cards)["rating"],10)
