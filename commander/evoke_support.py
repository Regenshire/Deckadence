"""One shared mana pool for successive casts and responses in the same phase."""
from functools import lru_cache
from typing import NamedTuple
from . import mana_lands as ml


class Source(NamedTuple):
    mask: int
    bonus: int=0
    restrict: str=""
    treasure: bool=False


def field(t):
    pool=[Source(m) for m in t.rocks if m]
    for k in t.ready:
        land=t.lands[k]
        if land.fixed_choice:
            continue
        mask=land.mana
        if land.minimum_lands:
            mask=land.threshold_output if len(t.field)>=land.minimum_lands else 0
        # Do not treat a paid filter as a free source.
        if mask or land.extra:
            pool.extend([Source(mask,land.extra,land.restrict)]*land.amount)
    pool.extend(Source(m,treasure=True) for m in t.treasure)
    return tuple(pool)


@lru_cache(maxsize=8192)
def _accepts(line,restriction):
    words=set(line.split())
    return any(set(r.split()).issubset(words) for r in restriction.split(" or ") if r)


@lru_cache(maxsize=16384)
def pay(pool,price,line):
    """Return the remaining sources on success, including the empty tuple.

    Match every colored pip before spending generic mana. A restricted
    source with an ordinary colorless mode retains that mode on other casts.
    """
    n,pips=price
    if n>len(pool) or n<len(pips):
        return
    if not n:
        return pool
    outputs=[s.mask | (s.bonus if s.bonus and _accepts(line,s.restrict) else 0) for s in pool]
    # Prefer narrow sources and preserve one-shot mana when possible.
    order=sorted((j for j,m in enumerate(outputs) if m),key=lambda j:(
        pool[j].treasure, bool(pool[j].mask),bool(outputs[j]&31),outputs[j].bit_count(),j))
    if len(order)<n:
        return
    assigned={}
    def match(pip,seen):
        for j in order:
            if j in seen or not (outputs[j]&pip):
                continue
            seen.add(j)
            if j not in assigned or match(assigned[j],seen):
                assigned[j]=pip
                return True
        return False
    if not all(match(pip,set()) for pip in pips):
        return
    for j in order:
        if len(assigned)==n:
            break
        assigned.setdefault(j,ml.ANY)
    return tuple(s for j,s in enumerate(pool) if j not in assigned)


def support(text,member):
    """Only effects that can be paid for and tracked from Oracle text."""
    if "if a permanent entering causes a triggered ability of a permanent you control to trigger, that ability triggers an additional time." in text:
        return "entry"
    if (f"if a triggered ability of another {member} you control triggers, it triggers an additional time." in text or
        ("choose a creature type" in text and
         "if a triggered ability of another creature you control of the chosen type triggers, it triggers an additional time." in text)):
        return "tribe"
    if "creature spells of the chosen type cost {2} less to cast." in text and "choose a creature type" in text:
        return "incubator"
    if ("you may exile a nonland card from your hand" in text and
        "spells you cast that share a card type with the exiled card cost {2} less to cast." in text):
        return "imprint"
    if "creature spells you cast cost {2} less to cast." in text and "creatures you control get -1/-1." in text:
        return "shrink"
    if text=="sacrifice a creature: add {c}{c}.":
        return "doubleAltar"
    if text=="sacrifice a creature: add one mana of any color.":
        return "singleAltar"
    if ("exile a creature you control: add x mana of any one color, where x is 1 plus the exiled creature's mana value." in text
            and "spend this mana only to cast creature spells." in text):
        return "exile"
    if text.startswith("whenever a creature enters, you may add an amount of {c} equal to the number of creatures you control that share a creature type with it."):
        return "resonance"
    if text.startswith("as an additional cost to cast this spell, sacrifice a creature.") and (
            "add an amount of {b} equal to the sacrificed creature's mana value." in text or
            "add x mana in any combination of {b} and/or {r}, where x is the sacrificed creature's mana value." in text):
        return "ritual"
    if "counter target noncreature spell." in text or text.startswith("counter target spell."):
        return "freeGuard" if "if you control a commander, you may cast this spell without paying its mana cost." in text else "counter"
    if "if you control a commander, you may cast this spell without paying its mana cost." in text and "you may choose new targets for target spell or ability." in text:
        return "redirect"
    if "{t}: add two mana in any combination of colors." in text and f"spend this mana only to cast {member} spells" in text:
        return "kindMana"
    return ""


class Board:
    def __init__(self,colors):
        self.colors=set(colors)
        self.active=set()
        self.paid=[]
        self.tribe=0
        self.entry=0
        self.discount=0
        self.other_creature=False
        self.tap=()
        self.member_count=1

    def add(self,face,key=None):
        if key is not None:
            self.paid.append(key)
        role=face.event.support
        self.active.add(role)
        self.tribe+=role=="tribe"
        self.entry+=role=="entry"
        self.colors.update(face.event.colors)
        self.discount+=2*(role in ("incubator","shrink","imprint"))
        self.other_creature|="creature" in face.line.split()
        self.member_count+=int(face.member or role=="tribe")
        if role=="kindMana":
            self.tap+=(Source(0,31,face.event.tribe),)*2

    def reduction(self,face):
        if "creature" not in face.line.split():
            return 0
        return self.discount-2*("incubator" in self.active and not face.member)

    @property
    def copy_count(self):
        # A tribe multiplier sees the nontoken sacrifice. Additional
        # evoke triggers cannot sacrifice the same original twice.
        return 1+self.tribe

    @property
    def entry_count(self):
        return 1+self.tribe+self.entry


def defended(hand,faces,pool,board):
    """One instant destroying the commander while the creature spell is on the stack."""
    for k in hand:
        f=faces[k]
        role=f.event.support
        if role=="freeGuard" or (role=="redirect" and board.other_creature):
            return True
        if role=="counter" and f.price and pay(pool,f.price,f.line) is not None:
            return True
    return False
