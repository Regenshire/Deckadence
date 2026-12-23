"""A victory sentence alone is insufficient. Exercise renamed rules and actual payments."""
from copy import deepcopy
from unittest import TestCase

from commander import local_scoring as score, win_requirements as wins
from test_mana_base import land, spell
from test_win_requirements import snapshot


DICE = ("{T}: Add one mana of any color.\n"
        "{1}, {T}: Roll X six-sided dice, where X is the number of Cogs you control. "
        "Create a tapped Treasure token for each even result. If you rolled 6 exactly seven times, you win the game.")
CLOCK = ("At the beginning of your upkeep, you may put a charge counter on this artifact.\n"
         "When this artifact has twenty or more charge counters on it, you win the game.")
ATTACH = ("Station\n1+ | At the beginning of combat on your turn, put your choice of a +1/+1 counter "
          "or two charge counters on up to one other target artifact.")
TAP = "{T}: Put a charge counter on target artifact.\nSacrifice this creature: Put two charge counters on target artifact."


def trial(*leaders, extra=(), threshold="twenty", colors="U", code="{4}"):
    cards=[spell("timer",code,CLOCK.replace("twenty",threshold)),land(colors,99-len(leaders)-len(extra)),*extra]
    cards.extend(dict(c,role="partner" if i else "commander") for i,c in enumerate(leaders))
    return wins.assess(cards,{})["timer"]


def pilot(text="",power=1):
    return dict(spell("pilot","{U}",text,kind="Creature"),power=power)


class TestDelayedWins(TestCase):
    def test_ordinary_dice_use_exact_hits_not_at_least_or_cumulative(self):
        c=spell("rock","{3}",DICE,kind="Artifact — Cog")
        other=spell("other","{2}",kind="Artifact — Cog")
        def check(n):
            return wins.assess([c,dict(other,quantity=n-1),dict(other,oracleId="side",role="sideboard"),
                                dict(other,oracleId="unknown",unknown=True),spell("blank","{1}","Copy target spell.")],{})["rock"]
        self.assertEqual(check(2)["printed"],2)
        self.assertEqual(check(2)["probability"],0)
        self.assertAlmostEqual(check(7)["probability"],1/6**7)
        self.assertAlmostEqual(check(8)["probability"],8*5/6**8)
        self.assertFalse(check(7)["supported"])
        self.assertFalse(wins.assess([dict(c,text=DICE.replace("you rolled","an opponent rolled"))],{}))

    def test_dice_mana_survives_without_a_bonus(self):
        s=snapshot(dict(spell("rock","{3}",DICE,colors="UB",kind="Artifact — Cog"),roleTags={"Ramp":["mana-rock"]}))
        v=score.evaluate(s)
        self.assertIn("rock",v["rampSources"])
        self.assertNotIn("rock",v["evidence"].get("alternate",[]))
        self.assertIn("exactly 7",v["details"]["winCondition"])
        s["cards"][3]["text"]=DICE.split(" If you rolled")[0]
        stripped=score.evaluate(s)
        for key in ("power","winCondition","consistency","speed","payoffAccess","bracket"):
            self.assertEqual(v[key],stripped[key],key)

    def test_upkeep_starts_after_cast_and_uses_actual_colors(self):
        c=trial(pilot())
        self.assertEqual(c["alone"],24)
        self.assertFalse(c["supported"])
        slow=trial(pilot(),threshold="six")
        self.assertEqual((slow["byNine"],slow["byTen"],slow["coverage"]),(0,1,.25))
        self.assertEqual(trial(pilot(),threshold="six",code="{3}{R}")["cast"],0)

    def test_station_requires_pilot_and_payment_but_can_tap_a_new_creature(self):
        vessel=spell("ship","{3}",ATTACH)
        self.assertEqual(trial(vessel)["stationed"],0)
        for other in (pilot(power=0),dict(pilot(),mana_cost="{R}")):
            self.assertEqual(trial(vessel,other)["coverage"],0)
        active=trial(vessel,pilot())
        self.assertEqual((active["byNine"],active["byTen"]),(0,1))
        self.assertEqual(active,trial(pilot(),vessel))
        self.assertEqual(trial(vessel,pilot("Whenever this creature becomes tapped, proliferate."))["byNine"],1)
        self.assertEqual(trial(dict(vessel,text=ATTACH.replace("1+","8+")),pilot())["coverage"],0)

    def test_only_legal_charge_abilities_and_existing_counters(self):
        for line in ("{T}: Put a charge counter on this artifact.",
                     "Whenever an opponent casts a spell, proliferate.",
                     "Whenever this creature deals combat damage to a player, proliferate.",
                     "Sacrifice this creature: Put two charge counters on target artifact."):
            self.assertEqual(trial(pilot(line))["sources"],[])
        # A prepared tapper adds one per turn from T4, plus two once at the end.
        self.assertEqual(trial(pilot(TAP),threshold="fifteen")["byTen"],1)
        self.assertEqual(trial(pilot(TAP),threshold="sixteen")["byTen"],0)
        # Creature cast T5 must wait a turn to tap. Only one spell can be cast at a time.
        late=dict(pilot(TAP),mana_cost="{5}")
        self.assertEqual(trial(late,threshold="fourteen")["byTen"],0)
        self.assertEqual(trial(dict(late,text="Haste\n"+TAP),threshold="fourteen")["byTen"],1)

    def test_paid_land_proliferation_cannot_use_its_own_tap_for_mana(self):
        def check(n):
            ability="{"+str(n)+"}, {T}: Proliferate."
            cards=[spell("timer","{4}",CLOCK.replace("twenty","seven")),land("U",98,ability),dict(pilot(),role="commander")]
            return wins.assess(cards,{})["timer"]
        self.assertEqual(check(10)["byTen"],0)
        self.assertEqual(check(9)["byTen"],1)

    def test_no_immediate_payoff_even_when_the_condition_is_possible(self):
        s=snapshot(spell("timer","{4}",CLOCK.replace("twenty","six")))
        before=deepcopy(s)
        x=score.evaluate(s)
        self.assertEqual(s,before)
        self.assertGreater(x["winRequirements"]["timer"]["coverage"],0)
        self.assertNotIn("timer",x["evidence"].get("payoff",[]))
        self.assertNotIn("timer",x["finishWindows"])
        s["cards"][3]["text"]=CLOCK
        y=score.evaluate(s)
        self.assertGreater(x["winCondition"],y["winCondition"])
        self.assertEqual(x["payoffAccess"],y["payoffAccess"])
        s["cards"][3]["text"]=CLOCK.split("\n")[0]
        z=score.evaluate(s)
        self.assertEqual(y["winCondition"],z["winCondition"])
        self.assertEqual(y["power"],z["power"])
