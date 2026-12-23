"""Mana sources in opening draws, grouped by legal mode and activation time.

Each bit is a starting hand with a fixed draw order. A search must find a
remaining physical land. Lands with a free colorless mode keep that mode
when a spell does not qualify for the colored one.
"""
from functools import lru_cache
from typing import NamedTuple
import re

from . import opening_mana, board_mana

ARTIFACT_BURST = "{t}: add {c}{c}{c}. spend this mana only to cast artifact spells."
TRIALS = 4096
FULL = (1 << TRIALS) - 1
COLORS = "WUBRGC"
BASIC = dict(zip(("plains","island","swamp","mountain","forest"), COLORS))
# A conditional source can cover a generic payment without proving
# any particular colored pip or the explicit colorless symbol {C}.
GENERIC = 1 << len(COLORS)
ANY = (GENERIC << 1)-1
OPPONENT = re.compile(r"(?m)^\{t\}: add one mana of any color that a land an opponent controls could produce\.$")
_TYPES = re.compile(r"\b(plains|island|swamp|mountain|forest)\b")


def mask(symbols):
    return sum(1 << i for i,c in enumerate(COLORS) if c in symbols)


def counts(masks, cap=7):
    at_least = [FULL]+[0]*cap
    for bits in masks:
        for j in range(cap,0,-1):
            at_least[j] |= at_least[j-1] & bits
    return at_least


def _union(bits):
    result = 0
    for v in bits:
        result |= v
    return result


class Land(NamedTuple):
    mana: int
    entry: str
    types: tuple
    convert: tuple = ()
    check: tuple = ()
    unlock: tuple = ()
    extra: int = 0
    restrict: str = ""
    search: tuple = ()
    fetched_tapped: bool = False
    passage: bool = False
    fixed_choice: bool = False
    back_face: bool = False
    pregame: bool = False
    artifact: bool = False
    creature: bool = False
    creature_output: int = 0
    life: int = 0
    enchantment_output: int = 0
    enchantment: bool = False
    amount: int = 1
    # Independent of spell restrictions. A late activation must leave
    # the order of early land draws stable when sources are sorted.
    minimum_lands: int = 0
    threshold_output: int = 0
    color_cost: str = ""

    @property
    def needs_body(self):
        return self.color_cost in ("tap","sacrifice")

    def accepts(self, line):
        if not self.restrict:
            return False
        words = set(line.split())
        return any(set(term.split()).issubset(words) for term in self.restrict.split(" or "))


def ready_on_entry(land,field,turn):
    """Turn windows and land counts diverge after a missed or extra drop."""
    return (land.entry=="open" or land.entry=="firstThree" and 1<=turn<=3 or
            land.entry=="fast" and len(field)<=2 or land.entry=="slow" and len(field)>=2 or
            land.entry=="basics" and sum("basic" in item.types for item in field)>=2 or
            land.entry=="typed" and any(set(item.types).intersection(land.check) for item in field))


# Produced colors include modes that still need a payment or another
# permanent. Isolate those lines from the land's other mana abilities.
_COSTS = {
    "{t}, tap an untapped creature you control: add one mana of any color.": "tap",
    "{t}, sacrifice a creature: add one mana of any color.": "sacrifice",
    "{t}: add one mana of any color that a gate you control could produce.": "gate",
    "{2}, {t}: add x mana of any one color, where x is the number of other gates you control.": "gates",
    "{2}, {t}: choose a color. add an amount of mana of that color equal to your devotion to that color.": "devotion",
    "{2}, {t}: choose a color. add an amount of mana of that color equal to the number of creatures you control of the chosen type.": "tribe",
}
_COLOR_NOTES = {
    "tap":"Any color requires tapping an untapped creature. The curve test checks for a creature you could put in play first.",
    "sacrifice":"Any color costs a creature. The curve test checks for a creature you could sacrifice for this spell.",
    "gate":"Color depends on another Gate. Only the colorless tap counts toward the curve.",
    "gates":"Colored mana costs two mana and depends on other Gates. Only the colorless tap counts toward the curve.",
    "devotion":"Colored mana costs two mana and depends on devotion. Only the colorless tap counts toward the curve.",
    "tribe":"Colored mana costs two mana and depends on creatures of the chosen type. Only the colorless tap counts toward the curve.",
}


