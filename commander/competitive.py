"""Competitive access for the local score. Uses only the cards and rules of this deck.

The first ten library cards in multiplayer (opening seven plus three draws).
These are opportunity counts. A card being visible does not pay its costs or
guarantee any priority window. This cannot create a physical combo pair.
"""
from collections import Counter
from functools import lru_cache
from math import comb
import re

from . import artifact_finish, engine_routes, opening_mana, board_mana, win_outlets, mana_base, mana_lands


# Each 16-bit block records reachable subsets of the four ordinary roles.
# Additional blocks track a pending source, a payment, or the partial board
# needed by that source. Once one accelerator is funded there is no need to
# track another in the same assignment.
_PAIRS=((16,32,1),(64,128,3),(256,512,5))
_BOARDS=((1024,2048,7),(4096,8192,11),(16384,32768,15))
_ARTIFACT_SOURCE, _ARTIFACT_SPELL = 65536,131072
_WAIT_SPELL, _WAIT_LAND = 16*19,16*20
_ALL_BLOCKS=sum(1<<(16*i) for i in range(21))
_MANA_FLAGS={board_mana.AMBER:_PAIRS[2],board_mana.METAL:_BOARDS[0],
             board_mana.CREATURES:_BOARDS[1],board_mana.ENCHANTMENTS:_BOARDS[2]}


@lru_cache(maxsize=65536)
def _add(state,group):
    """All transitions read the same old state, so no slot does two jobs."""
    out=state
    for bit,mask in ((1,0x5555),(2,0x3333),(4,0x0f0f),(8,0x00ff)):
        if group & bit:
            out |= (state & (mask*_ALL_BLOCKS)) << bit
    # Artifact-only mana needs a spell to spend it on. Casting the
    # progress card itself is legal. Unlike imprint, nothing is discarded.
    # Include the ordinary transitions too, without assigning two ordinary
    # roles to a single slot.
    if group & _ARTIFACT_SPELL:
        out |= ((out>>_WAIT_SPELL) & 0x5555)<<1
        out |= (out & 0x5555)<<_WAIT_LAND
    if group & _ARTIFACT_SOURCE:
        out |= ((state>>_WAIT_LAND) & 0x5555)<<1
        out |= (state & 0x5555)<<_WAIT_SPELL
    free=state & 0x5555
    for source,payment,i in _PAIRS:
        if group & source:
            out |= free << (16*i)
            out |= ((state >> (16*(i+1))) & 0x5555) << 1
        if group & payment:
            out |= free << (16*(i+1))
            out |= ((state >> (16*i)) & 0x5555) << 1
    for source,payment,i in _BOARDS:
        # Pending blocks are source only, one permanent, two permanents,
        # and source plus one permanent, respectively.
        if not group & (source|payment):
            continue
        a=16*i
        one=(state >> (a+16)) & 0x5555
        if group & source:
            out |= (free << a) | (one << (a+48))
            out |= ((state >> (a+32)) & 0x5555) << 1
        if group & payment:
            out |= (free << (a+16)) | (one << (a+32))
            out |= ((state >> a) & 0x5555) << (a+48)
            out |= ((state >> (a+48)) & 0x5555) << 1
    # A funded subset dominates all unfunded states for those same roles.
    return out & ~(((out>>1) & 0x5555)*_ALL_BLOCKS)


