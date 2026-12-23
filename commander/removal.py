"""Which printed ability can actually interact with an opposing permanent?

This refines existing spot-interaction tags. Keep uncertain tags visible,
but require an identified route for immediate and cheap-answer credit.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from math import comb
import re

from . import finish_windows, mana_base, saga_timing, spell_modes

# Look for the effect before inspecting its costs. A mana ability or an
# unrelated draw/recursion mode on the same permanent is not the removal.
_EFFECT = re.compile(
    r"\b(?:destroy|exile|return) (?:up to )?(?:(?:one|two|three|four|six|another|x|any number of) )?"
    r"(?:other )?target (?![^.\n]*(?:from (?:your|a|an opponent.s) graveyard|creature card\b))"
    r"(?!(?:spell|card|opponent|player)\b)[^.\n]*(?:(?:creature|artifact|enchantment|permanent|land|planeswalker|battle|aura)s?\b|or zombie\b)|"
    r"\b(?:destroy|exile|return) (?:those|that|the chosen|all) (?:permanent|creature|artifact|enchantment)s?\b|"
    r"\bexile enchanted creature|(?:owner of [^.\n]*target|target [^.\n]*owner) [^.\n]*(?:shuffles?|puts? it on)|"
    r"\bdamage (?:equal to [^.\n]*? )?(?:divided [^.\n]*?among|to) (?:each of )?(?:up to )?"
    r"(?:any target|(?:one|two|three|x|any number of) (?:or two |or three )?targets?|one, two, or three targets|"
    r"(?:another )?target [^.\n]*(?:permanent|creature|planeswalker)|each (?:other )?creature|"
    r"the player or planeswalker|that player or a planeswalker|that creature|those creatures)|"
    r"target creature\. its owner shuffles|creature.s owner shuffles it|\bexile them until|"
    r"that creature gets -|\bannihilator \d+|their owners shuffle them into their libraries instead|"
    r"\bfights? (?:another |up to one (?:other )?)?target|\bcreatures fight each other|\btarget [^.\n]* (?:gets [+-][\dx]+/-|becomes a treasure)|"
    r"\bput [^.\n]*(?:-1/-1|stun|bribery) counters? on [^.\n]*target|\bremove [^.\n]*counters? from (?:another )?target|"
    r"\b(?:opponents?|players?|controller|they|he or she) [^.\n]*?sacrifices? |\b(?:opponent|player) sacrifices? |"
    r"\b(?:opponent|player) returns (?:a |each )|\bput target [^.\n]* on (?:the )?(?:bottom|top)|"
    r"\bgains? control of target|\b(?:tap|turn) (?:up to one )?target creature|"
    r"target [^.\n]*(?:phases out|then it phases out)|\benchanted (?:creature|permanent) [^.\n]*"
    r"(?:loses all|is a colorless|gets -|doesn.t untap|can.t attack you)|"
    r"target creatures? [^.\n]*\. [^.\n]*(?:they fight|deals? [^.\n]*damage to (?:it|each of them)|loses all abilities)|"
    r"choose target [^.\n]*\. [^.\n]*gain control of")
_MANA = re.compile(r"(?:\{(?:\d{1,2}|[wubrgcx]|[wubrg]/[wubrg])\})+")
_SELF_HASTE = re.compile(r"(?:^|\n|, )haste(?:$|\n|, | \()")
_NARROW = re.compile(r"damage (?:equal to [^.\n]*? )?to (?:the player or planeswalker|that player or a planeswalker|"
                     r"target (?:opponent|player) or planeswalker|target planeswalker)")
_LOYALTY = re.compile(r"^[+−-]?\d+$")
_ROMAN = re.compile(r"^(i{1,3}|iv|v)(?:, [iv]+)* — ")
_RULE = re.compile(r"^(?:[^:.\n]*? — )?([^:.\n]+): (.*)$")


@dataclass(frozen=True)
class Removal:
    face: int
    kind: str
    label: str
    rule: str
    price: int | None
    fee: int = 0
    wait: bool = False
    delay: int = 0
    instant: bool = False
    immediate: bool = False
    x: bool = False
    land_only: bool = False
    limited: bool = False
    note: str = ""

    @property
    def total(self):
        if self.price is None:
            return None
        return self.price+self.fee

    @property
    def first(self):
        if self.price is None or self.kind in ("condition","loyalty","optional","unknown"):
            return None
        if self.kind=="land":
            return max(1+self.delay,self.fee)
        if self.delay:
            return max(1,self.price)+self.delay
        if self.wait:
            return max(2,self.price+1,self.fee)
        return max(1,min(self.price+self.fee, max(self.price+1,self.fee)))


def _amount(symbols):
    amount = mana_base.cost(symbols.upper().replace("{X}","{1}"))
    return amount[0] if amount else None


def _rules(text):
    # Retain the printed activation for each bullet under a paid choice.
    prefix = ""
    for raw in text.splitlines():
        rule = re.sub(r"\s*\([^()]*\)", "", raw).strip()
        if rule.startswith("•"):
            yield prefix+rule.lstrip("• ")
            continue
        prefix = ""
        if rule.endswith(" —") and ": Choose " in rule:
            prefix = rule.split(": ",1)[0]+": "
        if rule:
            yield rule


def _activation(row,match,text,types):
    payment = match[1]
    if _LOYALTY.fullmatch(payment):
        return replace(row,kind="loyalty",label="Loyalty ability",note="Check available loyalty")
    parts = payment.split(", ")
    tap = "{t}" in parts
    mana = [part for part in parts if _MANA.fullmatch(part)]
    other = [p for p in parts if p not in mana and p!="{t}"]
    if any(not p.startswith(("pay ","remove ","sacrifice ","discard ","exile ","reveal ")) for p in other):
        return replace(row,kind="condition",label="Additional cost")
    values = [_amount(m) for m in mana]
    if None in values:
        return replace(row,kind="unknown",label="Unpriced activation",price=None)
    fee = sum(values)
    if "discard this card" in other:
        return replace(row,kind="discard",label="Discard from hand",price=fee,
                       immediate=True,instant=True)
    land = "land" in types
    creature = "creature" in types
    wait = bool(tap and (creature and not _SELF_HASTE.search(text) or "enters tapped" in text))
    note = ""
    if land:
        # The source cannot tap for mana and pay its own tap cost.
        fee += int(tap)
        note = "Includes the land itself" if tap else "Requires the land in play"
    if "this ability costs" in row.rule.lower():
        note = "Before any cost reduction"
    if "boast —" in row.rule.lower():
        return replace(row,kind="condition",label="Requires an attack",fee=fee)
    if "pay " in payment and "life" in payment:
        return replace(row,kind="condition",label="Life payment required",fee=fee)
    delay = 0
    charges = re.search(r"remove (one|two|three|four) charge counters? from this artifact",payment)
    if charges and tap and re.search(r"(?m)^\{t\}: put a charge counter on this artifact\.",text):
        delay = ("one","two","three","four").index(charges[1])+1+int(wait)
        note = "One charge per turn before using the removal ability"
    if "remove" in payment and "counter" in payment and not delay and not re.search(
            r"enters with (?:x|a|one|two|three|four) [^.\n]*counter",text):
        return replace(row,kind="condition",label="Needs counters",fee=fee)
    return replace(row,kind="land" if land else "activation",fee=fee,wait=wait,
                   price=0 if land else row.price,delay=delay or int(land and wait),note=note,
                   label="Land ability" if land else "Activated ability",x=row.x or "{x}" in payment)


def _route(rule,text,types,code,price):
    lower = rule.lower()
    activation = None if '"' in lower.split(": ",1)[0] else _RULE.match(lower)
    clause = activation[2] if activation else lower
    if re.match(r"whenever (?:a player|an opponent) sacrifices? ",clause):
        clause = clause.partition(", ")[2]
    if not _EFFECT.search(clause):
        return None
    if re.search(r"(?:exile|destroy|return) target (?:nonland )?(?:permanent|creature|artifact) you control\b",clause):
        return None
    land_only = bool(re.search(r"(?:destroy|exile|return) target (?:nonbasic |basic )?land\b",clause))
    narrow = bool(_NARROW.search(clause) and "target creature" not in clause and "any target" not in clause)
    row = Removal(0,"spell","Removal spell",rule,price,x="{X}" in code,
                  land_only=land_only,limited=narrow or land_only)
    if (re.search(r"(?:each opponent|that player|its controller) may sacrifice ",clause)
            or "faces a villainous choice" in clause and "or you create" in clause):
        return replace(row,kind="optional",label="Opponent can decline")
    # A zero-kick entry that can select zero targets is not an answer.
    if "up to x targets" in clause and re.search(r"where x is the number of times [^.\n]* kicked",clause):
        kick = re.search(r"(?m)^multikicker ((?:\{[^}]+\})+)",text)
        extra = _amount(kick[1]) if kick and _MANA.fullmatch(kick[1]) else None
        if price is None or extra is None:
            return replace(row,kind="unknown",label="Requires a kick",price=None)
        return replace(row,kind="entry",price=price+extra,immediate=True,
                       label="Kicked on entry",note="Includes one kick for one target")
    if activation:
        return _activation(row,activation,text,types)
    if re.search(r"(?m)^aftermath\b",text):
        return replace(row,kind="condition",label="Cast from the graveyard")
    if lower.startswith("when this creature is turned face up"):
        turn = re.search(r"(?m)^(?:mega)?morph ((?:\{[^}]+\})+)",text)
        if turn and _MANA.fullmatch(turn[1]) and (fee:=_amount(turn[1])) is not None:
            return replace(row,kind="morph",label="Turn face up",price=3,fee=fee,
                           note="Cast face down, then turn face up")
    if lower.startswith(("when this creature enters","when this creature leaves the battlefield")):
        evoke = re.search(r"(?m)^evoke ((?:\{[^}]+\})+)",text)
        if evoke and _MANA.fullmatch(evoke[1]) and (cost:=_amount(evoke[1])) is not None:
            return replace(row,kind="evoke",label="Evoke",price=cost,immediate=True,
                           note="Sacrifice the creature on entry")
    if "when you cycle this card" in lower:
        cycle = re.search(r"(?m)^cycling ((?:\{[^}]+\})+)",text)
        if cycle and _MANA.fullmatch(cycle[1]):
            return replace(row,kind="cycling",label="Cycling from hand",price=_amount(cycle[1]),x="{x}" in cycle[1],
                           immediate=True,instant=True)
    if chapter := _ROMAN.match(lower):
        delay = ("i","ii","iii","iv","v").index(chapter[1])
        return replace(row,kind="chapter",label="Chapter "+chapter[1].upper(),delay=delay,
                       immediate=not delay,note="One chapter per turn" if delay else "")
    if re.match(r"^(?:[^.\n]* — )?when(?:ever)? [^.\n]*?(?: enters(?: the battlefield)?|you unlock this door|you cast this spell)(?:[, ]|$)",lower):
        if re.match(r"^whenever (?:another |a |an |one or more )",lower):
            return replace(row,kind="condition",label="Triggered ability")
        return replace(row,kind="entry",label="On unlock" if "unlock this door" in lower else
                       "On cast" if "cast this spell" in lower else "On entry",
                       instant=bool(re.search(r"(?m)^(?:[\w ]+, )*flash(?:$|,| \()",text)),immediate=True)
    if (re.search(r"^(?:[^.\n]* — )?(?:at the beginning|when(?:ever)? |if |as long as )",lower)
            or "whenever " in lower or "when you do," in lower or "damage from a creature source is prevented" in lower):
        return replace(row,kind="condition",label="Triggered or conditional effect")
    if "annihilator " in lower:
        return replace(row,kind="condition",label="Requires an attack")
    if "aura" in types and lower.startswith("enchanted "):
        return replace(row,kind="entry",label="Aura",immediate=True,
                       instant=bool(re.search(r"(?m)^flash\b",text)))
    if "instant" in types or "sorcery" in types:
        return replace(row,instant="instant" in types,immediate=True)
    return replace(row,kind="condition",label="Requires setup")


@lru_cache(maxsize=4096)
def _face(text,line,code,mv):
    types = line.lower().split()
    price = _amount(code) if code else None
    if price is None and isinstance(mv,(int,float)) and 0<=mv<=100 and code and "{X}" not in code:
        price = int(mv)
    rules = _rules(text)
    choices = spell_modes.spree(dict(text=text,mana_cost=code))
    if choices is not None:
        rules = (m.effect for m in choices)
        prices = {m.effect:m.value for m in choices}
    else:
        prices = {}
    rows = []
    for rule in rules:
        row = _route(rule,text.lower(),types,code,prices.get(rule,price))
        if row:
            rows.append(row)
    return tuple(rows)


def _priority(row):
    return (row.kind=="optional",row.limited,not row.immediate,not row.instant,
            row.first is None,row.total if row.total is not None else 100)


def missing_tag(card):
    """Recover explicit chapter removal and lasting theft missed by role tags."""
    if "Saga" in card.get("type_line","").split():
        first = saga_timing.chapter(card)
        if first and first["removal"]:
            return True
    if "gain control of target " not in (card.get("text") or "").lower():
        return False
    route = removal(card)
    if not route:
        return False
    effect = route.rule.lower()
    target = effect.partition("gain control of target ")[2].split(".")[0].split(" for as long as ")[0]
    return (bool(re.search(r"\b(?:creature|artifact|equipment|permanent|planeswalker|enchantment|land)\b",target))
            and "until " not in effect and not re.search(r"\b(?:you own|you control|spell|ability)\b",target)
            and not re.search(r"opponent gains? control|target (?:player|opponent) gains?",effect))


def removal(card):
    """One physical slot, using a castable face that supplies the interaction."""
    faces = card.get("faces_json")
    if not isinstance(faces,(tuple,list)) or not faces:
        faces = [card]
    if card.get("layout") not in ("split","adventure","modal_dfc"):
        faces = faces[:1]
    candidates = []
    for index,face in enumerate(faces):
        if not isinstance(face,dict):
            continue
        text = face.get("oracle_text") or face.get("text") or ""
        for route in _face(text,face.get("type_line") or "",face.get("mana_cost") or "",face.get("mana_value")):
            candidates.append(replace(route,face=index))
    if not candidates:
        return None
    return min(candidates,key=_priority)


@lru_cache(maxsize=1024)
def land_available(size,lands,copies,need,wait,turn,opening=7):
    """The removal land is one of the lands drawn, not an extra spell.

    If it must untap, the final draw cannot be the only copy. Drop it
    first when possible, then use the other drops for the activation.
    """
    draws = opening+turn
    spells = size-lands
    if turn<max(need,1+int(wait)) or draws>size or not 0<copies<=lands<=size:
        return 0.
    hits = 0
    for k in range(max(1,need,draws-spells),min(draws,lands)+1):
        ways = (comb(lands,k)-comb(lands-copies,k))*draws
        if wait:
            ways -= copies*comb(lands-copies,k-1)
        hits += ways*comb(spells,draws-k)
    return hits/(draws*comb(size,draws))


def estimates(cards,actions,size,lands,turns):
    """First-use windows, conditional on targets and non-mana costs."""
    result = []
    for oid,info in actions.items():
        if info["first"] is None:
            continue
        indices = [i for i,c in enumerate(cards) if c.get("oracleId")==oid and c.get("role")=="main"]
        if not indices:
            continue
        qty = sum(cards[i]["quantity"] for i in indices)
        if info["kind"]=="land":
            chances = [land_available(size,lands,qty,info["fee"],info["wait"],t) for t in turns]
        else:
            chances = [finish_windows.available(size,lands,qty,info["price"],info["fee"],info["wait"],
                       t-info["delay"]) if t>=info["first"] else 0. for t in turns]
        result.append(dict(index=indices[0],chances=chances,**info))
    return sorted(result,key=lambda r:(r["first"],r["index"]))