def entry_life(text):
    """Optional life paid on entry, distinct from life spent to tap for mana."""
    match = re.search(r"you may pay (\d+) life\. if you don['’]t, it enters (?:the battlefield )?tapped\.", text)
    return int(match[1]) if match else 0


def _names(text):
    return tuple(_TYPES.findall(text))


@lru_cache(maxsize=4096)
def classify(line, text, produces, identity, fixed_choice=False):
    words = set(line.split())
    types = tuple(sorted(words.intersection((*BASIC, "basic"))))
    natural = mask(produces) | mask({v for k,v in BASIC.items() if k in types})
    entry, check = "open", ()
    if re.search(r"enters (?:the battlefield )?tapped",text):
        entry = "tapped"
        if entry_life(text) or "unless you have two or more opponents" in text:
            entry = "open"
        elif "unless it's your first, second, or third turn of the game" in text.replace("’","'"):
            entry = "firstThree"
        elif "unless you control two or fewer other lands" in text:
            entry = "fast"
        elif "unless you control two or more other lands" in text:
            entry = "slow"
        elif "unless you control two or more basic lands" in text:
            entry = "basics"
        elif match := re.search(r"tapped unless you control an? ([^.\n]+)",text):
            if check := _names(match[1]):
                entry = "typed"
        elif match := re.search(r"you may reveal an? ([^.\n]+) card from your hand",text):
            if check := _names(match[1]):
                entry = "reveal"
        if "return a land you control" in text or "sacrifice it unless you return an untapped" in text:
            entry = "bounce"

    # Check mana clauses independently. A condition in a draw or removal
    # ability can't turn off the land's basic tap ability.
    if "land an opponent controls could produce" in text or "land you control could produce" in text:
        natural = 0
    if "commander's color identity" in text:
        natural = mask(identity) & ~mask("C")
    direct = mask({v for k,v in BASIC.items() if k in types})
    extra, unlock, restrict = 0, (), ""
    color_cost = ""
    for ability in text.splitlines():
        clause = ability.split(" (",1)[0]
        if clause in _COSTS:
            color_cost = _COSTS[clause]
            continue
        m = re.match(r"^\{t\}(?:, pay \d+ life)?: add ([^.\n]+)\.(.*)",ability)
        if not m:
            continue
        clause, rest = m.groups()
        colors = mask(re.findall(r"\{([WUBRGC])\}",clause.upper()))
        if clause == "one mana of any color":
            colors = mask("WUBRG")
        if "activate only if" in rest:
            if names := _names(rest):
                extra,unlock = colors,names
            continue
        if "spend this mana only" in rest:
            choice = re.search(r"only to cast (?:an? )?([a-z ]+?) spells?\b",rest)
            if choice:
                extra, restrict = colors,choice[1].strip()
            continue
        direct |= colors
    if color_cost or not produces or any(x in text for x in ("spend this mana only", "activate only if", "{1}, {t}: add one mana")):
        natural = direct
    if "if you played a land this turn, add" in text:
        if alt := re.search(r"if you played a land this turn, add \{([wubrgc])\} instead",text):
            natural = mask(alt[1].upper())

    convert = ()
    pair = re.search(r"^\{1\}, \{t\}: add \{([wubrg])\}\{([wubrg])\}\.",text,re.M)
    hybrid = re.search(r"^\{([wubrg])/([wubrg])\}, \{t\}: add \{\1\}\{\1\}, \{\1\}\{\2\}, or \{\2\}\{\2\}\.",text,re.M)
    if pair:
        natural = direct
        convert = (ANY,tuple(mask(c.upper()) for c in pair.groups()))
    elif hybrid:
        natural = direct
        key = mask("".join(hybrid.groups()).upper())
        convert = (key,(key,key))

    search = ()
    tapped = False
    query = re.search(r"(?:^\{t\}, (?:pay 1 life, )?sacrifice [^:\n]+: |"
                      r"^when [^\n]+ enters, sacrifice it\. when you do, )"
                      r"search your library for an? ([^.\n]+?) card, put it onto the battlefield( tapped)?",text,re.M)
    if query:
        search = search_terms(query[1])
        tapped = bool(query[2])
        natural = direct
    if not (natural or extra or convert or search) and OPPONENT.search(text):
        natural = GENERIC
    if opening_mana.pregame_land(text):
        return Land(mask("C"),entry,types,pregame=True)
    role = board_mana.kind(text)
    if role == board_mana.CREATURES:
        return Land(0,entry,types,creature_output=natural)
    if role == board_mana.ENCHANTMENTS:
        return Land(0,entry,types,enchantment_output=natural)
    # Only unconditional single-mode taps. A sacrifice, extra payment
    # or threshold must not turn a normal land into a permanent accelerator.
    if text=="{t}: add {c}{c}. activate only if you control five or more lands.":
        # Keep the conditional output out of unrestricted early fixing.
        return Land(0,entry,types,threshold_output=mask("C"),amount=2,minimum_lands=5)
    amount = 1
    if not (natural & ~mask("C")) and re.fullmatch(
            r"\{t\}: add \{c\}\{c\}\. this land deals 2 damage to you\.", text):
        amount = 2
    elif restrict=="artifact" and text==ARTIFACT_BURST:
        amount = 3
    return Land(natural,entry,types,convert,check,unlock,extra,restrict,search,tapped,
                "if you control four or more lands, untap" in text, fixed_choice,
                artifact="artifact" in words, creature="creature" in words, life=entry_life(text),
                enchantment="enchantment" in words, amount=amount, color_cost=color_cost)