@lru_cache(maxsize=2048)
def _joint(counts, draws, fourth=False, initial=1):
    """Exact without-replacement probability from anonymous slot counts."""
    complete=1<<(15 if fourth else 7)
    # Pack the count polynomial by cards drawn into one integer. A field
    # fits even the largest possible coefficient, so addition and shifting
    # are exact. No simulation or per-deal iteration is needed here.
    size=sum(n for _,n in counts)
    width=comb(size,min(draws,size//2)).bit_length()
    limit=(1<<(width*(draws+1)))-1
    ways={initial:1}
    for group,n in counts:
        if not n:
            continue
        factors=tuple(comb(n,q)<<(width*q) for q in range(min(n,draws)+1))
        nxt=Counter()
        for state,poly in ways.items():
            for q,factor in enumerate(factors):
                target=_add(state,group) if state!=complete else complete
                if target & complete:
                    target=complete
                if target==state:
                    nxt[state]+=(poly*sum(factors[q:]))&limit
                    break
                nxt[state]+=(poly*factor)&limit
                state=target
        ways={s:w for s,w in nxt.items() if w}
    return (ways.get(complete,0)>>(width*draws))/comb(size,draws)


def _conditions(library,acceleration):
    pregame,discard,imprint=set(),set(),set()
    for c in library:
        oid=c["oracleId"]
        if oid not in acceleration:
            continue
        rule=_text(c)
        if opening_mana.pregame_land(rule):
            pregame.add(oid)
        elif opening_mana.discard_land(rule):
            discard.add(oid)
        elif opening_mana.imprint(rule):
            imprint.add(oid)
    return pregame,discard,imprint


def _artifact_use(card):
    # The early window permits up to two additional ordinary land drops.
    # Check the actual front spell. A cheap artifact with just one generic
    # symbol cannot take advantage of a multi-mana tap.
    line,text,code=mana_base._front(card)
    if "artifact" not in line.split() or "as an additional cost" in text:
        return False
    price=mana_base.cost(code)
    if not price or price[0]>5:
        return False
    colored=sum(not p & mana_lands.mask("C") for p in price[1])
    return colored<=2 and price[0]-colored>=2


def opportunity(library, acceleration, answers, access, draws=10, *, setup=None, leaders=()):
    if not acceleration or not answers or not access or draws<3:
        return 0.
    pregame,discard,imprint=_conditions(library,acceleration)
    counts=Counter()
    initial=1
    reserved={}
    restricted=set()
    for c in library:
        oid=c["oracleId"]
        if oid in acceleration and _text(c)==mana_lands.ARTIFACT_BURST:
            restricted.add(oid)
        if oid in acceleration and (role:=board_mana.kind(_text(c).split(' // ')[0])):
            required=board_mana.needed(leaders,role)
            if required:
                reserved[oid]=role
                if required==1 and board_mana.NEED[role]==2:
                    initial |= 1<<(16*(_MANA_FLAGS[role][2]+1))
    if restricted and any(_artifact_use(c) for c in leaders):
        restricted.clear()
    conditions=set(reserved.values())
    conditional=[]
    for c in library:
        k=c["oracleId"]
        group=2*(k in answers)+4*(k in access)
        if setup is not None and k in setup:
            group+=8
        if restricted and _artifact_use(c):
            group|=_ARTIFACT_SPELL
        if k in restricted:
            group|=_ARTIFACT_SOURCE
        elif k in reserved:
            group|=_MANA_FLAGS[reserved[k]][0]
        elif k in discard:
            group+=16
        elif k in imprint:
            group+=64
        elif k in acceleration and k not in pregame:
            group+=1
        if discard and "land" in opening_mana.front_types(c):
            group+=32
        if imprint and opening_mana.imprint_colors(c):
            group+=128
        for role in conditions:
            if board_mana.cheap(c,role):
                group|=_MANA_FLAGS[role][1]
        if k in pregame:
            conditional.extend([group]*c["quantity"])
        counts[group]+=c["quantity"]
    if sum(counts.values())<draws:
        return 0.
    def solve():
        # Fund a basic source first when possible so partial alternatives
        # collapse before later setup transitions.
        groups=tuple(sorted(counts.items(),key=lambda x: (not (x[0]&1), x[0]&14, x[0])))
        return _joint(groups,draws,setup is not None,initial)
    p=solve()
    # In a singleton library the sole pregame slot, conditional on being
    # essential to a successful draw, is uniformly positioned. It can still
    # be discarded as a land when its pregame ability was unavailable.
    if len(conditional)==1:
        g=conditional[0]
        counts[g]-=1
        counts[g+1]+=1
        possible=solve()
        p+=(possible-p)*min(7,draws)/draws*3/4
    return p


def _text(c):
    return (c.get("text") or "").lower()


def _mv(c):
    n=c.get("mana_value")
    return 99 if n is None else n


def _tutor(card, target, free_body):
    """Potential direct access, not tutor chains. Top placement needs a draw."""
    if card["oracleId"]==target["oracleId"] or _mv(card)>3:
        return False
    t=_text(card)
    if "transmute {" in t:
        return _mv(target)==_mv(card)
    # A standing sacrifice outlet needs its actual resources. It is not a
    # direct search just because the permanent itself is inexpensive.
    if re.search(r"(?m)^[^:\n]*sacrifice [^:\n]+: (?:you may )?search your library",t):
        return False
    if ("discard a card at random" in t or "into your graveyard" in t or
        "opponent chooses" in t or "search target opponent" in t or
        ("sacrifice a creature" in t and not free_body) or
        re.search(r"sacrifice an artifact|\bdiscard\b|delirium —|activate only if|as an additional cost [^.\n]*sacrifice a land",t)):
        return False
    # A loyalty ability may require adding counters first. Unknown starting
    # loyalty cannot establish immediate access.
    loyalty=re.search(r"(?m)^[−-](\d+): search your library",t)
    if loyalty and (not str(card.get("loyalty")).isdigit() or int(card["loyalty"])<int(loyalty[1])):
        return False
    # Putting an X spell straight into play does not pay its X cost.
    if "onto the battlefield" in t and "{X}" in (target.get("mana_cost") or ""):
        return False
    # Require a supported destination. Cards with X or activation costs may
    # need more than three mana to find the target.
    if not re.search(r"into your hand|put (?:it|that card|the card) on top|onto the battlefield",t):
        return False
    types=target["type_line"].lower().split(" // ")[0].split()
    if "land" in types and target.get("layout")=="modal_dfc":
        types=target["faces_json"][0]["type_line"].lower().split()
    m=re.search(r"search your library(?: and/or graveyard)? for an? (.*?)card([^\n.]*)",t)
    if not m:
        return False
    kind,tail=m.groups()
    if kind.startswith("green "):
        if "G" not in target.get("colors",[]):
            return False
        kind=kind[6:]
    if kind and not set(kind.strip().split(" or ")).intersection(types):
        return False
    if "with " in tail:
        bound=re.match(r" with mana value (x|\d+)( or less)?(?:,| and|$)",tail)
        if not bound:
            return False
        if bound[1]=="x" and "sacrificed creature's mana value" in tail:
            # The only verified body in this path is the zero-cost commander.
            if "where x is 2 plus" not in tail or _mv(target)>2:
                return False
        if bound[1]!="x":
            cap=int(bound[1])
            if _mv(target)>cap or (not bound[2] and _mv(target)!=cap):
                return False
    return True


def _disrupts(c):
    """Early denial or protection, separate from cheap stack responses."""
    if _mv(c)>3 or "{X}" in (c.get("mana_cost") or ""):
        return False
    return bool(re.search(
        r"nonbasic lands are mountains\.|activated abilities of (?:creatures|artifacts|sources with the chosen name) can.t be activated"
        r"|spells you control can.t be countered|your opponents can.t cast spells (?:this turn|during your turn)"
        r"|players can.t cast spells from graveyards or libraries|if no mana was spent to cast it, counter that spell"
        r"|each spell that would cost less than three mana to cast costs three mana to cast",_text(c)))


def _attacks(c):
    """A repeated attack is relevant only when there is a new attack trigger."""
    from .finish_windows import opponent_combat
    t=_text(c)
    return bool("additional combat phase" in t and not opponent_combat(t))


def _combat(leaders,library):
    """An attack trigger that can hit a finisher straight from the library.

    Do not label the attack as a win. Check the creature pool by quantity
    and require relevant hits to be the majority, not one splashy outlier.
    """
    if not any("attack" in _text(c) and "until you reveal a creature card" in _text(c) and
               "onto the battlefield tapped and attacking" in _text(c) for c in leaders):
        return set()
    pool=[c for c in library if "Creature" in c["type_line"].split(" // ")[0].split()]
    hits=sum(c["quantity"] for c in pool if _attacks(c) or
             ("infect" in _text(c) and str(c.get("power")).isdigit() and int(c["power"])>=10))
    if hits*2<=sum(c["quantity"] for c in pool):
        return set()
    # Attack support is a distinct, drawn card. A creature put onto the
    # battlefield already attacking is not a new attack declaration.
    return {c["oracleId"] for c in library if c not in pool and _attacks(c)}


def _cast_loop(cards, needs, line):
    """Confirm the required tapper and the damaging part of a casting loop.

    A two-name storm engine still needs a third card and a turn or haste.
    Do not consume unknown setup text or generalize colorless spell damage.
    """
    if (len(needs)!=2 or (line.get("setupRequirement") or {}).get("kind")!="resource"
            or "infinite storm count" not in {r.lower() for r in line.get("results",())}):
        return set()
    condition=" ".join(line.get("prerequisites") or ())
    match=re.fullmatch(r"You control a creature that doesn't have summoning sickness and that can tap to produce at least \{([WUBRG])\}\.",condition)
    if not match:
        return set()
    color=match[1]
    members=[c for c in cards if c["oracleId"] in needs]
    repeat=[c for c in members if "Artifact" in c["type_line"].split() and
            "Creature" not in c["type_line"].split() and c["mana_cost"]=="{"+color+"}" and
            color in (c.get("colors") or []) and "enters or leaves" in _text(c) and
            "tap or untap target creature" in _text(c)]
    if len(repeat)!=1 or not any("return target nonland permanent to its owner's hand" in _text(c) for c in members):
        return set()
    return {c["oracleId"] for c in cards if c["role"] in ("commander","partner") and
            "Creature" in c["type_line"].split() and color in (c.get("produces") or []) and
            re.search(r"(?m)^\{t\}: add [^.\n]+\.$",_text(c)) and
            re.search(r"whenever you cast a noncreature spell, [^.\n]*deals (?:1|x) damage to each opponent",_text(c)) and
            ("deals 1 damage" in _text(c) or "number of colors that spell is" in _text(c))}


def _upkeep_outlets(cards,pieces):
    routes=artifact_finish.library_routes(cards,pieces)
    return set(routes).union(*(set(h) for h in routes.values()))


def _paths(s,library):
    """Only record an engine when there is evidence for how it can convert.

    Direct wins, a card-access outlet for arbitrary generic mana, a mill outlet
    for an artifact chain, or self-mill with repeatable opponent mill. Preserve
    the actual setup of each line and never count an engine as an immediate win.
    """
    cards=s["cards"]
    main={c["oracleId"]:c for c in library}
    singleton=all(n==1 for n in Counter(c["card_name"] for c in library
                                      for _ in range(c["quantity"])).values())
    sinks={c["oracleId"] for c in cards if re.search(
        r"(?m)^\{\d+\}: (?:draw a card\.|scry 1, then reveal the top card of your library\. if it's a land card, put it onto the battlefield tapped\. otherwise, draw a card\.)$",_text(c))
        and not re.search(r"activate only|once each turn",_text(c))}
    mills={c["oracleId"] for c in library if "Artifact" in c["type_line"].split()
           and "sacrifice an artifact: target player mills" in _text(c)
           and re.search(r"whenever an artifact enters, you may untap",_text(c))}
    lines=[]
    for line in s["combos"].get("included",()):
        pieces=frozenset(p["oracleId"] for p in line["pieces"])
        needs=pieces.intersection(main)
        if (not needs or len(pieces)>3 or line.get("wrongZone") or line.get("requires") or
                line.get("missing") or line.get("pairType")=="opponent" or
                any(p.get("quantity",1)!=1 for p in line["pieces"])):
            continue
        if win_outlets.power_required(line):
            # Conditional buyback needs a distinct way to raise power.
            continue
        pre=tuple(line.get("prerequisites") or ())
        same_name=pre==("No two cards in library share a name.",)
        if same_name and not singleton:
            continue
        if line.get("setupRequirement") and not same_name:
            leader=_cast_loop(cards,needs,line)
            if leader:
                lines.append(dict(kind="Colored recast with damage to each opponent",
                    main=needs,parts=pieces|leader,converters=frozenset(leader),
                    setup=pre,reference=line.get("id")))
            continue
        if any(re.search(r"\bopponents?\b",x,re.I) for x in pre):
            continue
        results={v.lower() for v in line.get("results",())}
        converters=set()
        if results.intersection({"win the game","infinite damage","infinite life loss"}):
            kind="Direct finish"
        elif "exile each opponent's library" in results:
            kind="Library exile"
        elif {"lock","mass land denial"}<=results:
            kind="Mana denial lock"
        elif "infinite card draw" in results and "infinite colored mana" in results:
            kind="Mana loop with draw outlet"
        elif ("infinite artifact tokens" in results and
              any(r.startswith("put all artifact cards") and "onto the battlefield" in r for r in results)):
            if not artifact_finish.search_supported(cards,pieces,results):
                continue
            kind="Artifact chain with mill outlet"
            converters=mills-pieces
            if not converters and not pre and artifact_finish.treasures(results):
                converters=_upkeep_outlets(cards,pieces)
                kind="Artifact chain with upkeep win"
                pre=pre+("Keep the creature and sufficient artifacts through the next upkeep.",)
            if not converters:
                continue
        elif ("infinite self-mill" in results and "near-infinite mill" in results and
              "near-infinite colored mana" in results):
            kind="Graveyard loop with mill outlet"
        elif (sinks-pieces and any(re.fullmatch(
                r"infinite (?:colorless|colored|black|white|red|green|blue) mana",r) for r in results)):
            kind="Mana loop with draw outlet"
            converters=sinks-pieces
        else:
            continue
        # Multiple equivalent routes may share a tutor target. Keep their
        # components as a union, never award a bonus for listed permutations.
        lines.append(dict(kind=kind,main=needs,parts=pieces,converters=frozenset(converters),
                          setup=pre,reference=line.get("id")))
    return lines



def _engine(leaders,library,paths):
    """Cheap bodies and mana abilities directly feeding a matched commander.

    These are setup pieces only. Do not grant them to decks which merely
    share a creature type, or have the same commander without conversion.
    """
    out=set()
    for c in leaders:
        matched={p["kind"] for p in paths if c["oracleId"] in p["parts"]}
        rule=_text(c)
        if ("Mana loop with draw outlet" in matched and
            "whenever you tap a nonland permanent for mana" in rule):
            for a in library:
                base=a["type_line"].lower().split(" // ")[0].split()
                if "land" in base or _mv(a)>2 or "add" not in _text(a):
                    continue
                if re.search(r"(?m)^\{t\}: add (?:\{[wubrgc]\}|one mana of)",_text(a)):
                    out.add(a["oracleId"])
        if (any(k.startswith("Artifact chain with ") for k in matched) and
            re.search(r"sacrifice \w+ treasures: search your library for an artifact",rule)):
            m=re.search(r"whenever an? (\w+) you control becomes tapped, create a treasure token",rule)
            if not m:
                continue
            for a in library:
                words=a["type_line"].lower().split(" // ")[0].split()
                if "creature" in words and _mv(a)<=2 and (m[1] in words or
                        re.search(r"(?m)^changeling\b",_text(a))):
                    out.add(a["oracleId"])
    return out

def evidence(s,flags,responses):
    cards=s["cards"]
    library=[c for c in cards if c["role"]=="main"]
    leaders=[c for c in cards if c["role"]!="main"]
    main={c["oracleId"]:c for c in library}
    cheap_body=any(c.get("mana_cost")=="{0}" and "Creature" in c["type_line"] for c in leaders)
    burst=(set(flags.get("fast",())) | {cards[i]["oracleId"] for i in s["guidance"].get("fast",())}) & main.keys()
    answers=set()
    for oid,c in main.items():
        t=_text(c)
        if (re.search(r"exile this card from your hand: add \{[wubrg]\}\.",t) or
            (_mv(c)==0 and re.search(r"\{t\}, sacrifice this artifact: add one mana of any color\.",t)) or
            (cheap_body and "as an additional cost to cast this spell, sacrifice a creature." in t
             and re.search(r"(?m)^add (?:\{[wubrgc]\}){3,}\.",t))):
            burst.add(oid)
        r=responses.get(oid)
        if r and r["ready"] and ((r["cost"] is not None and r["cost"]<=2)
                                 or oid in flags.get("alternative",())):
            answers.add(oid)
    lines=_paths(s,library)
    pieces={oid for path in lines for oid in path["main"]}
    # A reveal can supply a validated pair. Test the actual creatures it
    # finds in each deal. This creates no additional combo pair.
    from . import library_entry, stack_finish
    joint=stack_finish.routes(s,{"lines":lines},main)
    entries=library_entry.detect(cards,joint)
    pieces.update(p.source for p in entries if not p.command)
    outlets={oid for path in lines for oid in path["converters"]}
    # The artifact engine puts its own targets from the library onto the
    # battlefield. Its later upkeep check is not an extra early enabler.
    fetched={oid for p in lines if p["kind"]=="Artifact chain with upkeep win" for oid in p["converters"]}
    targets=pieces|((outlets-fetched) & main.keys())
    tutors={oid for oid,c in main.items() if oid in flags.get("tutor",()) and
            any(_tutor(c,main[k],cheap_body) for k in targets)}
    support=_engine(leaders,library,lines)
    attacks=_combat(leaders,library)
    disruptive={oid for oid,c in main.items() if _disrupts(c)}-answers
    counts={k:sum(main[i]["quantity"] for i in v) for k,v in
            [("burst",burst),("stack",answers),("denial",disruptive),("attacks",attacks),("pieces",pieces),("tutors",tutors-targets),("engine",support-targets-tutors)]}
    access=targets|tutors|support|attacks
    return dict(**counts,access=access,opportunity=opportunity(library,burst,answers|disruptive,access,leaders=leaders),
                lines=lines,joint=joint,entries=entries,
                roles=dict(denial=disruptive,attacks=attacks,burst=burst,stack=answers,pieces=pieces,
                                       tutors=tutors-targets,outlets=outlets,engine=support-targets-tutors))

@lru_cache(maxsize=4)
def midpoint(size,draws=10):
    # Reference point: each role individually present in >= half of natural
    # samples of this size. The hypothetical three groups have no shared copies.
    n=next(i for i in range(size) if 2*comb(size-i,draws)<=comb(size,draws))
    return _joint(((0,size-3*n),(1,n),(2,n),(4,n)),draws)


def setup_pace(cards, result, removals, closing, windows, competition):
    """Compare proactive turn-five setup across plans, without scoring it twice.

    This is a draw test. Only library slots can supply the three distinct
    roles. An engine that also needs a helper still requires that fourth slot.
    """
    library = [c for c in cards if c["role"]=="main"]
    leaders = [c for c in cards if c["role"] in ("commander","partner")]
    size = sum(c["quantity"] for c in library)
    roles = result["roles"]
    burst = roles["burst"]
    answers = roles["stack"] | roles["denial"] | {
        oid for oid,row in removals.items() if row["weight"] and row["immediate"]
        and not row["limited"] and row["total"] is not None and row["total"]<=2}
    payoffs = {c["oracleId"] for c,price,_ in closing if price<=5 and
               (windows.get(c["oracleId"],{}).get("earliest",1) or 99)<=5}
    progress = payoffs | result["access"]
    # Opening seven plus five draws, before extra cards or tutors resolve.
    draws = 12
    chance = opportunity(library,burst,answers,progress,draws,leaders=leaders)
    if competition and competition["setup"]:
        engine = opportunity(library,burst,answers,set(competition["access"]),draws,
                             setup=set(competition["setup"]),leaders=leaders)
        chance = max(chance,engine)
    reference = midpoint(size,draws)
    return dict(chance=round(chance,8),reference=round(reference,8),supported=chance>=reference)


def adjustment(snapshot,flags,responses,*,color_coverage=1.,payment_tests=None,observed=None):
    """Report the strongest distinct opportunity, without adding overlapping hands.

    Complex engines require two different progress cards in addition to
    acceleration and a response. Use the same three-role reference for both.
    """
    result=observed if observed is not None else evidence(snapshot,flags,responses)
    p=result["opportunity"]
    roles=result["roles"]
    routes=sorted({line["kind"] for line in result["lines"]})
    if roles["attacks"]:
        routes.append("Extra combats with a creature on each attack")
    cards=snapshot["cards"]
    library=[c for c in cards if c["role"]=="main"]
    leaders=[c for c in cards if c["role"] in ("commander","partner")]
    main={c["oracleId"]:c for c in library}
    burst=roles["burst"]
    answers=roles["stack"]|roles["denial"]
    if not burst or not answers:
        return None
    access=result["access"]
    helpers=set()
    note=""
    labels=()
    tutors=roles["tutors"]
    pieces=roles["pieces"]
    enablers=roles["engine"]
    candidates=set(flags.get("tutor",()))|{k for k,c in main.items() if "Land search" in (c.get("roleTags") or {})}
    for name,first,second,groups,condition in engine_routes.packages(snapshot,leaders,main):
        # The follow-up spell is itself a cast. Do not assume a tutor can
        # replace it. In particular, colorless spells may deal zero damage.
        def available(group):
            return group | {k for k in candidates & main.keys()
                            if any(_tutor(main[k],main[t],False) for t in group)}
        primary=available(first)
        secondary=second if name==engine_routes.DAMAGE else available(second)
        chance=opportunity(library,burst,answers,primary,setup=secondary,leaders=leaders)
        if chance>p:
            p=chance
            routes=[name]
            access,helpers=primary,secondary
            pieces=first|second
            tutors=(primary|secondary)-pieces
            enablers=second
            note=condition
            labels=groups
    if not p:
        return None
    if any("on top" in _text(main[k]) for k in tutors):
        note=(note+" Searches that put a card on top still need a draw.").strip()
    mid=midpoint(sum(c["quantity"] for c in library))
    # Draw probability stays observable. Scale only the credit for using
    # those cards. Measure the printed symbols of this route's actual
    # progress and setup cards, not unrelated cards in the library.
    tests=payment_tests or {}
    tested=[k for k in sorted(access|helpers) if k in tests]
    enough=sum(tests[k]["enough"] for k in tested)
    if enough:
        color_coverage=sum(tests[k]["paid"] for k in tested)/enough
    fraction=p/(p+mid)*color_coverage
    outlet=artifact_finish.outlet_access(cards,result["lines"],routes)
    if outlet:
        fraction*=outlet["fraction"]
        note=(note+f' On turn five the outlet is searchable in {outlet["search"]:.1%} of deals. '
              f'Paying for a drawn card with lands adds {outlet["cast"]:.1%}. '
              'This checks the outlet separately from assembling the loop.').strip()
        if "Artifact chain with upkeep win" in routes:
            note+=" Spend five Treasures per search. Find the type effect before the creature if needed. Keep the creature and enough artifacts through the next upkeep and resolution."
        if "Artifact chain with mill outlet" in routes:
            note+=" Resolve the artifact entry trigger to untap the mill outlet between sacrifices."
    pregame,discard,imprint=_conditions(library,burst)
    payments=[]
    active={board_mana.kind(_text(main[k])) for k in burst}
    if any(_text(main[k])==mana_lands.ARTIFACT_BURST for k in burst):
        payments.append("Artifact-only land acceleration needs an artifact spell costing up to five mana that can use at least two colorless mana. The spell can advance the route.")
    if board_mana.AMBER in active:
        payments.append("Legendary mana needs a colored legendary creature or planeswalker.")
    if board_mana.METAL in active:
        payments.append("Metalcraft needs two other artifacts.")
    if board_mana.CREATURES in active:
        payments.append("Creature-based land acceleration needs two creatures.")
    if board_mana.ENCHANTMENTS in active:
        payments.append("Enchantment-based land acceleration needs two enchantments.")
    if any(active):
        payments.append("For early access, count separate permanents costing up to two mana, including eligible commanders. Deployment still requires mana.")
    if pregame:
        payments.append("Pregame acceleration requires an opening hand on the draw, assuming three of four seats.")
    if discard:
        payments.append("A land discarded to make mana cannot fill another role.")
    if imprint:
        payments.append("Imprint reserves a separate colored nonartifact, nonland card.")
    return dict(payments=payments,colorCoverage=round(color_coverage,8),colorCards=tested if enough else [],
                probability=round(p,8),midpoint=round(mid,8),fraction=round(fraction,8),
                routes=routes,condition=note,groups=list(labels),acceleration=sorted(burst),responses=sorted(answers),
                outletAccess=outlet,lines=artifact_finish.descriptions(cards,result["lines"],routes) or
                    (win_outlets.explanations(snapshot,leaders,main,routes[0]) if routes else []),
                access=sorted(access),setup=sorted(helpers),tutors=sorted(tutors),
                enablers=sorted(enablers),pieces=sorted(pieces))
