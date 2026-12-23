"""Turn indices and the real costs of secondary land abilities."""
from unittest import TestCase
from commander import discount_lands, mana_base as mb, mana_lands as ml, top_reveal, trigger_clock
from test_board_mana import forced
from test_mana_base import deck,land,spell
from test_land_openings import deal

START=("This land enters tapped unless it's your first, second, or third turn of the game.\n"
       "{T}: Add {C}.\n{T}, Pay 1 life: Add one mana of any color.")
TAP="{T}, Tap an untapped creature you control: Add one mana of any color."
SAC="{T}, Sacrifice a creature: Add one mana of any color."
BASE="{T}: Add {C}."
POOL=ml.Land(ml.mask("C"),"open",())


def source(text):
    return ml.classify("land",text.lower(),tuple("WUBRGC"),("R","U"))


def conditional(mode=TAP):
    return land("WUBRGC",text=BASE+"\n"+mode)


def body(cost="{U}"):
    return spell("helper",cost,kind="Creature")


class TimedLandTests(TestCase):
    def test_turn_window_is_independent_of_field_size(self):
        town=source(START)
        fast=POOL._replace(entry="fast")
        self.assertEqual(town.entry,"firstThree")
        self.assertEqual(town.mana,ml.mask("WUBRGC"))
        self.assertEqual(source(START.replace("'","’")),town)
        for turn in range(1,8):
            for n in range(7):
                field=[POOL]*n
                self.assertEqual(top_reveal._ready(town,field,[],{},turn),turn<=3)
                self.assertEqual(top_reveal._ready(fast,field,[],{},turn),n<=2)
        self.assertIn("turn four",ml.explain(town,[town])["note"])

    def test_physical_table_counts_turns_without_drops(self):
        t=trigger_clock.Table(("x",)*98,{"T":source(START)},{},{},1234)
        for turn in range(1,4):
            t.start((1,()))
            self.assertEqual(t.turn,turn)
        t.pile.append("T")
        t.start((1,()))
        self.assertEqual(t.field,["T"])
        self.assertFalse(t.ready)
        t.start((1,()))
        self.assertEqual(t.ready,["T"])

    def test_extra_drops_do_not_advance_the_window(self):
        t=trigger_clock.Table(("x",)*98,{"T":source(START),"P":POOL},{},{},3301)
        for turn in range(1,4):
            t.pile.append("P")
            t.start((1,()))
        t.hand.append("T")
        self.assertEqual(t.drop(1,extra=True),"T")
        self.assertEqual(len(t.ready),4)

    def test_same_town_in_opening_history_and_payment_masks(self):
        town=source(START)
        for drawn in (1,2,3,4,5):
            slots=[POOL]*3+[town]
            hands=[[ml.FULL]*3+[ml.FULL if turn>=drawn else 0] for turn in range(8)]
            _,entry,_=ml.supply(tuple(slots),hands)
            for turn in range(1,7):
                a,b=entry(3,turn)
                self.assertEqual(bool(a),drawn<turn or drawn==turn<=3)
                self.assertEqual(bool(b),drawn<=turn<=3)
            price=mb.cost("{3}{R}")
            paid,_=discount_lands.sequence(slots,hands,price,"creature")
            self.assertEqual(bool(paid),drawn<=3)
        self.assertEqual([r["ready"] for r in deal(slots,[1,2,3,4])],[1,1,0])
        self.assertEqual([r["ready"] for r in deal(slots,[1,2,4,3])],[1,1,1])


class ConditionalColors(TestCase):
    def test_activation_text_never_grants_free_colors(self):
        abilities={
            "gate":"{T}: Add one mana of any color that a Gate you control could produce.",
            "gates":"{2}, {T}: Add X mana of any one color, where X is the number of other Gates you control.",
            "devotion":"{2}, {T}: Choose a color. Add an amount of mana of that color equal to your devotion to that color. (Reminder text.)",
            "tribe":"{2}, {T}: Choose a color. Add an amount of mana of that color equal to the number of creatures you control of the chosen type.",
            "tap":TAP,"sacrifice":SAC,
        }
        for key,rule in abilities.items():
            with self.subTest(key=key):
                v=source(BASE+"\n"+rule)
                self.assertEqual((v.mana,v.color_cost),(ml.mask("C"),key))
                note=ml.explain(v,[v])
                self.assertTrue(note["note"])
                self.assertEqual(note["colors"],"C")
                for cost,expected in (("{R}",0),("{C}",1),("{1}",1)):
                    self.assertEqual(forced(deck(cost,conditional(rule)))["commander"]["paid"],expected)
        self.assertEqual(source(BASE+"\n{T}: Add one mana of any color.").mana,ml.mask("WUBRGC"))

    def test_body_is_paid_first_and_does_not_fund_itself(self):
        for mode in (TAP,SAC):
            def check(helper,late=None):
                return forced(deck("{U}{R}",conditional(mode),land("U"),helper),late)["commander"]["paid"]
            self.assertEqual(check(body()),1)
            self.assertEqual(check(body(),{"helper":2}),0)
            self.assertEqual(check(body("{R}")),0)
            self.assertEqual(check(body("{2}")),0)
            self.assertEqual(check(spell("token","{U}","Create a 1/1 blue Bird creature token.",kind="Sorcery")),1)
            self.assertEqual(check(spell("draw","{U}","Draw two cards.",kind="Sorcery")),0)
            self.assertEqual(check(body("{0}"),{"helper":2}),1)
            self.assertEqual(forced(deck("{R}",conditional(mode),body("{R}")))["helper"]["paid"],0)

    def test_a_conditional_land_cannot_also_supply_colorless(self):
        for mode in (TAP,SAC):
            for other,answer in (("U",0),("C",1)):
                cards=deck("{C}{R}",land(other),conditional(mode),body("{0}"))
                self.assertEqual(forced(cards)["commander"]["paid"],answer)
            # One helper cannot be spent to activate two different lands.
            self.assertEqual(forced(deck("{R}{R}",conditional(TAP),conditional(SAC),body("{0}")))["commander"]["paid"],0)

    def test_preserve_modes_and_the_ordinary_land_only_baseline(self):
        c=conditional()
        cards=deck("{1}{R}",land("U"),c,body())
        evidence=mb.evaluate(cards)["landModes"][c["oracleId"]]
        self.assertEqual(evidence["alternate"],"WUBRG")
        self.assertIn("untapped creature",evidence["note"])
        row=forced(cards)["commander"]
        self.assertEqual((row["lands"],row["enough"],row["paid"]),(0,1,1))
        active=forced(deck("{R}",conditional(),body("{0}")))["commander"]
        self.assertEqual(active["paid"],1)
