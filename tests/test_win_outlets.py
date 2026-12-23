"""Independent fixtures. No product, user list, tournament or card ID lookup."""
import copy
import json
from unittest import TestCase

from commander import competitive as cp, local_scoring as scoring, win_outlets as out
from test_competitive import sample


def piece(i, zone="B", **kw):
    return dict(oracleId=str(i), quantity=1, zones=[zone], **kw)


def base():
    s = sample()
    cards = s["cards"]
    l = dict(id="line", pieces=[piece(0), piece(17)], results=["Infinite colorless mana"])
    s["combos"]["included"] = [l]
    cards[20].update(type_line="Artifact", mana_cost="{4}",
                     text="{2}: This artifact deals 1 damage to any target. Sacrifice this artifact.")
    return s, cards, l


def result(s):
    x = scoring.evaluate(s)
    assert json.loads(json.dumps(x))["competitive"] == x["competitive"]
    return x["competitive"]


def ballista(c):
    c.update(type_line="Artifact Creature", mana_value=0, mana_cost="{X}{X}",
             text="This creature enters with X +1/+1 counters on it.\n"
                  "Remove a +1/+1 counter from this creature: It deals 1 damage to any target.")


def power_line():
    s, c, l = base()
    c[0].update(card_name="Test mage, of the Coast", power="1",
                text="Instant and sorcery spells you cast cost {X} less to cast, where X is Test mage's power.")
    l.update(pieces=[piece(0, states=["with power 4 or greater"]), piece(17,"H"), piece(18,"H")],
             results=["Infinite card draw for any number of players"], mana="{U}{R}{R}{R}")
    c[17].update(type_line="Instant", mana_cost="{1}{R}{R}",
                 text="Buyback {3}\nCopy target instant or sorcery spell. You may choose new targets for the copy.")
    c[18].update(type_line="Instant", mana_cost="{3}{U}{R}",
                 text="Choose two —\n• Target player draws two cards.\n• Target player creates two Treasure tokens.")
    c[19].update(type_line="Sorcery", text="Target creature gets +3/+2 until end of turn.")
    return s, c, l


