"""Verify physical artifact thresholds separately from repeatable conversion."""
from copy import deepcopy
from unittest import TestCase

from commander import artifact_finish as af, competitive, local_scoring as score, win_requirements as wins
from test_mana_base import land, spell
from test_win_requirements import snapshot

AURA=("Enchant artifact you control\nAt the beginning of your upkeep, create a token that's a copy "
      "of enchanted artifact. Then if you control eight or more artifacts with the same name as one another, you win the game.")
TOTAL="At the beginning of your upkeep, if you control thirty or more artifacts, you win the game."
LOOP=["Infinite artifact tokens","Infinite tapped Treasure tokens","Put all artifact cards from your library onto the battlefield"]
BRIDGE=("Creatures you control are every creature type. The same is true for creature spells you control "
        "and creature cards you own that aren't on the battlefield.")
SEARCH="Sacrifice five Treasures: Search your library for an artifact or Dragon card, put that card onto the battlefield, then shuffle."


def aura(text=AURA,cost="{2}{U}{U}"):
    return spell("goal",cost,text,kind="Enchantment — Aura")


def leader(text="",kind="Creature",cost="{1}"):
    return spell("leader",cost,text,kind=kind,main=False)


def sample(c=None,commander=None,colors="U",kind="Land"):
    return wins.assess([commander or leader(),land(colors,98,kind=kind),c or aura()],{})["goal"]


def chain():
    cards=[leader(SEARCH),spell("frame","{4}"),spell("pilot","{1}"),spell("types","{4}",BRIDGE),
           spell("finish","{2}{R}{R}","Treasure Hunter — "+TOTAL,kind="Legendary Creature — Citizen"),land("R",95)]
    for card in cards:
        card["card_name"]=card["oracleId"]
    line=dict(results=LOOP,pieces=[dict(oracleId=k) for k in ("leader","frame","pilot")])
    return cards,dict(included=[line])


