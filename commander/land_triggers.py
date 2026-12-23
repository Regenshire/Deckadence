"""Can a land that requires different names actually make a creature?

Hold that land in the seven and play it first. Draw normally through turn
nine. Include a single funded land permission. No virtual future draws.
"""
from functools import lru_cache
from random import Random
import re

from . import mana_lands as ml
from .resource_roles import rules

_NUMBERS = dict(zip("one two three four five six seven eight nine ten".split(),range(1,11)))
_THRESHOLD = re.compile(
    r"whenever (?:this land or another land you control enters|a land (?:you control enters|enters under your control)), "
    r"if you control (\w+) or more lands with different names, create [^.\n]*creature tokens?\.")
_EXTRA = re.compile(r"^you may play (?:an|one) additional land on each of your turns\.$",re.M)
_REUSE = re.compile(r"^you may play (?:lands|land cards) from your graveyard\.$",re.M)


def threshold(text):
    if "different names" not in text.lower():
        return None
    rule = _THRESHOLD.search(rules(text))
    if not rule:
        return None
    n = rule[1]
    return int(n) if n.isdecimal() and len(n)<3 else _NUMBERS.get(n)


def _front(card):
    face=(card.get("faces_json") or [card])[0]
    return rules(face.get("oracle_text") or face.get("text") or "")


def _helper(text):
    # Only unconditional permissions, never Station, loyalty, level,
    # threshold, cast-from-graveyard costs or an unverified activation.
    if re.search(r"additional cost|cast this spell only|at the beginning of your upkeep, sacrifice|cumulative upkeep|^station\b|: level |^level |class level|^chapter ",text,re.M):
        return None
    return (_EXTRA.search(text) is not None,_REUSE.search(text) is not None)


def measure(cards,lands,tests,requirements):
    conditions={}
    for c in cards:
        key=c["oracleId"]
        if (c["role"]=="main" and key in lands and not lands[key].back_face
                and "different names" in (c.get("text") or "").lower()):
            need=threshold(_front(c))
            if need:
                conditions[key]=need
    if not conditions:
        return {}
    helpers={}
    leaders=[]
    for c,price,_,line,choices in tests:
        if choices or not {"creature","enchantment","artifact"}.intersection(line.split()):
            continue
        modes=_helper(_front(c))
        if not modes or not any(modes):
            continue
        key=c["oracleId"]
        helpers[key]=(requirements(price),*modes)
        if c["role"] in ("commander","partner"):
            leaders.append(key)
    slots=[]
    active={}
    forced=set()
    for c in cards:
        if c["role"]!="main":
            continue
        key=c["oracleId"]
        land=lands.get(key)
        if land and not land.back_face:
            t=_front(c)
            # Do not add land names that immediately leave or consume
            # other lands unless we can model the full exchange.
            unsupported=re.search(r"when [^.\n]*enters, (?:sacrifice |return )",t)
            if not unsupported or land.search or (land.entry=="bounce" and
                    "return a land you control to its owner's hand" in t):
                active[key]=land
                if land.search and "enters, sacrifice it." in t:
                    forced.add(key)
        slots.extend([key]*c["quantity"])
    if len(slots) not in (98,99):
        return {}
    records={}
    for key,need in conditions.items():
        if key not in active:
            continue
        data=_trials(key,need,tuple(sorted(slots)),tuple(sorted(active.items())),
                     tuple(sorted(helpers.items())),tuple(sorted(leaders)),frozenset(forced))
        by6,by7,by8,by9,triggers,fetch,extra,replayed=data
        # A creature without haste first attacks on the following turn.
        # Each earlier trigger can contribute to more of turns 7 through 10.
        coverage=(by6+by7+by8+by9)/4
        records[key]=dict(needed=need,names=len(active),coverage=coverage,bySix=by6,bySeven=by7,byEight=by8,byNine=by9,
                          entries=triggers,fromSearch=fetch,extraDrops=extra,replayed=replayed,trials=ml.TRIALS)
    return records


@lru_cache(maxsize=256)
def _trials(key,need,slots,source_rows,helper_rows,leaders,forced):
    lands=dict(source_rows)
    if len(lands)<need:
        return (0.,)*8
    helpers=dict(helper_rows)
    names=list(lands)
    sources=list(lands.values())
    targets={k:tuple(names[i] for i in ml.targets(sources,land.search))
             for k,land in lands.items() if land.search}
    # A flexible source can only pay one pip. One unit per already
    # established land, excluding mana restricted to certain spells.
    mana={k:l.mana for k,l in lands.items() if l.mana and not l.restrict and not l.search
          and not l.fixed_choice}
    lib=list(slots)
    lib.remove(key)
    rng=Random(438115)
    hits=[0,0,0,0]
    triggers=from_search=bonus=reused=0

    def enter(k):
        nonlocal total
        board.append(k)
        total+=int(len(set(board))>=need)
        if lands[k].entry=="bounce":
            # Resolve a qualifying trigger first. Return a duplicate
            # name when possible. Keep the payoff land on the board.
            choices=[v for v in board if v!=key]
            back=next((v for v in choices if board.count(v)>1),choices[0])
            board.remove(back)
            held.append(back)
        elif k in targets:
            if lands[k].entry=="open" or k in forced:
                search(k)
            else:
                wait.append(k)

    def search(k):
        nonlocal total,from_search
        choices=[v for v in targets[k] if v in pile]
        if not choices:
            if k in forced:
                board.remove(k)
                grave.append(k)
            return
        target=min(choices,key=lambda v:(v in board,v in held,v))
        board.remove(k)
        grave.append(k)
        pile.remove(target)
        board.append(target)
        if len(set(board))>=need:
            total+=1
            from_search+=1

    def drop():
        nonlocal reused
        plays=held+grave if replay else held
        if not plays:
            return False
        # Prefer fresh names. Use a fetch for the threshold entry or
        # later when both it and the target may each trigger the land.
        close=len(set(board))>=need-1
        k=min(plays,key=lambda v:(v in board,(v in targets)!=close,lands[v].entry=="bounce",v))
        if k in held:
            held.remove(k)
        else:
            grave.remove(k)
            reused+=1
        enter(k)
        return True

    for _ in range(ml.TRIALS):
        pile=lib.copy()
        rng.shuffle(pile)
        board=[key]
        held=[]
        wait=[]
        grave=[]
        drawn=list(leaders)
        total=int(need==1)
        extra=replay=False
        for turn in range(1,10):
            for _ in range(7 if turn==1 else 1):
                k=pile.pop()
                if k in lands:
                    held.append(k)
                elif k in helpers:
                    drawn.append(k)
            if turn==1:
                continue
            # Pay before playing a land. Use only the prior board. A
            # replay consumes a land drop even when the fetch finds nothing.
            if drawn and not (extra or replay):
                available=[mana[v] for v in board if v in mana]
                for k in drawn:
                    tests,add,again=helpers[k]
                    if all(sum(bool(m & mask) for m in available)>=n for mask,n in tests):
                        extra,replay=add,again
                        break
            for k in wait:
                search(k)
            wait.clear()
            drop()
            if extra and drop():
                bonus+=1
            if turn>=6 and total:
                hits[turn-6]+=1
        triggers+=total
    return tuple(x/ml.TRIALS for x in (*hits,triggers,from_search,bonus,reused))