def search_terms(phrase):
    return (("basic",) if "basic" in phrase.split() else ())+_names(phrase)


def targets(lands,query):
    if not query:
        return ()
    basic = query[0]=="basic"
    kinds = set(query[int(basic):])
    return tuple(i for i,land in enumerate(lands)
                 if (not basic or "basic" in land.types) and (not kinds or kinds.intersection(land.types))
                 and land.mana and not land.back_face)


def _fetch_count(rows, seen, cap):
    """Maximum simultaneous searches by hand, using the bipartite min cut.

    For any group of targets, only searches with other options can add to
    its remaining supply. Intersect these upper bounds. Only unions of
    eligible target sets can give a tighter bound than a smaller set.
    """
    if not rows:
        return ()
    if len(rows)==1:
        bits, valid = rows[0]
        return (bits & ~_depleted(valid,seen),)
    groups = {frozenset()}
    for valid in {v for _,v in rows}:
        groups.update([g | valid for g in groups])
        if len(groups)>64:
            # Bound work for unusual lists with many distinct restrictions.
            # Reserve a unique target for each search, most restricted first.
            used = list(seen)
            found = []
            for bits,choices in sorted(rows,key=lambda row:(len(row[1]),sorted(row[1]))):
                matches = 0
                for j in sorted(choices):
                    take = bits & ~used[j] & ~matches
                    used[j] |= take
                    matches |= take
                found.append(matches)
            return found
    n = min(cap,len(rows))
    best = [FULL]*n
    for g in groups:
        checks = [bits for bits,valid in rows if not valid.issubset(g)]
        checks.extend(FULL ^ seen[j] for j in g)
        cutoff = counts(checks,n)
        for k in range(n):
            best[k] &= cutoff[k+1]
    return best


def _depleted(indices,seen):
    """Deals where every matching physical card has already left the library."""
    empty = FULL
    for j in indices:
        empty &= seen[j]
    return empty