class TestArtifacts(TestCase):
    def test_copy_is_before_check_and_activation_is_not_immediate(self):
        # Deploy an artifact on T1 and attach on T4. Six upkeeps through T10.
        self.assertEqual(sample(commander=leader(kind="Artifact Creature"))["coverage"],0)
        goal=aura(AURA.replace("eight","seven"))
        x=sample(goal,leader(kind="Artifact Creature"))
        self.assertEqual((x["byNine"],x["byTen"],x["coverage"]),(0,1,.25))
        for lead in [leader(),leader(kind="Legendary Artifact Creature"),
                     leader("Shroud",kind="Artifact"),leader("Protection from blue",kind="Artifact")]:
            self.assertEqual(sample(goal,lead)["cast"],0)
        self.assertEqual(sample(goal,leader(kind="Artifact"),colors="R")["cast"],0)

    def test_trigger_and_plain_artifact_counts_are_different(self):
        investigate=leader("At the beginning of your upkeep, investigate.")
        case=sample(commander=investigate)
        self.assertEqual((case["bySeven"],case["copied"]),(1,1))
        # A pile of differently named rocks cannot supply a winning name.
        self.assertIsNone(af._group({"rock":5,"a":1,"b":1,"c":1},set(),False))
        self.assertEqual(af._group({"rock":5,"Clue":5},{"rock","Clue"},True),"Clue")
        self.assertEqual(sample(commander=leader(),kind="Legendary Artifact Land")["cast"],0)
        total=spell("goal","{1}",TOTAL.replace("thirty","seven"),kind="Creature")
        y=sample(total,kind="Artifact Land")
        self.assertEqual((y["bySeven"],y["byEight"]),(0,1))
        self.assertEqual(sample(total)["coverage"],0)

    def test_own_upkeep_trigger_cannot_retroactively_meet_an_intervening_if(self):
        # The leader is cast on T1. Investigate T2 through T7. The
        # sixth Clue satisfies the check for the first time on T8.
        lead=leader("At the beginning of your upkeep, investigate.")
        total=spell("goal","{2}",TOTAL.replace("thirty","six"),kind="Creature")
        x=sample(total,lead)
        self.assertEqual((x["bySeven"],x["byEight"]),(0,1))

    def test_no_assumed_theft_and_attacker_survives(self):
        tx="Flying, trample\nWhenever this creature deals combat damage to a player, gain control of all artifacts that player controls.\n"+TOTAL
        s=snapshot(dict(spell("fly","{4}{R}{R}",tx,kind="Creature"),power="6"))
        s["cards"][3]["keywords"]=["Flying","Trample"]
        before=deepcopy(s)
        result=score.evaluate(s)
        self.assertEqual(before,s)
        check=result["winRequirements"]["fly"]
        self.assertEqual(check["needed"],30)
        self.assertTrue(check["theft"])
        self.assertFalse(check["supported"])
        self.assertIn("fly",result["evidence"]["beater"])
        self.assertIn("fly",result["evidence"]["payoff"])
        self.assertNotIn("fly",result["evidence"].get("alternate",[]))
        self.assertNotIn("fly",result["finishWindows"])

    def test_energy_needs_paid_permanents_and_spends_three(self):
        pay=leader("Pay {E}{E}{E}: Create a tapped 3/3 colorless Robot artifact creature token.",kind="Enchantment")
        def check(n):
            source=spell("source","{U}","When this artifact enters, you get "+"{E}"*n+".")
            # Several actual copies to exercise the combination. A
            # one-energy cast is not enough until the third one enters.
            return wins.assess([pay,dict(source,quantity=35),land("U",63),aura()],{})["goal"]
        self.assertGreater(check(3)["robots"],check(1)["robots"])
        self.assertEqual(check(0)["robots"],0)
        self.assertEqual(check(3)["byTen"],check(3)["copied"]+check(3)["another"])

    def test_setup_and_legal_search_chain(self):
        cards,cat=chain()
        note=wins.assess(cards,cat)["finish"]
        self.assertEqual(note["chain"]["setup"],["types"])
        self.assertFalse(note["supported"])
        self.assertEqual(competitive._upkeep_outlets(cards,{"leader","pilot","frame"}),{"types","finish"})
        for change in [dict(wrongZone=True),dict(setupRequirement={"count":3}),dict(requires=["other"]),
                       dict(prerequisites=["You have cast three spells."]),dict(results=LOOP[:2]),
                       dict(pairType="opponent"),dict(missing={"pilot":1})]:
            v=wins.assess(cards,dict(included=[dict(cat["included"][0],**change)]))
            self.assertNotIn("chain",v["finish"])
        for i in range(4):
            self.assertNotIn("chain",wins.assess(cards[:i]+cards[i+1:],cat)["finish"])
        # Type-changing battlefield text alone cannot change a library card.
        cards[3]["text"]=BRIDGE.split(".")[0]+"."
        self.assertNotIn("chain",wins.assess(cards,cat)["finish"])
        cards[4]["type_line"]="Creature — Dragon"
        self.assertEqual(wins.assess(cards,cat)["finish"]["chain"]["setup"],[])

    def test_mill_outlet_needs_real_repeatable_search_on_a_piece(self):
        cards,cat=chain()
        mill=spell("grinder","{2}","{T}, Sacrifice an artifact: Target player mills three cards.\n"
                   "Whenever an artifact enters, you may untap this artifact.")
        cards[3]=dict(mill,card_name="grinder")
        def routes():
            return [p["kind"] for p in competitive._paths(dict(cards=cards,combos=cat),cards[1:])]
        self.assertEqual(routes(),["Artifact chain with mill outlet"])
        for bad in ("",SEARCH+" Activate only once each turn.",SEARCH.replace("onto the battlefield","into your hand"),
                    "{2}, "+SEARCH,SEARCH.replace("artifact or Dragon","Dragon")):
            cards[0]["text"]=bad
            self.assertEqual(routes(),[])
        cards[0]["text"]=SEARCH
        cat["included"][0]["results"]=[LOOP[0],LOOP[2]]
        self.assertEqual(routes(),[])
        cards[0]["text"]=SEARCH.replace("five Treasures","two artifacts").replace(" or Dragon","")
        self.assertEqual(routes(),["Artifact chain with mill outlet"])

    def test_legal_library_or_cast_fallback_and_no_permutation_bonus(self):
        cards,cat=chain()
        paths=competitive._paths(dict(cards=cards,combos=cat),cards[1:])
        self.assertEqual(len(paths),1)
        selected=[paths[0]["kind"]]
        x=af.outlet_access(cards,paths,selected)
        self.assertTrue(0<x["search"]<x["fraction"])
        self.assertEqual(x["fraction"],x["search"]+x["cast"])
        self.assertEqual(x,af.outlet_access(cards[::-1],paths*2,selected))
        cards[-1]=land("U",95)
        y=af.outlet_access(cards,paths,selected)
        self.assertLess(y["fraction"],x["fraction"])
        self.assertIsNone(af.outlet_access(cards,paths,["Direct win"]))
