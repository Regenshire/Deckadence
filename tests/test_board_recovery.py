"""A graveyard is populated by observed losses. All costs share physical lands."""
from unittest import TestCase
from unittest.mock import patch

from commander import board_recovery as br, local_scoring
from test_mana_base import deck, land, spell
from test_local_scoring import fixture


def creature(k,code="{1}",text="",kind="Bear",toughness="2",n=1):
    return dict(spell(k,code,text,kind="Creature — "+kind),card_name=k,toughness=toughness,quantity=n)


def recovery(k,text,code="{2}",n=8):
    return dict(spell(k,code,text,kind="Sorcery"),quantity=n)


def measure(*cards,covered=()):
    rows=deck("{2}",*cards)
    return br.measure(rows,rows[:1],set(covered))


DIRECT="Return target creature card from your graveyard to the battlefield."
HAND="Return target creature card from your graveyard to your hand."
MASS="Each player exiles all creature cards from their graveyard, then sacrifices all creatures they control, then puts all cards they exiled this way onto the battlefield."
SAC="Choose two target creature cards in your graveyard. Sacrifice a creature. If you do, return the chosen cards to the battlefield tapped."


class RecoveryTests(TestCase):
    def test_real_losses_and_mana(self):
        def payment(mana,body):
            return measure(land(mana,43),creature("victim",body,n=34),recovery("return",DIRECT,"{W}",15))
        self.assertGreater(payment("UW","{U}")["seven"],.5)
        self.assertEqual(payment("U","{U}")["seven"],0)
        self.assertEqual(payment("W","{U}")["lost"],0)
        self.assertIsNone(measure(land("C",50),recovery("return",DIRECT)))
        self.assertIsNone(measure(land("C",50),creature("late","{6}"),recovery("return",DIRECT)))

    def test_return_to_hand_must_recast(self):
        def rates(text):
            return measure(land("C",56),creature("large","{4}",n=25),recovery("recover",text,"{5}",12))
        d=rates(DIRECT)
        h=rates(HAND)
        self.assertEqual(h["six"],0)
        self.assertTrue(0<h["seven"]<d["seven"])
        self.assertGreater(d["six"],0)
        self.assertLessEqual(d["seven"],d["lost"])

    def test_an_enchantment_pays_its_activation_too(self):
        pay=spell("activate","{3}","{2}{W}, Pay 2 life: "+HAND,kind="Enchantment")
        def scenario(mana):
            return measure(land(mana,59),creature("large","{3}",n=25),dict(pay,quantity=12))
        self.assertEqual(scenario("C")["seven"],0)
        self.assertEqual(scenario("W")["six"],0)
        self.assertGreater(scenario("W")["seven"],0)

    def test_shared_reset_cannot_claim_one_sided_recovery(self):
        x=measure(land("C",42),creature("body",n=36),recovery("shared",MASS))
        self.assertGreater(x["shared"],0)
        self.assertEqual(x["seven"],0)
        self.assertEqual(x["units"],0)
        self.assertTrue(x["cards"]["shared"]["shared"])

    def test_simultaneous_loss_requires_other_body_and_sacrifice(self):
        def attempt(n):
            return measure(land("C",52),creature("victim",n=n),recovery("sac",SAC,n=11))
        self.assertEqual(attempt(1)["seven"],0)
        self.assertEqual(attempt(2)["seven"],0)
        self.assertGreater(attempt(31)["seven"],0)
        self.assertEqual(measure(land("C",45),creature("body",n=36),
                         recovery("sac",SAC,"{B}"))["seven"],0)

    def test_returned_body_lives_and_has_correct_type(self):
        one="Return target nonlegendary creature card from your graveyard to the battlefield with a -1/-1 counter on it."
        zombie="Return all Zombie creature cards from your graveyard to the battlefield tapped, then destroy all Humans."
        for kind,toughness,survives,tribal in (("Bear","1",False,False),("Human Zombie","2",True,False),("Zombie","2",True,True)):
            def success(text):
                x=measure(land("B",37),creature("body",kind=kind,n=38,toughness=toughness),recovery("spell",text))
                return x["seven"]>0
            self.assertEqual(success(one),survives)
            self.assertEqual(success(zombie),tribal)
        for text in ("When this creature attacks, "+DIRECT.lower(),DIRECT+" Exile it at the beginning of the next end step.",
                     "Return target land card from your graveyard to the battlefield.","{T}: "+DIRECT):
            self.assertIsNone(br._action(creature("x",text=text)))

    def test_tribal_self_cast_needs_a_separate_matching_creature(self):
        text="You may cast this card from your graveyard as long as you control a Zombie."
        for kind,works in (("Bear",False),("Zombie",True)):
            x=measure(land("B",44),creature("body",kind=kind,n=31),creature("self","{B}",text,n=10))
            self.assertEqual(x["seven"]>0,works)

    def test_loyalty_and_self_death(self):
        for loyalty,eligible in (("2",False),("3",True)):
            c=dict(spell("walker","{3}","−3: "+DIRECT,kind="Planeswalker"),loyalty=loyalty)
            self.assertEqual(bool(br._action(c)),eligible)
        for toughness,eligible in (("1",False),("2",True)):
            c=creature("body",text="Persist",toughness=toughness)
            self.assertEqual(bool(br._action(c)),eligible)
        x=measure(land("C",45),creature("self",text="Undying",n=24),recovery("a",DIRECT))
        self.assertAlmostEqual(x["seven"],x["lost"])
        self.assertEqual(x["cards"]["a"]["seven"],0)

    def test_overlap_excluded_before_converting_to_slots(self):
        opts={k:br.Action("hand",(1,())) for k in "ab"}
        both=br._report(opts,{"a":[3,7],"b":[3,15]},63,{"a"},99)
        self.assertEqual(both["six"],2/br.ml.TRIALS)
        self.assertEqual(both["seven"],4/br.ml.TRIALS)
        self.assertEqual(both["new"],1/br.ml.TRIALS)
        self.assertAlmostEqual(both["units"],99/14/2/br.ml.TRIALS,places=6)

    def test_archive_order_partner_slots_and_empty_optional_evidence(self):
        rows=deck("{2}",land("W",45),creature("victim",n=28),recovery("a",HAND))
        rows[-1]["quantity"]-=1
        rows.append(dict(rows[0],oracleId="ally",role="partner"))
        x=br.measure(rows,[rows[0],rows[-1]],set())
        self.assertGreater(x["seven"],0)
        self.assertEqual(x,br.measure(rows[::-1],[rows[-1],rows[0]],set()))
        with patch.object(br,"measure",side_effect=ValueError("incomplete optional data")):
            x=local_scoring.evaluate(fixture())
            self.assertIsNone(x["boardRecovery"])
            self.assertGreater(x["power"],0)