def supply(lands,hands,fetch_count=None):
    if fetch_count is None:
        def fetch_count(rows, turn):
            return _fetch_count(rows, hands[turn], turn)
    """Build payment masks once per deck. The final land drop must be live."""
    @lru_cache(None)
    def candidates(query):
        return targets(lands,query)

    @lru_cache(None)
    def control(t,kinds,omit=-1,need=1,hand=False):
        if t<need:
            return 0
        matches = [hands[t][i] for i,land in enumerate(lands)
                   if i!=omit and (not hand or not land.back_face) and any(k in land.types for k in kinds)]
        return _union(matches) if need==1 else counts(matches,need)[need]

    @lru_cache(None)
    def enough_drops(i,t,minimum):
        # Reserve this land's own drop. Tapped lands still count. A
        # bounce land cannot supply an extra physical land, and a search
        # cannot stand in for a permanent whose targets are exhausted.
        if t<minimum:
            return 0
        other,searches=[],[]
        for j,v in enumerate(lands):
            if i==j or v.entry=="bounce":
                continue
            if v.search and not v.mana:
                targets=frozenset(candidates(v.search))
                if targets:
                    searches.append((hands[t][j],targets))
            else:
                other.append(hands[t][j])
        if searches:
            other.extend(fetch_count(tuple(searches),t))
        return counts(other,minimum-1)[minimum-1]

    @lru_cache(None)
    def entry(i,t):
        land = lands[i]
        # Turn one can precede every opponent's first land drop.
        if t==1 and land.mana==GENERIC:
            return 0,0
        drawn = hands[t][i]
        if land.minimum_lands:
            active=drawn & enough_drops(i,t,land.minimum_lands)
            return active,active
        if land.creature:
            return (hands[t-1][i] if t>1 else 0),0
        if land.entry == "bounce":
            # Needs an earlier land to return. Treat the later replay as
            # one source, without credit for banking extra land drops.
            return (hands[t-1][i] & _union(hands[t-2][j] for j,v in enumerate(lands)
                    if j!=i and v.entry!="bounce") if t>=3 else 0),0
        if land.entry == "typed":
            ok = control(t-1,land.check,i)
        elif land.entry == "reveal":
            # Full land mana and a reveal require a spare land in hand.
            ok = control(t,land.check,i,hand=True) & counts(hands[t][:len(lands)],t+1)[t+1]
        elif land.entry == "basics":
            ok = control(t-1,("basic",),i,2)
        else:
            ok = FULL if (land.entry=="open" or land.entry in ("fast","firstThree") and t<=3
                          or land.entry=="slow" and t>=3) else 0
        now = drawn & ok
        old = hands[t-1][i] if t>1 else 0
        return old | now,now

    @lru_cache(None)
    def pool(t,u,skip=-1,permitted=0,search=(),quantity=1):
        ready = 0
        sources, fetch = [],[]
        seen = hands[t]
        for i,v in enumerate(lands):
            if i == skip:
                continue
            can,now = entry(i,t)
            if (v.mana | v.threshold_output) & u or (v.extra & u and permitted & (1<<i)):
                sources.append(can)
                ready |= now
                continue
            if v.extra & u and v.unlock and t>=2:
                enabled = control(t,v.unlock,i)
                sources.append(can & enabled)
                ready |= now & enabled
            if not v.search:
                continue
            # A tapped fetch can activate on a later turn. A fetched tapped
            # land also needs a turn, unless the stated untap condition holds.
            delay = int(v.entry=="tapped")
            forced = v.fetched_tapped and not (v.passage and t>=4)
            choices = candidates(v.search)
            free = frozenset(j for j in choices if lands[j].mana & u and
                             not forced and lands[j].entry=="open" and not lands[j].creature)
            all_types = frozenset(j for j in choices if lands[j].mana & u)
            if not all_types or t<=delay:
                continue
            early = hands[t-delay-1][i] if t>delay+1 else 0
            if early:
                fetch.append((early,all_types))
            if free:
                late = hands[t-delay][i] & ~early
                if late:
                    fetch.append((late,free))
                if not delay:
                    ready |= seen[i] & ~_depleted(free,seen)
        if search:
            options = frozenset(j for j in candidates(search) if lands[j].mana & u)
            if options:
                fetch.extend([(FULL,options)] * quantity)
                ready |= FULL ^ _depleted(options,seen)
        if fetch:
            sources.extend(fetch_count(tuple(fetch),t))
        values = counts(sources,t)
        values[t] &= ready
        return values
    @lru_cache(None)
    def reuse(t,left,right,first,second):
        # A dual can tap again after untapping. A fetch or a modal land
        # cannot choose a new target or face when the next spell is cast.
        common = []
        for i,v in enumerate(lands):
            modes = v.mana | v.threshold_output | (v.extra if v.unlock else 0)
            early = modes | (v.extra if first & (1<<i) else 0)
            late = modes | (v.extra if second & (1<<i) else 0)
            if early & left and late & right and (not v.fixed_choice or early & left & right):
                common.append(entry(i,t-1)[0])
            elif v.search:
                same = [j for j in candidates(v.search)
                        if lands[j].mana & left and lands[j].mana & right]
                if same:
                    common.append(hands[t-1][i] & ~_depleted(same,hands[t]))
        return counts(common,t-1)

    @lru_cache(None)
    def compatible(t,left,n,right,m,first,second,drops=None):
        # With k ordinary drops, paying n pips earlier and m pips now
        # needs at least n+m-k reusable sources, including any duals.
        if not n or not m:
            return FULL
        capacity = pool(t,ANY,-1,second)
        common = reuse(t,left,right,first,second)
        limit = 0
        limit_drops = t if drops is None else drops
        for overlap in range(max(0,n+m-limit_drops),min(n,m)+1):
            limit |= common[overlap] & capacity[n+m-overlap]
        return limit
    return pool,entry,compatible


