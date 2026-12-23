"""Independent land, ramp, attack and cast checks for conditional free spells."""
from unittest import TestCase

from commander import commander_triggers as triggers, top_reveal as reveal, mana_base as mana
from test_mana_base import deck, land, spell

ABILITY = ("Whenever this creature enters or attacks, reveal the top card of your library. "
           "You may cast that card without paying its mana cost if that spell's mana value is "
           "equal to or less than the number of differently named lands you control. "
           "If it's a land card, you may put it onto the battlefield tapped. "
           "If that card is still on top of your library, draw a card.")


def result(price,*cards):
    rows = deck(price,*cards)
    rows[0].update(text=ABILITY,card_name="Guide")
    return triggers.estimate(rows,rows[:1],99,{"tests":{}},[len(cards)])


class RevealChecks(TestCase):
    def test_same_name_and_search_for_a_basic_cannot_make_another_name(self):
        basic=land("G",38,kind="Basic Land — Forest")
        fetch=land("",6,"{T}, Sacrifice this land: Search your library for a basic land card, "
                        "put it onto the battlefield tapped, then shuffle.")
        spell2=dict(spell("payoff","{2}"),quantity=55)
        t=result("{1}{G}",basic,fetch,spell2)
        self.assertAlmostEqual(t["entryNames"],1)
        self.assertEqual(t["entrySpell"],0)
        self.assertGreater(t["entryDraw"],0)
        self.assertEqual(t["entryLimit"][2],0)
        self.assertEqual(t["attackLimit"][3],0)
        self.assertEqual(reveal._search({"a":mana.mana_lands.Land(16,"open",("forest",))},("basic",)),())
        self.assertEqual(result("{G}",dict(fetch,quantity=50),spell("hit","{1}"))["active"],0)

    def test_wrong_colors_and_restricted_sources(self):
        for l in (land("C",56),land("G",56,"{T}: Add {G}. Spend this mana only to cast artifact spells.")):
            t=result("{G}",l,spell("hit","{1}"))
            self.assertEqual(t["active"],0)
            self.assertEqual(t["units"],0)
            self.assertEqual(t["pressure"],0)
        fix=dict(spell("rock","{2}","{T}: Add {G}.","G"),quantity=20)
        allowed=result("{2}{G}",land("C",50),fix,spell("payoff","{1}"))
        self.assertGreater(allowed["active"],.5)
        self.assertEqual(allowed["entryLimit"][2],0)
        self.assertEqual(result("{2}{G}",land("C",50),dict(fix,mana_cost="{1}{G}"))["active"],0)

    def test_earliest_attack_needs_a_later_turn_and_land_revealed_is_consumed(self):
        t=result("{7}",land("C",99))
        self.assertEqual(t["active"],1)
        self.assertEqual(t["repeat"],0)
        self.assertEqual(t["lands"],1)
        t=result("{5}",*[dict(land("C"),oracleId=str(i)) for i in range(99)])
        self.assertEqual(t["entryNames"],5)
        self.assertEqual(t["attackNames"],7)
        self.assertEqual(t["repeat"],1)
        self.assertEqual(t["units"],2)
        self.assertEqual(t["saved"],0)

    def test_tapped_entry_and_no_duplicate_cast_or_land_credit(self):
        t=result("{6}",land("C",99,"This land enters tapped."))
        self.assertEqual((t["curve"],t["active"],t["repeat"]),(0,1,0))
        pay=dict(spell("A","{1}"),quantity=52)
        lands=land("U",47)
        t=result("{U}",lands,pay)
        self.assertGreater(t["entrySpell"],0)
        self.assertGreater(t["pressure"],0)
        self.assertAlmostEqual(t["cards"],t["lands"]+t["saved"])
        self.assertAlmostEqual(t["units"],t["lands"]+t["saved"]/2)
        for which in ("entry","attack"):
            self.assertAlmostEqual(sum(t[which+kind] for kind in ("Land","Spell","Draw")),1.)

    def test_paid_extra_drops_and_draw_need_actual_lands(self):
        for role,code,kind,text in (
                ("landfall","{1}{G}","Creature","Landfall — Whenever a land you control enters, add one mana of any color."),
                ("extra","{G}","Enchantment","You may play an additional land on each of your turns."),
                ("spiral","{G}{U}","Instant","Draw a card. You may put a land card from your hand onto the battlefield.")):
            with self.subTest(role):
                tool=dict(spell("tool",code,text,kind=kind),quantity=22)
                inert=dict(tool,text="")
                self.assertEqual(reveal._setup([tool],[],(6,()))["tool"].effect,role)
                self.assertEqual(result("{4}{U}",land("C",53),tool)["active"],0)
                if role=="landfall":
                    # A trigger supplies one choice of color. It never
                    # changes an existing land into a blue mana source.
                    self.assertGreater(result("{4}{U}",land("G",53),tool)["active"],0)
                    self.assertEqual(result("{4}{U}",land("G",53),inert)["active"],0)
                else:
                    # A seven-mana commander must accelerate to attack
                    # by turn seven. Playing extra lands cannot create
                    # a missing fifth land in a hand of untapped lands.
                    base=result("{7}",land("GU",58),inert)
                    test=result("{7}",land("GU",58),tool)
                    self.assertEqual(base["repeat"],0)
                    self.assertGreater(test["repeat"],0)
                    if role=="extra":
                        self.assertEqual(result("{5}",land("GU",58),inert)["repeat"],
                                         result("{5}",land("GU",58),tool)["repeat"])

    def test_exclusions_and_exact_cost(self):
        for c in (spell("x","{X}{U}"),spell("tax","{1}","As an additional cost to cast this spell, discard a card."),
                  spell("counter","{U}","Counter target spell."),spell("unknown",""),
                  spell("wipe","{2}","Destroy all creatures.")):
            self.assertIsNone(reveal._free(c))
        self.assertEqual(reveal._resolve("spell",3,{},{"spell":3},{"spell"}),("spell",3,True))
        self.assertEqual(reveal._resolve("spell",2,{},{"spell":3},{"spell"}),("draw",0,False))

    def test_missing_conditions_and_paired_commanders_do_not_guess(self):
        rows=deck("{4}",land("U",40))
        leader=rows[0]
        leader.update(text=ABILITY,card_name="Guide")
        self.assertIsNone(triggers.estimate(rows,[leader,leader],98,{"tests":{}}))
        self.assertIsNone(triggers.estimate(rows,rows[:1],95,{"tests":{}}))
        for text in (ABILITY.replace("this creature","a creature"),ABILITY.replace("or attacks",""),
                     ABILITY.replace("draw a card","exile that card")):
            self.assertIsNone(triggers.estimate(rows,[dict(leader,text=text)],99,{"tests":{}}))
