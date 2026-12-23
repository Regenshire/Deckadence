"""Checks for paid mana modes, distinct physical cards and timing."""
from unittest import TestCase
from unittest.mock import patch

from commander import mana_base as m, mana_lands as lands, mana_support
from test_mana_base import deck, land, pay_cost, spell


def fixed_draw(code, source, *, targets=2, first_seen=1, ordinary=5):
    """Draw the indicated colorless lands and source, leaving Islands in the library."""
    cards = deck(code, land("C",ordinary), land("U",targets,kind="Basic Land — Island"), source)
    slots, rocks, _, _ = m._inputs(cards)
    assert len(rocks)==1
    initial = [0 if "basic" in v.types else lands.FULL for v in slots]
    draws = [initial+[lands.FULL if i>=first_seen else 0] for i in range(8)]
    with patch.object(m,"_hands",return_value=draws):
        return m.evaluate(cards)["tests"]["commander"]["paid"]


class ManaModeTests(TestCase):
    def test_multikicker_requires_payment_for_each_counter_in_one_draw(self):
        chalice = spell("cup","{0}","Multikicker {2}\nThis artifact enters with a charge counter on it "
                        "for each time it was kicked.\n{T}: Add {C} for each charge counter on this artifact.", "C")
        cards = deck("{3}{C}{C}",land("W",35),chalice)
        slots,rocks,_,_ = m._inputs(cards)
        self.assertEqual(len(rocks),1)
        self.assertEqual([(v.setup[0],len(v.outputs)) for v in rocks[0][0]], [(2,1),(4,2),(6,3)])
        self.assertEqual(pay_cost("{1}{C}",*cards[1:])["paid"],0)
        self.assertGreater(pay_cost("{2}{C}",*cards[1:])["paid"],0)
        self.assertEqual(pay_cost("{2}{C}{C}",*cards[1:])["paid"],0)
        self.assertGreater(m.evaluate(cards)["tests"]["commander"]["paid"],0)
        self.assertIn("{2}",m.evaluate(cards)["sourceNotes"]["cup"])

    def test_repeated_x_pays_for_all_x_and_chooses_one_color(self):
        charge = spell("X","{X}{X}{X}","This artifact enters with X charge counters on it.\n"
                       "{T}: Choose a color. Add one mana of that color for each charge counter on this artifact.")
        self.assertEqual(mana_support.source(charge).budget,3)
        self.assertEqual(fixed_draw("{2}{U}",charge),0)
        self.assertEqual(fixed_draw("{3}{U}",charge),1)
        self.assertEqual(fixed_draw("{4}{U}{U}",charge,ordinary=6),0)
        self.assertEqual(fixed_draw("{5}{U}{U}",charge,ordinary=6),1)
        self.assertEqual(fixed_draw("{5}{U}{W}",charge,ordinary=6),0)
        self.assertEqual(fixed_draw("{5}{U}{U}",charge,ordinary=5),0)
        self.assertIsNone(mana_support.source(dict(charge,text="Draw X cards.")).budget)

    def test_one_stored_x_counter_requires_the_colored_base_cost(self):
        store = spell("store","{X}{G}","This enchantment enters with X charge counters on it.\n"
                      "Remove a charge counter from this enchantment: Add one mana of any color. "
                      "Activate only once each turn.",kind="Enchantment")
        self.assertFalse(mana_support.source(store).reusable)
        self.assertEqual(pay_cost("{1}{U}",land("G",35),store)["paid"],0)
        self.assertEqual(pay_cost("{2}{U}",land("C",35),store)["paid"],0)
        self.assertGreater(pay_cost("{2}{U}",land("G",35),store)["paid"],0)
        self.assertEqual(pay_cost("{3}{U}{U}",land("G",35),store)["paid"],0)

    def test_sunburst_needs_a_colored_payment(self):
        prism = spell("sun","{2}","Sunburst\nRemove a charge counter from this artifact: Add one mana of any color.")
        self.assertEqual(pay_cost("{2}{U}",land("C",35),prism)["paid"],0)
        self.assertGreater(pay_cost("{2}{U}",land("R",35),prism)["paid"],0)

    def test_bauble_needs_the_activation_as_well_as_the_cast(self):
        bauble = spell("pot","{1}","{2}, {T}, Sacrifice this artifact: Search your library for a "
                       "basic land card, put that card onto the battlefield tapped, then shuffle.")
        self.assertEqual(fixed_draw("{1}{U}",bauble),0)
        self.assertEqual(fixed_draw("{2}{U}",bauble),1)
        self.assertEqual(fixed_draw("{2}{U}",bauble,first_seen=2),0)
        self.assertEqual(fixed_draw("{3}{U}",bauble,first_seen=3),1)

    def test_double_search_needs_time_and_distinct_targets(self):
        elk = spell("elk","{3}","{3}, Sacrifice this creature: Search your library for up to two "
                    "basic land cards, put them onto the battlefield tapped, then shuffle.",kind="Artifact Creature")
        self.assertEqual(fixed_draw("{2}{U}{U}",elk),0)
        self.assertEqual(fixed_draw("{3}{U}{U}",elk),1)
        self.assertEqual(fixed_draw("{3}{U}{U}",elk,targets=1),0)
        self.assertEqual(fixed_draw("{4}{U}",elk,targets=1),1)
        self.assertEqual(fixed_draw("{3}{U}{U}",elk,first_seen=4),0)
        self.assertEqual(fixed_draw("{5}{U}{U}",elk,ordinary=6,first_seen=6),1)

    def test_library_and_hand_split_is_only_one_extra_land(self):
        split = spell("split","{3}","Search your library for up to two basic land cards, reveal "
                      "those cards, put one onto the battlefield tapped and the other into your hand, then shuffle.",
                      kind="Sorcery")
        self.assertEqual(fixed_draw("{3}{U}",split),1)
        self.assertEqual(fixed_draw("{2}{U}{U}",split),0)

    def test_entry_resources_have_finite_production(self):
        treasure = spell("maker","{2}","When this creature enters, create two Treasure tokens.",kind="Creature")
        self.assertEqual(fixed_draw("{1}{U}{W}",treasure),1)
        self.assertEqual(fixed_draw("{U}{U}{W}",treasure),0)
        food = spell("bird","{1}","When this creature enters, create a Food token.\n"
                     "{T}, Sacrifice a Food: Add one mana of any color.",kind="Creature")
        self.assertEqual(fixed_draw("{1}{U}",food),1)
        self.assertEqual(fixed_draw("{U}{U}",food),0)
        counter = dict(spell("snake","{2}","When this creature enters, put three -1/-1 counters on target "
                            "creature you control.\n{T}, Remove a -1/-1 counter from this creature: "
                            "Add one mana of any color.",kind="Creature"),toughness="4")
        self.assertEqual(fixed_draw("{2}{U}",counter),1)
        self.assertEqual(pay_cost("{2}{U}",land("C",35),dict(counter,toughness="3"))["paid"],0)

    def test_only_permanents_own_colors_and_type(self):
        elder = dict(spell("elder","{1}{G}{W}","{T}: For each color among permanents you control, "
                          "add one mana of that color.","WUBRG","Creature"),colors=["G","W"])
        self.assertEqual(pay_cost("{3}{U}",land("GW",35),elder)["paid"],0)
        self.assertEqual(list(m._modes(elder,(),()))[0].outputs,(m.mask("G"),m.mask("W")))
        miner = spell("miner","{1}","Sacrifice a Goblin: Add {R}.","R","Creature — Goblin")
        self.assertEqual(fixed_draw("{1}{R}",miner),1)
        self.assertEqual(fixed_draw("{R}{R}",miner),0)
        self.assertEqual(pay_cost("{1}{R}",land("C",35),dict(miner,type_line="Creature — Elf"))["paid"],0)

    def test_aura_requires_a_valid_mana_producing_host(self):
        aura = spell("aura","{G}","Enchant Forest\nAs this Aura enters, choose a color.\n"
                     "Whenever enchanted Forest is tapped for mana, its controller adds an additional "
                     "one mana of the chosen color.",kind="Enchantment — Aura")
        self.assertEqual(pay_cost("{1}{U}",land("G",35),aura)["paid"],0)
        self.assertGreater(pay_cost("{1}{U}",land("G",35,kind="Basic Land — Forest"),aura)["paid"],0)
        self.assertEqual(pay_cost("{1}{U}",land("G",35,kind="Land — Forest",text="This land enters tapped."),aura)["paid"],0)

    def test_tap_search_waits_for_untap_but_a_free_sacrifice_does_not(self):
        text = "Sacrifice this creature: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle."
        body = spell("scout","{2}",text,kind="Creature")
        self.assertEqual(fixed_draw("{2}{U}",body),1)
        self.assertEqual(fixed_draw("{2}{U}",dict(body,text="{T}, "+text)),0)
        self.assertEqual(fixed_draw("{3}{U}",dict(body,text="{T}, "+text)),1)

    def test_multi_mana_restrictions_and_chosen_colors(self):
        pair = spell("pair","{2}","{T}: Add two mana in any combination of colors. "
                     "Spend this mana only to cast Elemental spells.","WUBRG","Creature")
        one = dict(pair,text=pair["text"].replace("in any combination of colors","of any one color"))
        def check(source,code,kind="Creature — Elemental"):
            return pay_cost(code,land("C",36),source,leader=kind)["paid"]
        self.assertGreater(check(pair,"{1}{R}{U}"),0)
        self.assertEqual(check(pair,"{1}{R}{U}","Creature — Elf"),0)
        self.assertEqual(check(one,"{1}{R}{U}"),0)
        self.assertGreater(check(one,"{1}{U}{U}"),0)
        shard = dict(pair,text="{T}: Add two mana in any combination of {U}, {B}, and/or {R}.")
        self.assertGreater(check(shard,"{1}{R}{U}"),0)
        self.assertEqual(check(shard,"{1}{G}{U}"),0)

    def test_filter_and_colorless_tap_cannot_be_combined(self):
        bot = spell("robot","{2}","{T}: Add {C}.\n{1}, {T}: Add one mana of any color.","CWUBRG")
        self.assertEqual(fixed_draw("{2}{U}",bot,ordinary=2),0)
        self.assertEqual(fixed_draw("{2}{U}",bot,ordinary=3),1)
        self.assertEqual(fixed_draw("{2}{C}",bot,ordinary=2),1)
        self.assertEqual(fixed_draw("{1}{U}{W}",bot,ordinary=3),0)

    def test_spell_back_helps_other_costs_but_never_its_own_front(self):
        front = spell("split","{1}{W}",kind="Creature")
        back = dict(front,layout="modal_dfc",produces=["U","W"],faces_json=[
            front,dict(type_line="Land — Plains",face_name="Meadow",oracle_text="{T}: Add {W}.")])
        result = m.evaluate(deck("{1}{W}",land("C",35),back))
        self.assertEqual((result["landCount"],result["flexLandCount"]),(35,1))
        self.assertEqual(result["landModes"]["split"]["landFace"],"Meadow")
        self.assertGreater(result["tests"]["commander"]["paid"],0)
        self.assertEqual(result["tests"]["split"]["paid"],0)
        self.assertEqual(pay_cost("{1}{U}",land("C",35),back)["paid"],0)
        self.assertEqual(pay_cost("{1}{W}",land("C",35),dict(back,layout="transform"))["paid"],0)
        physical = m._inputs([back])[0]
        self.assertFalse(lands.targets(physical,("plains",)))
        self.assertFalse(result["accelerators"])