def explain(land,lands):
    """Describe the modes used for this slot without requiring a full game state."""
    kinds = " or ".join(v.title() for v in land.check)
    entry = {"typed":"Prior land needed to enter untapped · "+kinds,
             "reveal":"Reveal to enter untapped · "+kinds,
             "fast":"Untapped through land three",
             "firstThree":"Untapped on your first three turns. Enters tapped from turn four, even after a missed land drop.",
             "slow":"Untapped from land three",
             "basics":"Untapped with two earlier basic lands",
             "tapped":"Enters tapped",
             "bounce":"Needs a land to return. One source counted from turn three.",
             "open":""}[land.entry]
    clauses = [entry] if entry else []
    if land.color_cost in _COLOR_NOTES:
        clauses.append(_COLOR_NOTES[land.color_cost])
    if land.life and land.entry=="open":
        clauses.append(f"Assumes you pay {land.life} life to enter untapped")
    if land.fixed_choice:
        clauses.append("Choose a land face once")
    if land.search:
        slots = len(targets(lands,land.search))
        info = f"{slots} eligible land"+("" if slots==1 else "s")+" before draws"
        if land.passage:
            info += ". Untapped from land four."
        elif land.fetched_tapped:
            info += ". Target enters tapped."
        clauses.append(info)
    if land.convert:
        clauses.append("Filter requires mana from another source")
    if land.unlock:
        clauses.append("Extra colors require "+" or ".join(v.title() for v in land.unlock))
    if land.minimum_lands:
        clauses.append(f"Two colorless mana only with {land.minimum_lands} lands in play, including this one. Assumes one land drop per turn.")
    elif land.amount==2:
        clauses.append("Two colorless mana per tap. You take 2 damage.")
    elif land.amount==3:
        clauses.append("Three colorless mana for casting artifact spells only.")
    elif land.restrict:
        clauses.append("Extra colors for "+land.restrict+" spells")
    if land.mana==GENERIC:
        clauses.append("Opponent’s land needed · generic costs only from turn two")
    if land.creature:
        clauses.append("A creature on entry. Tap for mana from the next turn.")
    if land.creature_output:
        clauses.append("One mana per creature in play. The curve test pays for earlier creatures and includes supported token creation on entry or resolution.")
    if land.enchantment_output:
        clauses.append("One mana per enchantment in play. The curve test pays for earlier enchantments and checks supported Aura targets.")
    if not land.mana and not (land.search or land.convert or land.extra or land.threshold_output or land.creature_output or land.enchantment_output):
        clauses.append("No independent mana assumed")
    alternate = land.creature_output | land.enchantment_output | land.extra | land.threshold_output | _union(land.convert[1] if land.convert else ())
    if land.needs_body:
        alternate |= mask("WUBRG")
    if land.pregame:
        alternate |= mask("WUBRG")
        clauses.append("Colorless normally. Any color instead with a luck counter in an opening hand "
                       "when going later. Assumes three of four seats and a spare card to exile.")
    if land.search:
        alternate |= _union(lands[j].mana for j in targets(lands,land.search))
    def symbols(bits):
        return "".join(k for k in COLORS if bits & mask(k))
    return dict(colors=symbols(land.mana), alternate=symbols(alternate), opponent=land.mana==GENERIC,
                note=" · ".join(clauses))
