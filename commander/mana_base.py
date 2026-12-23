"""Mana available for printed Commander costs on turns 1-7.

Each bit is a complete deal. Test a payment against the same draws for every
cost and compare exact colors to generic mana. A flexible source may only pay
one symbol. No deck names, ratings, recommendations or provider data are used.
"""
from functools import lru_cache
from typing import NamedTuple
import random
import re

from . import draw_windows, land_triggers, mana_support, mana_lands, spell_modes, opening_mana, board_mana, board_curve, land_quality, scaling_curve, land_openings
from .mana_lands import ANY, BASIC, COLORS, FULL, GENERIC, TRIALS, mask, counts as _counts

@lru_cache(maxsize=2048)
def cost(code):
    if not re.fullmatch(r"(?:\{(?:\d{1,2}|[WUBRGC](?:/[WUBRGC])?)\})+", code):
        return None
    symbols = re.findall(r"\{([^}]+)\}",code)
    pips = tuple(sorted(mask(s) for s in symbols if not s.isdecimal()))
    return len(pips)+sum(int(s) for s in symbols if s.isdecimal()),pips


@lru_cache(maxsize=1024)
def requirements(price):
    """Hall's matching condition for flexible lands and hybrid requirements.

    For each color set, at least as many distinct sources must intersect the
    set as there are symbols with no option outside it. Include generic mana.
    """
    n,pips = price
    unions = {0}
    for p in pips:
        unions |= {v|p for v in unions}
    unions.discard(0)
    groups = {u:sum(1 for p in pips if p & u == p) for u in unions}
    groups[ANY] = n
    return tuple(sorted(groups.items(),reverse=True))


