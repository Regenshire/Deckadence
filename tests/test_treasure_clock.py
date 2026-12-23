"""Check Treasure timing with synthetic costs, roles and library positions."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from commander import finish_pace, treasure_clock as tc
from test_mana_base import land, spell


TRIGGER="Whenever a Dwarf you control becomes tapped, create a Treasure token."
COST="Sacrifice five Treasures: Search your library for an artifact or Dragon card, put that card onto the battlefield, then shuffle."
LORD="Other Dwarves you control get +1/+0."
LABEL="Artifact chain with mill outlet"
PAIR=(LABEL,(("leader",),("clock",),("pilot",)))


def dwarf(key="pilot",power="1"):
    return dict(spell(key,"{1}",kind="Artifact Creature — Dwarf"),power=power)


def commander():
    return dict(spell("leader","{1}{R}","\n".join((LORD,TRIGGER,COST)),
                      kind="Legendary Creature — Dwarf",main=False),power="2")


def components():
    return [commander(),spell("clock","{4}",tc._UNTAP),dwarf(),
            spell("vehicle","{0}","Crew 1",kind="Artifact — Vehicle")]


def pool():
    chief,clock,pilot,vehicle=components()
    return dict(leader=tc._leader(chief)[2],clock=tc._spell(clock,"dwarf"),
                pilot=tc._spell(pilot,"dwarf"),vehicle=tc._spell(vehicle,"dwarf"))


class TestTreasureClock(TestCase):
    def test_repeatable_tap_trigger_and_real_search_required(self):
        leader=commander()
        self.assertEqual(tc._leader(leader)[:2],("dwarf",1))
        for wrong in ("a Goblin","a tapped Dwarf","one or more Dwarves"):
            self.assertIsNone(tc._leader(dict(leader,text=leader["text"].replace("a Dwarf",wrong))))
        for wrong in ("Sacrifice four Treasures","Sacrifice five Treasures, {T}","Exile five Treasures"):
            self.assertIsNone(tc._leader(dict(leader,text=leader["text"].replace("Sacrifice five Treasures",wrong))))
        self.assertIsNone(tc._leader(dict(leader,power="*")))

    def test_no_free_targets_with_additional_costs_or_token_text(self):
        for line in ("As an additional cost to cast this spell, discard a card.",
                     "This creature enters tapped.","Cast this spell only during combat."):
            self.assertIsNone(tc._spell(dict(dwarf(),text=line),"dwarf"))
        self.assertIsNone(tc._spell(spell("sword","{1}","Create a 1/1 token with changeling."),"dwarf"))
        self.assertTrue(tc._spell(spell("idol","{1}","Changeling",kind="Kindred Artifact"),"dwarf").member)

    def test_crew_power_includes_lord_bonus_on_other_members_only(self):
        plays=pool()
        plays["vehicle"]=plays["vehicle"]._replace(crew=4)
        def pay():
            return tc._taps(dict(leader=2,pilot=2,vehicle=2),plays,"leader",1,"vehicle",3)
        self.assertEqual(pay(),({"leader","pilot"},2,True,False))
        plays["vehicle"]=plays["vehicle"]._replace(crew=5)
        self.assertEqual(pay(),({"leader","pilot"},2,False,True))

    def test_one_body_cannot_pay_drum_and_land_and_doubling_is_additive(self):
        plays=pool()
        plays["drum"]=plays["vehicle"]._replace(crew=0,action="drum")
        board=dict(leader=1,drum=1)
        self.assertEqual(tc._taps(board,plays,"leader",1,None,1),({"leader"},1,False,False))
        for k in ("a","b"):
            plays[k]=plays["vehicle"]._replace(crew=0,action="double")
            board[k]=2
        self.assertEqual(tc._taps(board,plays,"leader",1,None,1),({"leader"},3,False,False))

    def test_cast_from_hand_or_search_library_for_five_each(self):
        def check(board,tapped,pile,n):
            return tc._searches(board,tapped,pile,n,"clock",{"pilot"})
        self.assertIsNone(check([],[],["clock","pilot"],9))
        self.assertEqual(check([],[],["clock","pilot"],10),2)
        for key,other in (("clock","pilot"),("pilot","clock")):
            self.assertIsNone(check([key],[],[other],4))
            self.assertEqual(check([key],[],[other],5),1)
            self.assertIsNone(check([key],[key],[other],5))
            self.assertIsNone(check([key],[],[],10))
        self.assertEqual(check(["clock","pilot"],[],[],0),0)

    def test_precombat_clock_and_reserved_payment(self):
        def replay(hand,lands,red=True):
            base=SimpleNamespace(color_cost="",fixed_choice=False,minimum_lands=0,
                                 mana=tc.mb.mask("R" if red else "C"),extra=0,restrict="",amount=1)
            t=SimpleNamespace(hand=hand,lands={"red":base,"tap":SimpleNamespace(color_cost="tap")},
                              field=lands,treasure=(),pile=["clock","pilot"],rocks=())
            t.start=lambda price:setattr(t,"ready",lands.copy())
            return tc._replay(t,"leader","clock",{"pilot"},pool(),1,{})
        # The commander can crew immediately, even on its first turn.
        self.assertEqual(replay(["vehicle"],["red","red"]),dict(crew=1,five=5))
        self.assertEqual(replay([],["red","tap"]),dict(land=2,five=6))
        self.assertEqual(replay([],["red","red","tap"]),dict(land=1,five=5))
        self.assertEqual(replay(["vehicle"],["red","tap"],red=False),{})
        self.assertEqual(replay([],["red","red"]),{})

    def test_no_borrowing_mana_from_a_later_rock(self):
        rock=tc._spell(spell("rock","{1}","{T}: Add {C}{C}."),"dwarf")
        spare=tc.paid.Source(tc.mb.mask("C"))
        self.assertEqual(tc._available((),[rock],(spare,spare),1),0)
        self.assertEqual(tc._available((spare,),[rock],(spare,spare),1),1)
        self.assertEqual(tc._available((),[rock],(tc._RESERVED,spare,spare),2),1)

    def test_window_union_uses_same_deals_and_keeps_ordinary_response(self):
        cards=components()+[land("R",96)]
        before=finish_pace._measure(cards,[PAIR],{},[])
        self.assertGreater(before[-1]["treasureSearch"]["added"],0)
        self.assertEqual(before,finish_pace._measure(cards,[PAIR,PAIR],{},[]))
        with patch.object(tc,"study",side_effect=ValueError("incomplete data")):
            control=finish_pace._measure(cards,[PAIR],{},[])
        for row,ordinary in zip(before,control):
            data=row["treasureSearch"]
            self.assertNotIn("treasureSearch",ordinary)
            self.assertEqual(data["ordinary"],ordinary["parts"])
            self.assertEqual(row["parts"],ordinary["parts"]+data["added"])
            self.assertEqual(row["progress"],ordinary["progress"]+data["progress"])
            self.assertEqual(data["loop"],sum(data[k] for k in ("cast","one","two")))
            self.assertEqual(ordinary["response"],row["response"])
            self.assertEqual(row["direct"]+row["search"],row["progress"])
            self.assertEqual(row["routes"][0]["parts"],row["parts"])
            self.assertLessEqual(row["parts"],row["progress"])
            self.assertLessEqual(row["progress"],row["seen"])

    def test_incomplete_route_and_unrelated_decks_skip_replay(self):
        cards=components()+[land("R",96)]
        for plan in (("Direct finish",PAIR[1]),(LABEL,PAIR[1][:2])):
            self.assertNotIn("treasureSearch",finish_pace._measure(cards,[plan],{},[])[-1])
        cards[3]=spell("filler","{0}")
        self.assertNotIn("treasureSearch",finish_pace._measure(cards,[PAIR],{},[])[-1])
