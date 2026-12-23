"""Paid creatures and enchantments supporting lands that scale with the board.

Each bit represents one unchanged opening deal. Build the board before
tapping its land. A paid spell uses an earlier turn, with at most two
spells on that turn and a single test for their combined price. The
chosen line is conservative and does not try every possible cast order.
"""
from functools import lru_cache
from typing import NamedTuple
import re

from . import board_mana, token_batches
from .mana_lands import ANY, FULL, counts


class Play(NamedTuple):
    pos: int
    oid: str
    price: tuple
    permits: int
    bodies: int
    enchantments: int
    target: str


@lru_cache(maxsize=4096)
def _tokens(rule, name, spell):
    """Only unconditional permanent bodies from resolution or self entry."""
    if "creature token" not in rule or re.search(
            r"at (?:the beginning of )?(?:the |your )?next end step|end of combat|"
            r"sacrifice (?:it|them|those tokens)|exile (?:it|them|those tokens)|"
            r"only if|as an additional cost|\btarget\b",rule):
        return 0,0
    names = {name, name.split(",")[0], "this creature", "this permanent",
             "this enchantment", "this artifact"}
    bodies = enchants = 0
    for line in rule.splitlines():
        if " — " in line:
            # Chapters, modal choices and named conditions need evidence
            # beyond the cost of putting this permanent or spell in play.
            continue
        if not spell:
            event = re.match(r"^(?:when|whenever) (.+?) enters(?: or attacks)?, (create .+)$",line)
            if not event or event[1] not in names:
                continue
            line = event[2]
        if not line.startswith("create ") or "for each" in line or "instead" in line:
            continue
        for _,number,per_opponent in token_batches._batches(line,name):
            if not per_opponent:
                bodies += number
                if "enchantment creature token" in line and " and " not in line:
                    enchants += number
    return min(7,bodies),min(7,enchants)


def _play(i,card,price,line,permits):
    types=set(line.split())
    face=(card.get("faces_json") or [card])[0]
    rule=(face.get("oracle_text") or face.get("text") or "").lower()
    name=(face.get("face_name") or card.get("card_name") or "").lower()
    target=""
    if "aura" in types:
        # Do not assume a target on an opponent's board, an already
        # enchanted creature, a specific creature type, or an extra effect.
        enchant=re.search(r"(?m)^enchant (creature(?: you control)?|land|forest)(?: \(.*\))?$",rule)
        if not enchant:
            return None
        target=enchant[1].split()[0]
    bodies,enchants=_tokens(rule,name,bool(types & {"instant","sorcery"}))
    bodies+=int("creature" in types)
    enchants+=int("enchantment" in types)
    if not bodies and not enchants:
        return None
    return Play(i,card["oracleId"],price,permits(line),bodies,enchants,target)


def make_solver(lands, hands, slots, permits, paid, entry, compatible, requirements):
    plays=[p for args in slots if (p:=_play(*args,permits))]
    options={}
    for role in board_mana.SCALING_LANDS:
        def value(p):
            return p.bodies if role==board_mana.CREATURES else p.enchantments
        relevant=[p for p in plays if value(p)]
        # A nonenchantment may serve as a creature target. Only bring
        # these into the schedule when there is a matching Aura.
        if any(p.target=="creature" for p in relevant):
            relevant.extend(p for p in plays if p.bodies and not value(p))
        options[role]=tuple(sorted(relevant,key=lambda p: (
            p.target=="creature", not value(p), -value(p), p.price[0], p.price[1], p.oid, p.pos)))
    ids={r:{p.oid for p in group} for r,group in options.items()}

    @lru_cache(None)
    def legal_land(turn,target,source):
        valid=0
        for j,v in enumerate(lands):
            if j!=source and (target=="land" or target in v.types):
                valid |= entry(j,turn)[0]
        return valid

    @lru_cache(None)
    def deploy(p,turn):
        seen=FULL if p.pos<0 else hands[turn][p.pos]
        return seen & paid(turn,p.price,p.permits)

    @lru_cache(None)
    def together(price,other,permission,turn):
        total=(price[0]+other[0],tuple(sorted(price[1]+other[1])))
        return paid(turn,total,permission)

    @lru_cache(None)
    def compatible_cost(price,first,needs,last,t):
        valid=FULL
        for left,n in requirements(price):
            if left==ANY:
                continue
            for right,missing in needs:
                if left & right != left:
                    valid &= compatible(t,left,n,right,missing,first,last,t-1)
        return valid

    @lru_cache(None)
    def schedule(role,source,t,skip,needs,last,slots_needed):
        creature=role==board_mana.CREATURES
        active=entry(source,t)[0]
        # A fixed creature or enchantment land uses another land drop.
        # Only count it if it can occupy a spare drop in this payment.
        spare=t-1-slots_needed
        bonuses=[]
        if spare>0:
            other=[hands[t][i] for i,v in enumerate(lands) if i!=source and
                   (v.creature if creature else v.enchantment)]
            if other:
                bonuses.extend(counts(other,min(spare,len(other)))[1:])
        group=options[role]
        eligible=[active & compatible_cost(p.price,p.permits,needs,last,t)
                  if p.oid!=skip else 0 for p in group]
        creatures=0
        for turn in range(1,t+1):
            alone=active
            charged=[]
            for i,p in enumerate(group):
                if not eligible[i] or (turn==t and p.price[0]):
                    continue
                hits=eligible[i] & deploy(p,turn)
                if not hits:
                    continue
                if p.target=="creature":
                    hits &= creatures
                elif p.target:
                    hits &= legal_land(turn,p.target,source)
                if not hits:
                    continue
                producing=p.bodies if creature else p.enchantments
                if not producing:
                    # Cast at most one helper in deals lacking a creature.
                    hits &= ~creatures
                    if not hits:
                        continue
                if p.price[0]:
                    # The first payment remains reserved. Check both
                    # spells against the very same land drops and pips.
                    first=hits & alone
                    valid=first
                    for prior,used in charged:
                        both=hits & used
                        if both:
                            pair=both & together(p.price,prior.price,p.permits & prior.permits,turn)
                            valid |= pair
                    # Remove both payments before considering another spell.
                    if valid!=first:
                        charged=[(q,b & ~valid) for q,b in charged if b & ~valid]
                    if first:
                        charged.append((p,first))
                        alone &= ~first
                    hits=valid
                if not hits:
                    continue
                eligible[i] &= ~hits
                if p.bodies:
                    creatures |= hits
                bonuses.extend([hits]*min(producing,7))
        return tuple(counts(bonuses,7))

    has_land = {board_mana.CREATURES:any(v.creature for v in lands),
                board_mana.ENCHANTMENTS:any(v.enchantment for v in lands)}

    def select(role,price,permitted,outputs,skip,source,t):
        color=outputs[0]
        need=len(outputs)
        drops=t-1
        if need>7:
            return 0
        remaining=tuple((u,n-(need if color & u else 0))
                        for u,n in requirements(price) if n>(need if color & u else 0))
        if any(n>drops for _,n in remaining):
            return 0
        needed=max(0,price[0]-need)
        needs=tuple((u,n) for u,n in remaining if u!=ANY)
        # Most lists have no supporting land. Omit irrelevant distinctions
        # so generic and fully covered payments can share the same result.
        if not has_land[role]:
            needed=0
        return schedule(role,source,t,skip if skip in ids[role] else None,needs,
                        permitted if needs else 0,needed)[need]

    return select