@lru_cache(maxsize=4)
def _draws(size):
    rng = random.Random(14821)
    slots = range(size)
    starts = []
    for _ in range(2):
        positions = [[bytearray(TRIALS//8) for _ in slots] for _ in range(8)]
        for trial in range(TRIALS):
            for j,idx in enumerate(rng.sample(slots,14)):
                positions[max(0,j-6)][idx][trial//8] |= 1 << (trial%8)
        seen = [0]*size
        run = []
        for turn in positions:
            seen = [x | int.from_bytes(y,"little") for x,y in zip(seen,turn)]
            run.append(tuple(seen))
        starts.append(run)
    return starts


@lru_cache(maxsize=32)
def _hands(size, lands):
    first, second = _draws(size)
    dist = _counts(first[0][:lands],6)
    # One free redraw of a seven with 0-1 or 6-7 land slots. Keep the second.
    keep = dist[2] & ~dist[6]
    return tuple(tuple((a & keep) | (b & ~keep) for a,b in zip(x,y))
                 for x,y in zip(first,second))


def _front(card):
    face = (card.get("faces_json") or [card])[0]
    return ((face.get("type_line") or "").lower().split(" // ")[0],
            (face.get("oracle_text") or face.get("text") or "").lower(),
            face.get("mana_cost") or "")


class Mode(NamedTuple):
    """A payment option for one physical slot. Alternatives share the same draw."""
    setup: tuple
    outputs: tuple = ()
    fee: int = 0
    restrict: str = ""
    query: tuple = ()
    quantity: int = 1
    activate: int = 0
    wait: bool = False
    aura: str = ""
    note: str = ""
    minimum: int = 0
    symbols_only: bool = False
    reserve: str = ''


def _tap_modes(price, text, production):
    """Parse the actual activation. A card's color list merges paid and free abilities."""
    for clause in text.splitlines():
        found = re.match(r"^(?:\{(\d+)\}, )?(?:\{t\}(?:, mill a card)?|put a -0/-1 counter on this creature): "
                         r"add ([^.\n]+)\.(.*)",clause)
        if not found:
            continue
        fee,output,limit = int(found[1] or 0),found[2],found[3]
        if re.search(r"activate only (if|during)|unless|can't be spent|spend that mana only",limit):
            continue
        restrict = ""
        if "spend this mana only" in limit:
            rule = mana_support._restriction(clause)
            if not rule or rule[1]:
                continue
            restrict = rule[0][0]
        prefix = (f"Pay {{{fee}}} to activate · " if fee else "")
        suffix = (" · For "+restrict+" spells only" if restrict else "")
        symbols = re.findall(r"\{([WUBRGC])\}",output.upper())
        fixed = re.fullmatch(r"(?:\{[wubrgc]\}){1,5}", output)
        if fixed:
            yield Mode(price,tuple(mask(c) for c in symbols),fee,restrict,
                       note=prefix+"Adds "+output.upper()+suffix)
        elif " or " in output and re.fullmatch(r"(?:\{[wubrgc]\}|,| or | )+",output):
            yield Mode(price,(mask(symbols),),fee,restrict,note=prefix+"Choose one of "+
                       "".join("{"+c+"}" for c in symbols)+suffix)
        elif output in ("one mana of any color", "one mana of the chosen color",
                        "one mana of any color in your commander's color identity"):
            colors = mask(production) & mask("WUBRG") if "commander" in output else mask("WUBRG")
            note = "One mana in the commander’s colors" if "commander" in output else "One mana of any color"
            if colors:
                yield Mode(price,(colors,),fee,restrict,note=prefix+note+suffix)
        elif multi := re.fullmatch(r"(two|three) mana (of any one color|in any combination of (?:colors|[{}wubrg, /andor]+))",output):
            n = 2 if multi[1]=="two" else 3
            if multi[2]=="of any one color":
                for color in "WUBRG":
                    yield Mode(price,(mask(color),)*n,fee,restrict,
                               note=prefix+f"{n} mana of a single color"+suffix)
            else:
                colors = mask(symbols or "WUBRG")
                choices = "".join("{"+c+"}" for c in symbols) or "colors"
                yield Mode(price,(colors,)*n,fee,restrict,
                           note=prefix+f"{n} mana in any combination of "+choices+suffix)


def _modes(card, identity, lands):
    line,text,code = _front(card)
    price = cost(code)
    ability = mana_support.source(card)
    production = set(card.get("produces") or ())
    if "commander's color identity" in text:
        production = set(identity)-{"C"}
    if mana_lands.OPPONENT.search(text) and price and price[0]<=6:
        yield Mode(price,(GENERIC,),note="Opponent’s land needed · generic costs only from turn two")
        return
    rainbow = mask("WUBRG")
    if price and ability.reason=="Grants itself mana" and price[0]<=6:
        yield Mode(price,(rainbow,),note="After untapping, the creature can tap for one mana of any color")
        return
    if price==(0,()) and ability.reason==board_mana.AMBER:
        for color in "WUBRG":
            yield Mode(price,(mask(color),),reserve=board_mana.AMBER,
                       note="Needs a legendary creature or planeswalker in play. Only its actual colors count.")
        return
    if price==(0,()) and ability.reason==board_mana.METAL:
        yield Mode(price,(rainbow,),reserve=board_mana.METAL,
                   note="Metalcraft requires two other artifacts in play.")
        return
    if price==(0,()) and opening_mana.discard_land(text):
        yield Mode(price,(rainbow,),reserve="land",note="Discard a spare land card. Count only the remaining lands toward payment.")
        return
    if price==(0,()) and opening_mana.imprint(text):
        for color in "WUBRG":
            yield Mode(price,(mask(color),),reserve="imprint",
                       note="Exile another colored nonartifact, nonland card. Only its colors are available.")
        return
    if ability.reason in ("Charge mana", "Stored X counter"):
        # X is paid once per printed X. All mana from the same activation
        # of a choose-a-color ability must have the same color.
        for x in range(1,7):
            choice = cost(code.replace("{X}", "{"+str(x)+"}"))
            if not choice or choice[0]>6:
                return
            if ability.reason == "Stored X counter":
                yield Mode(choice,(rainbow,),note="X = 1 · spend one charge counter for one mana of any color")
                return
            note = "Pay for each X · one mana per charge counter, all of one chosen color"
            if x==1:
                yield Mode(choice,(rainbow,),note=note)
            else:
                for color in "WUBRG":
                    yield Mode(choice,(mask(color),)*x,note=note)
        return
    if not price or price[0]>6:
        return
    if life := mana_support.LIFE_MANA.search(text):
        yield Mode(price,(rainbow,),note=f"Pay {life[1]} life for one mana of any color")
        return
    if mana_support.TREASURE.search(text):
        yield Mode(price,(rainbow,),note="Tap for a Treasure · one use on a later turn")
        return
    if required := mana_support.MINIMUM.search(text):
        outputs = tuple(mask(s) for s in re.findall(r"\{([WUBRGC])\}",required[1].upper()))
        value = int(required[2])
        yield Mode(price,outputs,minimum=value,
                   note=required[1].upper()+f" for spells with mana value {value} or greater"+
                        (" or X in their cost" if required[3] else ""))
        return
    if restricted := mana_support.SYMBOLS.search(text):
        outputs = tuple(mask(s) for s in re.findall(r"\{([WUBRG])\}",restricted[1].upper()))
        yield Mode(price,outputs,symbols_only=True,note=restricted[1].upper()+" for colored symbols only")
        return
    if ability.reason == "Kicked once":
        if re.search(r"\{t\}: add \{c\} for each charge counter",text):
            for n in range(1, (6-price[0])//2+1):
                yield Mode((price[0]+2*n,price[1]),(mask("C"),)*n,
                           note="Pay {2} per kick · add {C} per charge counter")
        return
    if ability.reason == "Enchanted land":
        host = "forest" if "enchant forest" in text else "land"
        if not any(v.mana and (host=="land" or host in v.types) for v in lands):
            return
        if "of the chosen color" in text or "of any color" in text:
            output = (rainbow,)
        elif m := re.search(r"adds an additional ((?:\{[wubrgc]\}){1,3})\.",text):
            output = tuple(mask(c.upper()) for c in m[1] if c.isalpha())
        else:
            return
        yield Mode(price, output, aura=host, note="Requires a "+("Forest" if host=="forest" else "land")+" that taps for mana")
        return
    if ability.reason in ("Land from library","Land from sacrifice"):
        clause = re.search(r"search your library for (.+?) cards?\b",text)
        query = mana_lands.search_terms(clause[1]) if clause else ()
        if not mana_lands.targets(lands,query):
            return
        quantity = 2 if "two " in clause[1] and "put them onto the battlefield" in text else 1
        activation, wait, note = 0, False, "Find a land still in the library"
        if quantity==2:
            note = "Find up to two land cards still in the library"
        if ability.reason=="Land from sacrifice":
            match = re.search(r"^(?:\{(\d+)\}, )?(\{t\}, )?sacrifice this (?:creature|artifact): search",text,re.M)
            if not match:
                return
            activation = int(match[1] or 0)
            wait = bool(match[2] and ("creature" in line.split() or "enters tapped" in text))
            note += f" · pay {{{activation}}} and sacrifice" if activation else " · sacrifice the source"
            if wait:
                note += " after untapping"
        yield Mode(price,query=query,quantity=quantity,activate=activation,wait=wait,note=note)
        return
    if ability.reason == "Treasure on entry":
        n = 2 if "enters, create two treasure tokens." in text else 1
        yield Mode(price,(rainbow,)*n,note="Create a Treasure on entry · one use" if n==1 else "Create two Treasures on entry · one use each")
        return
    if ability.reason in ("Food on entry", "Counter on entry"):
        if not re.search(r": add one mana of any color\.",text):
            return
        if ability.reason=="Counter on entry":
            # Placing the counters on the producer has to leave it alive.
            counters = re.search(r"put (one|two|three|four) -1/-1 counters? on",text)
            toughness = str(card.get("toughness") or "")
            if not counters or not toughness.isdecimal() or int(toughness)<=("one","two","three","four").index(counters[1])+1:
                return
            note = "Put the counters on this creature and remove one on a later turn"
        else:
            note = "Sacrifice the Food created on entry · one use on a later turn"
        yield Mode(price,(rainbow,),note=note)
        return
    if ability.reason=="Stored counter" and "add one mana of any color" in text:
        # One chosen colored input guarantees a counter. No second
        # counter without proof of a distinct color spent.
        if price[0]>len(price[1]):
            yield Mode((price[0],price[1]+(rainbow,)),(rainbow,),
                       note="Spend colored mana for sunburst · one stored counter counted")
        return
    if ability.reason=="Counts itself" and len(production)==1:
        yield Mode(price,(mask(production),),note="Counts only the source itself" if ability.reusable
                   else "Sacrifice this creature · one use")
        return
    if ability.reason=="Own colors":
        outputs = tuple(mask(c) for c in sorted(set(card.get("colors") or ()) & set("WUBRG")))
        if outputs:
            yield Mode(price,outputs,note="Counts only this permanent’s own colors")
        return
    if ability.reason not in ("Net mana","Restricted or scaling mana"):
        return
    if "spend this mana only to cast a legendary spell" in text and "{t}: add {c}." in text:
        yield Mode(price,(ANY,),restrict="legendary or colorless",note="Colored mana for legendary spells only")
        return
    yield from _tap_modes(price,text,production)


def _land_back(card):
    faces = card.get("faces_json") or ()
    if (card.get("layout")=="modal_dfc" and len(faces)==2 and
            "land" not in _front(card)[0].split() and "Land" in (faces[1].get("type_line") or "").split()):
        return faces[1]


class CastFace(NamedTuple):
    code: str
    value: int
    extra: str
    effect: str
    line: str


def _cast_faces(card):
    """Alternative spells from hand. The same card cannot pay for both.

    Adventure, Room doors and split spells are separate casts. Ignore
    abilities cast from a graveyard and land or transformed backs.
    """
    faces = card.get("faces_json") or ()
    if not (card.get("layout") in ("split","adventure","modal_dfc") and len(faces)>1):
        return None
    options = []
    for i,face in enumerate(faces):
        line = (face.get("type_line") or "").lower()
        text = face.get("oracle_text") or face.get("text") or ""
        if "land" in line.split() or re.search(r"(?im)^aftermath\b",text):
            continue
        code = face.get("mana_cost") or ""
        price = cost(code)
        if not line or not price or not 1<=price[0]<=7:
            continue
        label = face.get("face_name") or face.get("name") or f"Face {i+1}"
        options.append(CastFace(code,price[0],"",label,line))
    # A single valid printed front is already tested by the ordinary path.
    if len(options)==1 and options[0].code==faces[0].get("mana_cost") and options[0].line==_front(card)[0]:
        return None
    return tuple(options)


def _inputs(cards, omit_back=None, *, land_index=None):
    identity = {v for c in cards if c["role"] in ("commander","partner")
                for v in (c.get("color_identity_json") or ())}
    slots, backs = [], {}
    for c in cards:
        if c["role"]!="main":
            continue
        line,text,_ = _front(c)
        back = _land_back(c)
        if "land" not in line.split() and not back:
            continue
        qty = c["quantity"]
        if back:
            if c["oracleId"]==omit_back:
                qty -= 1
                omit_back = None
            # In hand and library only the front has characteristics.
            # Derive output from the land face, never a mana ability on the spell.
            line = back["type_line"].lower()
            text = (back.get("oracle_text") or back.get("text") or "").lower()
            if not text:
                continue
            backs[c["oracleId"]] = back.get("face_name") or "Land face"
        fixed = not back and c.get("layout")=="modal_dfc" and len(c.get("faces_json") or ())>1 and all(
            "Land" in (f.get("type_line") or "").split() for f in c["faces_json"])
        land = mana_lands.classify(line,text,tuple(sorted(c.get("produces") or ())) if not back else (),
                                   tuple(sorted(identity)),bool(fixed))
        if back:
            if not land.mana:
                backs.pop(c["oracleId"],None)
                continue
            land = land._replace(back_face=True)
        slots.extend([(c["oracleId"],land)]*qty)
    if land_index is not None:
        land_index.update(slots)
    sources = tuple(sorted(v for _,v in slots))
    notes = {oid:mana_lands.explain(v,sources) for oid,v in slots}
    for oid,face in backs.items():
        if oid in notes:
            notes[oid]["landFace"] = face
    rocks,tests = [],[]
    for card in cards:
        line,_,code = _front(card)
        if "land" in line.split():
            continue
        if card["role"]=="main" and card["oracleId"] not in backs:
            modes = tuple(m for m in _modes(card,identity,sources) if all(m.outputs))
            if modes:
                rocks.extend([(modes,card["oracleId"],line)]*card["quantity"])
        choices = spell_modes.spree(card)
        if choices is None:
            choices = _cast_faces(card)
        if choices is not None:
            # A mandatory mode is part of the price. A physical spell remains
            # one slot even when it has several equally cheap options.
            choices = tuple(m for m in choices if 1<=m.value<=7 and cost(m.code))
            if not choices:
                continue
            code = min(choices,key=lambda m:m.value).code
        price = cost(code)
        if price and 1<=price[0]<=7:
            tests.append((card,price,code,line,choices))
    return sources,tuple(sorted(rocks)),tests,notes


def _nonland_slots(cards,lands,rocks):
    """Match nonland cards with physical positions shared by every conditional payment."""
    by_id={c["oracleId"]:c for c in cards if c["role"]=="main"}
    ids=[oid for _,oid,_ in rocks]
    known=set(ids)
    # A modal land has a reserved position among the lands. Conservatively
    # exclude it from imprint so it can never also make a land drop.
    ids.extend(sorted(k for k,c in by_id.items() if k not in known and not _land_back(c)
                      and "land" not in opening_mana.front_types(c) for _ in range(c["quantity"])))
    return [(i,by_id[oid]) for i,oid in enumerate(ids,len(lands)) if oid in by_id]


def _board_slots(cards, slots):
    leaders = [(-1-i,c) for i,c in enumerate(cards) if c["role"] in ("commander","partner")]
    available = []
    for i,c in leaders+slots:
        line,_,code = _front(c)
        if not {"artifact","creature","planeswalker","enchantment"}.intersection(line.split()) and "creature token" not in (c.get("text") or "").lower():
            continue
        price = cost(code)
        if price and price[0]<=6 and board_mana.simple(c):
            available.append((i,c,price,line))
    return available


def _solver(size, lands, rocks, opponent=GENERIC, *, cards=(), support=None, locked=()):
    hands = _hands(size,len(lands))
    reserves = {m.reserve for modes,_,_ in rocks for m in modes if m.reserve}
    board = bool(reserves & board_mana.NEED.keys() or any(v.creature_output or v.enchantment_output or v.needs_body for v in lands))
    slots = _nonland_slots(cards,lands,rocks) if board or "imprint" in reserves else []
    # Cards reserved for a jointly paid sequence cannot be used to
    # enable its mana. Keep every original position in the draw.
    if locked:
        slots = [(i,c) for i,c in slots if c["oracleId"] not in locked]
    imprints = tuple((i,c["oracleId"],colors) for i,c in slots
                     if (colors:=mask(opening_mana.imprint_colors(c)))) if "imprint" in reserves else ()
    board_slots = _board_slots(cards,slots) if board else ()
    # Restrictions and the pregame alternative can lead to identical
    # fetch assignments. Cache only within this deal and slot layout.
    @lru_cache(None)
    def fetch_count(rows, turn):
        return mana_lands._fetch_count(rows, hands[turn], turn)
    regular, permits = _scenario(lands,rocks,opponent,hands,imprints,board_slots,fetch_count,support)
    pregame = [i for i,v in enumerate(lands) if v.pregame]
    if len(pregame)!=1:
        return regular,permits
    # In multiplayer each of four seats is equally likely. The same 4,096
    # hands apply to both choices. A player can decline to keep a {C} source.
    idx=pregame[0]
    eligible=hands[0][idx] & (FULL//15*14)
    if not eligible:
        return regular,permits
    changed=list(lands)
    changed[idx]=changed[idx]._replace(mana=mask("WUBRG"))
    lucky,_=_scenario(tuple(changed),rocks,opponent,hands,imprints,board_slots,fetch_count)

    def compare(*args):
        ordinary=regular(*args)
        alternative=lucky(*args)
        return tuple(a | (b & eligible) for a,b in zip(ordinary,alternative))
    return compare,permits


def _scenario(lands, rocks, opponent, hands, imprints, board_slots=(), fetch_count=None, support=None):
    # Substitute in place after slot ordering. Every scenario shares the
    # exact same hands, land drops and positions of the support cards.
    if opponent!=GENERIC:
        lands = tuple(v._replace(mana=opponent) if v.mana==GENERIC else v for v in lands)
    pool,entry,compatible = mana_lands.supply(lands,hands,fetch_count)
    def permits(line):
        return sum(1<<i for i,v in enumerate(lands) if v.accepts(line))

    restrictions = tuple(permits(line) for _,_,line in rocks)

    # Try one multi-mana land at a time. Reserve its drop and remove
    # its ordinary tap from the pool before assigning other symbols.
    multiple = [(i,v) for i,v in enumerate(lands) if v.amount>1]
    restricted = sum(1<<i for i,v in multiple if v.restrict)

    @lru_cache(None)
    def paid(t,price,allowed,outputs=(),fee=0,search=(),quantity=1):
        if fee:
            allowed &= ~restricted
        match = FULL
        for u,need in requirements(price):
            needed = need + (fee if u == ANY else 0) - sum(bool(m & u) for m in outputs)
            if u == ANY:
                needed = max(fee,needed)
            if needed>t:
                match = 0
                break
            if needed>0:
                match &= pool(t,u,-1,allowed,search,quantity)[needed]
        if not multiple or not t or price[0]+fee<2:
            return match
        for i,v in multiple:
            if v.restrict and not allowed & (1<<i):
                continue
            valid = entry(i,t)[0] & ~match
            if not valid:
                continue
            for u,need in requirements(price):
                left = need - sum(bool(m & u) for m in outputs)
                if (v.mana | v.extra | v.threshold_output) & u:
                    left -= v.amount
                if u == ANY:
                    left = max(0,left+fee)
                if left >= t:
                    valid = 0
                    break
                if left > 0:
                    valid &= pool(t,u,i,allowed,search,quantity)[left]
            match |= valid
        return match

    board = board_curve.support_solver(lands, rocks, hands, board_slots, permits,
                                       paid, entry, compatible, requirements)
    scaling = [(i,v.creature_output or v.enchantment_output,
                board_mana.CREATURES if v.creature_output else board_mana.ENCHANTMENTS)
               for i,v in enumerate(lands) if v.creature_output or v.enchantment_output]
    filters = [(i,v.convert) for i,v in enumerate(lands) if v.convert]
    body_lands = [i for i,v in enumerate(lands) if v.needs_body]
    if scaling or body_lands:
        deployed = scaling_curve.make_solver(lands,hands,board_slots,permits,paid,entry,
                                             compatible,requirements)
    if support is not None:
        # Conditional on seeing the land. Leave its own drop free on turn
        # five. Pay the earlier permanents without using it to bootstrap.
        for i,color,role in scaling:
            seen = entry(i,5)[0]
            for n in (2,3,4):
                online = deployed(role,(n,()),0,(color,)*n,None,i,5)
                support[role,n] = (seen & online).bit_count()/seen.bit_count() if seen else 0.

    @lru_cache(None)
    def with_filters(t,price,permitted):
        # Reserve the filter and a separate input. Check the remaining pips
        # against other lands. Use one filter or one accelerator per route.
        valid = paid(t,price,permitted)
        if t < 2:
            return valid
        for i,(required,outputs) in filters:
            match = entry(i,t)[0]
            request = (price[0]+1,price[1]+(required,))
            for u,n in requirements(request):
                # Filter output cannot supply the activation cost itself.
                left = max(int(required & u == required), n-sum(bool(u & m) for m in outputs))
                if left >= t:
                    match = 0
                    break
                if left:
                    match &= pool(t,u,i,permitted)[left]
            valid |= match
        return valid

    @lru_cache(None)
    def active_on(j,mode,t):
        """Same deal for every paid mode of this slot, always a prior deployment."""
        if t<2:
            return 0
        setup = mode.setup
        position = len(lands)+j
        seen = hands[t-1][position]
        permission = restrictions[j]
        if mode.activate or mode.wait:
            # The artifact can be cast and sacrificed together, or it can
            # be in play earlier. A creature's tap cost needs the latter.
            combined = (setup[0]+mode.activate,setup[1])
            active = 0 if mode.wait else seen & paid(t-1,combined,permission & ~restricted)
            if t>=3:
                active |= (hands[t-2][position] & paid(t-2,setup,permission)
                           & paid(t-1,(mode.activate,()),0))
        else:
            active = seen & paid(t-1,setup,permission)
        if active and mode.aura:
            eligible = 0
            for i,land in enumerate(lands):
                if land.mana and (mode.aura=="land" or mode.aura in land.types):
                    eligible |= entry(i,t-1)[0]
            active &= eligible
        return active

    @lru_cache(None)
    def reserve_land(t, need):
        # The artifact supplies one mana. Require as many drawn front-face
        # lands as the price, leaving one to discard. A spell with a
        # land back cannot itself pay a discard-a-land cost.
        return _counts([hands[t][i] for i,v in enumerate(lands) if not v.back_face],need)[need]

    @lru_cache(None)
    def reserve_color(t,output,skip):
        available=0
        for i,oid,colors in imprints:
            if oid!=skip and colors & output:
                available |= hands[t][i]
        return available

    lucky_land = next((i for i,v in enumerate(lands) if v.pregame and v.mana==mask("WUBRG")),None)

    @lru_cache(None)
    def early_land(price, skip, permitted, t):
        """One turn early with one accelerated land, no rocks or extra drops."""
        if t<1:
            return 0
        valid = paid(t,price,permitted) if multiple else 0
        if lucky_land is not None:
            # The alternate scenario is gated by opening hand and seat.
            # Exclude this land from the normal drops, then add its tap.
            can = FULL
            for u,need in requirements(price):
                left = need-int(bool(u & mask("WUBRG")))
                if left>t:
                    can = 0
                    break
                if left:
                    can &= pool(t,u,lucky_land,permitted)[left]
            valid |= can
        return add_scaling(valid,price,skip,permitted,t,2)

    @lru_cache(None)
    def remainder(i,color,n,t,price,permitted):
        # Reserve one land drop and its tap. Require real other lands
        # for every remaining generic or colored symbol.
        ok = entry(i,t)[0]
        for u,need in requirements(price):
            left = need - n*int(bool(u & color))
            if left>=t:
                return 0
            if left>0:
                ok &= pool(t,u,i,permitted)[left]
        return ok

    def add_scaling(valid,price,skip,permitted,t,minimum=1):
        for i,color,role in scaling:
            for n in range(minimum,price[0]+1):
                pending = entry(i,t)[0] & ~valid
                if not pending:
                    break
                ok = pending & remainder(i,color,n,t,price,permitted)
                if ok:
                    valid |= ok & deployed(role,price,permitted,(color,)*n,skip,i,t)
        return valid

    @lru_cache(None)
    def compare(price, skip, allowed, legendary, permitted, t, early=False):
        if early:
            return (early_land(price,skip,permitted,t),)
        # The payment turn can be later than the spell's mana value.
        generic_price = (price[0],())
        base = actual = with_filters(t,price,permitted)
        amount = with_filters(t,generic_price,permitted)
        if scaling:
            actual = add_scaling(actual,price,skip,permitted,t)
            amount = add_scaling(amount,generic_price,skip,permitted,t) | actual
        # A second mode for a colorless land. Pay for a creature before
        # tapping or sacrificing it. Test just one such activation here.
        # The land cannot also pay {C}, nor can its helper also tap for
        # mana. The generic total is unchanged.
        if body_lands and price[1]:
            rainbow = mask("WUBRG")
            for i in body_lands:
                possible = amount & ~actual & remainder(i,rainbow,1,t,price,permitted)
                if possible:
                    actual |= possible & deployed(board_mana.CREATURES,price,permitted,
                                                  (rainbow,),skip,i,t)
        for j,modes in allowed:
            oid = rocks[j][1]
            if oid == skip:
                continue
            for mode in modes:
                setup, outputs, fee = mode.setup, mode.outputs, mode.fee
                if setup[0] >= t and not multiple:
                    continue
                if mode.reserve:
                    # A zero-cost artifact can be cast on the payment turn.
                    active = hands[t][len(lands)+j]
                    if mode.reserve in board_mana.NEED:
                        source = len(lands)+j
                        enough = active & ~amount & paid(t,generic_price,permitted,outputs)
                        if enough:
                            amount |= enough & board(mode.reserve,generic_price,permitted,outputs,skip,source,t)
                        possible = active & ~actual & paid(t,price,permitted,outputs)
                        if possible:
                            actual |= possible & board(mode.reserve,price,permitted,outputs,skip,source,t)
                        continue
                    if mode.reserve=="land":
                        active &= reserve_land(t,price[0])
                    else:
                        active &= reserve_color(t,outputs[0],skip)
                else:
                    active = active_on(j,mode,t)
                if not active:
                    continue
                if outputs==(GENERIC,):
                    if not opponent or (opponent==GENERIC and t==1):
                        continue
                    outputs = (opponent,)
                if mode.restrict == "legendary or colorless" and not legendary:
                    outputs = (mask("C"),)
                search = mode.query
                enough = active & paid(t,generic_price,permitted,outputs,fee,search,mode.quantity)
                possible = active & paid(t,price,permitted,outputs,fee,search,mode.quantity) & ~actual
                if mode.symbols_only:
                    # Reserve a land for every generic mana. For each set of
                    # symbols, any shortfall also consumes a distinct land.
                    generic = price[0]-len(price[1])
                    missing = max((n-sum(bool(output & u) for output in outputs)
                                   for u,n in requirements(price) if u!=ANY),default=0)
                    capacity = pool(t,ANY,-1,permitted)
                    enough &= capacity[generic]
                    possible &= capacity[generic+max(0,missing)]
                amount |= enough
                if possible and setup[1] and price[1]:
                    # Setup and payoff need a single sequence of land drops.
                    for left,n in requirements(setup):
                        if left==ANY:
                            continue
                        for right,k in requirements(price):
                            if right==ANY or left & right == left:
                                continue
                            extra = sum(bool(u & right) for u in outputs)
                            if search:
                                extra += min(mode.quantity,sum(bool(lands[i].mana & right)
                                             for i in mana_lands.targets(lands,search)))
                            if k>extra:
                                possible &= compatible(t,left,n,right,k-extra,restrictions[j],permitted)
                actual |= possible
        return base, amount, actual
    return compare,permits


def evaluate(cards, *, opponent=GENERIC, session=None):
    """Test curve payments. By default, count opposing colors only toward generic mana."""
    return _measure(cards,opponent,session=session)


def recovered(cards, targets):
    """Fraction of all deals that miss symbols on curve but can pay at turn seven.

    Recheck only the requested physical costs, with the original positions,
    permissions and prices. A recovered hand had enough total mana on curve.
    """
    if not targets:
        return {}
    return _measure(cards,GENERIC,targets) or {}


def _permissions(pool, printed, line):
    """Select modes legal for the printed spell, including delayed casts."""
    return tuple((j,tuple(m for m in options
                         if (not m.minimum or (isinstance(printed,(int,float)) and printed>=m.minimum))
                         and (m.restrict in ("","legendary or colorless") or m.restrict in line.split())))
                 for j,(options,_,_) in enumerate(pool))


def _measure(cards, opponent, targets=None, *, session=None):
    size = sum(c["quantity"] for c in cards if c["role"]=="main")
    if size not in (98,99):
        return None
    land_index = {}
    lands,rocks,tests,notes = _inputs(cards,land_index=land_index)
    if not tests:
        return None
    support = {} if targets is None else None
    default = _solver(size,lands,rocks,opponent,cards=cards,support=support)
    # Reuse the same seat, redraws, card positions and source assignments
    # for follow-up tests within this one evaluation. Never serialize them.
    if session is not None:
        session["deals"] = lands,rocks,land_index,default
    reserve_slot = (any(m.reserve and m.reserve!="land" for options,_,_ in rocks for m in options)
                    or any(v.creature_output or v.enchantment_output or v.needs_body for v in lands))
    makers = {oid for _,oid,_ in rocks}
    modes = {oid:" or ".join(dict.fromkeys(m.note for m in options if m.note))
             for options,oid,_ in rocks if any(m.note for m in options)}
    flex = sum(v.back_face for v in lands)
    without = {}
    sums = [0,0,0,0]
    fast_land = any(v.pregame or v.amount>1 or v.creature_output or v.enchantment_output for v in lands)
    rows = {}
    slots = 0
    for c,price,code,line,choices in tests:
        key = c["oracleId"]
        if targets is not None and key not in targets:
            continue
        solve,permits = default
        pool = rocks
        if notes.get(key,{}).get("landFace"):
            # Testing the spell reserves that physical copy. It cannot
            # supply a land drop or help this particular opening hand.
            if key not in without:
                rest,others,_,_ = _inputs(cards,omit_back=key)
                without[key] = (_solver(size,rest,others,opponent,cards=cards),others)
            (solve,permits),pool = without[key]
        def payment(test_price,test_line):
            # A paid optional mode does not change the printed mana value.
            printed = c.get("mana_value") if choices and not isinstance(choices[0],CastFace) else test_price[0]
            allowed = _permissions(pool,printed,test_line)
            args = (test_price,key if key in makers or reserve_slot else None,allowed,
                    "legendary" in test_line.split(),permits(test_line))
            on_curve = solve(*args,test_price[0])
            if targets is None:
                if fast_land and test_price[0]>=2:
                    return on_curve + solve(*args,test_price[0]-1,True)
                return on_curve + (0,)
            # Keep a union of both windows for equal-cost modes. Count
            # each recovered deal once regardless of which face was used.
            return on_curve + (solve(*args,7)[2],)

        # A cheap Adventure spell must not inherit the creature face's
        # permission to use restricted mana. Start with no successful deals.
        masks = (0,0,0,0) if choices else payment(price,line)
        breakdown = []
        if choices:
            for choice in choices:
                if targets is not None and choice.value != price[0]:
                    continue
                bits = payment(cost(choice.code),getattr(choice,"line",line))
                if choice.value == price[0]:
                    # A deal that can pay for several choices succeeds once.
                    masks = tuple(a | b for a,b in zip(masks,bits))
                if targets is not None:
                    continue
                base,total,paid = (x.bit_count()/TRIALS for x in bits[:3])
                breakdown.append(dict(cost=choice.code,turn=choice.value,rule=choice.effect,
                                      extra=choice.extra,lands=base,enough=total,paid=paid))
        if targets is not None:
            rows[key] = (masks[1] & ~masks[2] & masks[3]).bit_count()/TRIALS
            continue
        hits = tuple(x.bit_count() for x in masks)
        n = c["quantity"]
        slots += n
        for j,v in enumerate(hits):
            sums[j] += n*v
        rows[key] = dict(cost=code,turn=price[0],lands=hits[0]/TRIALS,
                         enough=hits[1]/TRIALS,paid=hits[2]/TRIALS,earlyLand=hits[3]/TRIALS)
        if breakdown:
            rows[key]["choices"] = breakdown
            rows[key]["choiceType"] = "faces" if isinstance(choices[0],CastFace) else "spree"
            rows[key]["costOptions"] = list(dict.fromkeys(m.code for m in choices if m.value==price[0]))
    if targets is not None:
        return rows
    base,enough,paid,early_land = (v/(slots*TRIALS) for v in sums)
    dependent = [oid for oid,mode in notes.items() if mode.get("opponent")]
    dependent.extend(oid for options,oid,_ in rocks if any(m.outputs==(GENERIC,) for m in options))
    try:
        quality = land_quality.evaluate(cards,size,lands,land_index,tests,paid,early_land,support)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        # An optional land classification must never hide payment evidence.
        quality = {}
    try:
        starters = (_board_slots(cards,_nonland_slots(cards,lands,rocks))
                    if any(map(land_openings.conditional,lands)) else ())
        opening = land_openings.openings(lands,_hands(size,len(lands)),starters)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        opening = None
    try:
        income = draw_windows.measure(tests,lambda:_nonland_slots(cards,lands,rocks),
                                      rocks,_hands(size,len(lands)),default,_permissions)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        # Keep the mana and overall scores when optional draw evidence is incomplete.
        income = None
    try:
        triggered = land_triggers.measure(cards,land_index,tests,requirements)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        triggered = {}
    return dict(rating=round(10*paid+quality.get("bonus",0),2),quality=quality,earlyLand=early_land,
                drawWindows=income,landTriggers=triggered,
                opening=opening,
                paid=paid,enough=enough,lands=base,
                opponentSources=sorted(set(dependent)),
                colors=paid/enough if enough else None,tests=rows,slots=slots,
                landModes=notes,accelerators=sorted(makers),sourceNotes=modes,
                landCount=len(lands)-flex,flexLandCount=flex,trials=TRIALS)


def opponent_table(cards, baseline):
    """Only requested for a full report. Library scoring needs just one pass."""
    if not baseline or not baseline.get("opponentSources"):
        return None
    def totals(r):
        return {k:r[k] for k in ("rating","paid","lands","enough")}
    low = evaluate(cards,opponent=0)
    high = evaluate(cards,opponent=mask("WUBRG"))
    if not low or not high:
        return None
    return dict(none=totals(low),generic=totals(baseline),colors=totals(high))