class OutletTests(TestCase):
    def test_funded_damage_outlet_and_distinct_access(self):
        s, c, l = base()
        old = copy.deepcopy(s["combos"])
        x = result(s)
        self.assertEqual(x["routes"], [out.MANA])
        self.assertEqual((x["access"], x["setup"]), (["17"], ["20"]))
        self.assertEqual(x["lines"][0]["outlets"], [c[20]["card_name"]])
        self.assertEqual(old, s["combos"])
        s["guidance"]["fast"] = [17,20]
        self.assertIsNone(result(s))

    def test_incompatible_activations(self):
        s, c, l = base()
        original = c[20]["text"]
        for cost in ("{2}, {T}", "{R}", "{2}, Sacrifice this artifact", "{2}, Discard a card"):
            c[20]["text"] = original.replace("{2}", cost)
            self.assertIsNone(result(s),cost)
        for text in (original+" Activate only once each turn.", original.replace("any target","target creature")):
            c[20]["text"] = text
            self.assertIsNone(result(s))

    def test_x_cast_and_excluded_colored_cost(self):
        s, c, l = base()
        ballista(c[20])
        self.assertEqual(result(s)["routes"], [out.MANA])
        c[20]["mana_cost"] = "{X}{G}"
        self.assertIsNone(result(s))
        c[20]["mana_cost"] = "{X}{X}"
        c[20]["text"] = c[20]["text"].replace("X +1/+1", "two +1/+1")
        self.assertIsNone(result(s))

    def test_merged_equivalents_do_not_double_count(self):
        s, c, l = base()
        ballista(c[21])
        s["combos"]["included"].append(dict(l, id="second", pieces=[piece(0),piece(18)]))
        x = result(s)
        self.assertEqual(x["access"], ["17","18"])
        self.assertEqual(x["setup"], ["20","21"])
        self.assertEqual(len(x["lines"]),2)
        s["combos"]["included"] *= 3
        s["combos"]["included"].reverse()
        self.assertEqual(result(s),x)

    def test_setup_is_not_silently_dropped(self):
        s, c, l = base()
        for key, val in (("prerequisites",["Cast three spells first."]),("missing",["payment"]),
                         ("setupRequirement",{"kind":"priorCasts"}),("requires",["discard"]),
                         ("wrongZone",True),("extraSpell",True),("pairType","opponent")):
            l[key] = val
            self.assertIsNone(result(s),key)
            del l[key]
        for bad in (piece(17,"G"), piece(17,states=["tapped"]), piece(52,"C"), piece(0), piece(500)):
            l["pieces"][1] = bad
            self.assertIsNone(result(s))

    def test_storm_requires_casts_and_a_matching_finisher(self):
        s, c, l = base()
        l.update(results=["Infinite magecraft triggers"])
        c[21].update(type_line="Instant", text="Target player mills three cards.\nStorm")
        self.assertIsNone(result(s))
        l["results"] = ["Infinite storm count"]
        self.assertEqual(result(s)["routes"],[out.STORM])
        c[21]["text"] = "Return target permanent to its owner's hand.\nStorm"
        self.assertIsNone(result(s))
        c[21]["text"] = "You mill three cards.\nStorm"
        self.assertIsNone(result(s))

    def test_drain_requires_our_tokens_and_usable_sacrifice(self):
        s, c, l = base()
        l.update(pieces=[piece(17),piece(18)], results=["Infinite death triggers", "Infinite creature tokens",
                 "Infinite creature sacrifice triggers","Infinite colorless mana"])
        c[20].update(type_line="Creature", text="Whenever another creature you control dies, each opponent loses 1 life.")
        self.assertIsNone(result(s))
        c[17]["text"] = 'Create a creature token with "Sacrifice this token: Add {C}."'
        self.assertEqual(result(s)["routes"],[out.DEATH])
        c[20]["text"] = c[20]["text"].replace("you control", "an opponent controls")
        self.assertIsNone(result(s))

    def test_commander_recovery_does_not_assume_an_unpayable_activation(self):
        s, c, l = base()
        l.update(pieces=[piece(17),piece(18)],results=["Infinite death triggers","Infinite creature tokens",
                 "Infinite creature sacrifice triggers","Infinite colorless mana","Infinite +1/+1 counters on a creature"])
        c[17]["text"] = 'Create a creature token with "Sacrifice this token: Add {C}."'
        c[20].update(mana_value=3, type_line="Creature",
                     text="Whenever another creature or artifact you control is put into a graveyard from the battlefield, each opponent loses 1 life.")
        c[0]["text"] = ("{3}, Remove three counters from among creatures you control: Mill three cards, "
                        "then return a permanent card with mana value 3 or less from your graveyard to the battlefield.")
        selected = result(s)
        self.assertEqual({x["name"] for x in selected["lines"]},{out.RECOVER,out.DEATH})
        c[20]["mana_value"] = 4
        self.assertEqual(len(result(s)["lines"]),1)
        c[20]["mana_value"] = 3
        l["results"].pop()
        self.assertEqual(len(result(s)["lines"]),1)

    def test_draw_loop_requires_real_boost_and_funded_buyback(self):
        s, c, l = power_line()
        self.assertEqual(result(s)["routes"],[out.POWER])
        for i, field, value in [(19,"text","Target creature gets +2/+1 until end of turn."),
                                (0,"power","*"),(17,"mana_cost","{2}{R}{R}"),
                                (18,"text","Choose two —\nYou draw two cards.\nTarget player creates two Treasure tokens.")]:
            old = c[i][field]
            c[i][field] = value
            self.assertIsNone(result(s))
            c[i][field] = old
        l["prerequisites"] = ["You need an additional spell."]
        self.assertIsNone(result(s))

    def test_direct_damage_obeys_both_storage_formats(self):
        s, c, l = power_line()
        l.update(mana="{R}", results=["Infinite damage"])
        c[17].update(mana_cost="{R}", text="Buyback {4}\nThis spell deals 1 damage to any target.")
        expected = result(s)
        self.assertEqual(expected["routes"],[out.POWER_DAMAGE])
        del l["pieces"][0]["states"]
        l["prerequisites"] = ["Test mage has a power of four or greater."]
        self.assertEqual(expected,result(s))
        l["prerequisites"] = ["Other mage has a power of four or greater."]
        self.assertIsNone(result(s))
        l["prerequisites"] = ["Test mage has a power of four or greater."]
        c[19]["text"] = ""
        self.assertIsNone(result(s))


class TutorTests(TestCase):
    def setUp(self):
        self.target = dict(oracleId="target",type_line="Creature",mana_value=2)
        self.search = dict(oracleId="finder",mana_value=1,
                           text="Search your library for a creature card, reveal it, then shuffle and put the card on top.")

    def test_top_and_type(self):
        self.assertTrue(cp._tutor(self.search,self.target,False))
        self.assertFalse(cp._tutor(self.search,dict(self.target,type_line="Artifact"),False))
        self.assertFalse(cp._tutor(self.search,dict(self.target,oracleId="finder"),False))

    def test_extra_costs_and_restricted_access(self):
        for gap in ("{G}, Discard a creature card: ", "Activate only if you control three or more artifacts. ",
                    "As an additional cost to cast this spell, sacrifice a land. ", "Discard a card at random. "):
            self.assertFalse(cp._tutor(dict(self.search,text=gap+self.search["text"]),self.target,False))

    def test_loyalty_and_mana_value(self):
        t = "−3: Search your library for an artifact card with mana value 1 or less, reveal it, put it into your hand, then shuffle."
        c = dict(self.search,text=t)
        ballista(self.target)
        self.assertFalse(cp._tutor(c,self.target,False))
        self.assertFalse(cp._tutor(dict(c,loyalty="2"),self.target,False))
        self.assertTrue(cp._tutor(dict(c,loyalty="4"),self.target,False))
        self.assertFalse(cp._tutor(dict(c,loyalty=4),dict(self.target,mana_value=2),False))

    def test_direct_placement_cannot_pay_x(self):
        t = "Search your library for a creature card with mana value X or less, put it onto the battlefield, then shuffle."
        self.assertTrue(cp._tutor(dict(self.search,text=t),self.target,False))
        ballista(self.target)
        self.assertFalse(cp._tutor(dict(self.search,text=t),self.target,False))
