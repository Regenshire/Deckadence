"""Local Commander recommendations. Learn card affinity from bundled precons only."""
from collections import Counter, defaultdict
from contextlib import closing
from math import log, log10, sqrt
import json
import re
import sqlite3
from threading import Lock

from db import analysis_catalog
from db.database import get_custom_draft_digital_set_sql
from . import brackets, diagnostics, mana_lands, mana_support, removal, strategy_support


TYPES = ("Auto", "Mana Base", "Game Plan", "Interaction", "Speed",
         "Mixed Removal", "Creature Removal", "Artifact Removal", "Enchantment Removal")
TARGETS = dict(C="creature", A="artifact", E="enchantment")
EDITION = brackets.EDITIONS[1]
_THEMES = {
    "counters": r"proliferate|\+1/\+1 counters?|(?:put|double|move)[^.]{0,75} counters? (?:on|from)|(?:with|no|have) (?:a |one or more |a \w+ )?counters? on",
    "tokens": r"populate|(?<!controller )(?<!opponent )\bcreate [^.\n]{0,70}token|tokens? you control",
    "sacrifice": r"sacrifice (?:another|a |one or more)|whenever .*dies|whenever .*sacrifice",
    "graveyard": r"from your graveyard|in your graveyard|mill [a-z0-9]+|you discard",
    "artifacts": r"artifacts? (?:you control|card|spell|enters)|whenever .*artifact|for each artifact",
    "enchantments": r"constellation|enchantments? (?:you|card|spell|enters)|whenever .*enchantment",
    "lifegain": r"you gain [^.]{0,20}life|you gained life|lifelink",
    "landfall": r"landfall|whenever a land|additional land|lands? from your graveyard",
    "spells": r"magecraft|instant or sorcery|noncreature spell|cast (?:your |a )?second spell",
    "combat": r"whenever [^.\n]{1,50}(?:attacks?|combat damage)|attacking creatures",
    "equipment": r"equipped creature|equip |equipment you|modified creature",
    "blink": r"exile [^.\n]*you control[^.\n]*[.,] (?:then )?return",
    "discard": r"you discard|discards a card|madness ",
    "treasure": r"treasure token|treasures you control",
    "card draw": r"whenever you draw|second card each turn|cards? you've drawn",
    "poison": r"poison counter|infect\b|toxic \d",
    "legends": r"legendary (?:permanent|spell|creature)|historic spell",
}
_THEMES = {k: re.compile(v) for k, v in _THEMES.items()}
_MANA = re.compile(r"\badd (?:\{|one mana|two mana|an amount)|search your library for [^.\n]*land[^.\n]*battlefield")
_DRAW = re.compile(r"\bdraw (?:a|two|three|four|x|that many) cards?")
_ANSWER = re.compile(r"\b(?:destroy|exile|return) ((?:up to [^.\n]{1,15} )?(?:target|all|each|another target)\b[^.;\n]{0,110})")
_cache_lock = Lock()
_cache = {}


def _targets(text):
    """Classify the object of removal, not unrelated words in another ability."""
    hits = set()
    for match in _ANSWER.finditer(text):
        obj = match[1]
        if re.search(r"(?:of (?:the |a )?chosen type|of (?:the |a )?chosen color|of that type)", obj):
            choice = re.search(r"choose (?:a |an )?([a-z, ]+)\.\s*$", text[:match.start()])
            if choice:
                hits.update(k for k, word in TARGETS.items() if word in choice[1].split())
            continue
        if (re.search(r"\b(?:white|blue|black|red|green|snow|colorless|multicolored|monocolored) (?:nonland )?permanents?\b", obj)
                or "graveyard" in obj or "you own" in obj or "you control" in obj and "don't control" not in obj
                or re.search(r"cards?\b|spells?\b|tokens?\b|(?:of your choice|of their choice) from", obj)
                or re.search(r"\breturn (?:it|them|that card) to the battlefield", text)
                or "unless" in obj and "controller pays" in obj):
            continue
        if match[0].startswith("return") and not re.search(r"owner.s? hands?", obj):
            continue
        obj = re.split(r"\b(?:with|that|whose|if|unless|its|then|except)\b", obj)[0]
        for k, word in TARGETS.items():
            if re.search(rf"\b{word}s?\b", obj) or (
                    re.search(r"\bpermanents?\b", obj) and not re.search(rf"\bnon{word}\b", obj)
                    and not re.search(r"\b(?:creature|artifact|enchantment|land|planeswalker) permanents?", obj)):
                hits.add(k)
    if re.search(r"target creature (?:an opponent controls )?gets -[x1-9]/-[x1-9]|"
                 r"deals (?:[3-9]|[1-9]\d|x) damage to (?:any target|target creature)|"
                 r"(?:fights?|deals damage equal to its power to) target creature (?:you don't control|an opponent controls)", text):
        hits.add("C")
    return "".join(k for k in TARGETS if k in hits)


def _answer_score(c):
    """Use the cost of actually answering a threat, including activation fees."""
    route = removal.removal(c)
    if not route or route.total is None:
        return -5
    value = 1.6 * (3 - route.total) + (2 if route.instant else 0)
    if route.x:
        value -= 4
    if not route.immediate:
        value -= 1.5
    if route.kind in ("condition", "optional") or route.limited:
        value -= 3
    return value


def _features(card, tags):
    text = re.sub(r"\([^()]*\)", "", card["text"].lower())
    line = card["type_line"].split(" // ")[0]
    land = "Land" in line
    roles = set()
    hits = _targets(text)
    if land:
        roles.add("Mana Base")
    else:
        if hits or tags.intersection(("Interaction", "Board wipes", "Protection")) or "counter target" in text:
            roles.add("Interaction")
        if card["mana_value"] <= 3 and ("Ramp" in tags or _MANA.search(text)):
            source = mana_support.source(card)
            # Require a working mana route. Temporary token production, filtering
            # and a search that puts a land into hand aren't early acceleration.
            if (source.fast or source.budget is not None and source.budget <= 3 and source.reusable or
                    re.search(r"search your library for [^.\n]*\b(?:land|forest|plains|island|swamp|mountain)\b[^.\n]*onto the battlefield", text)
                    or re.search(r"creatures? you control with [^.\n]*counters? [^.\n]*add \{", text)):
                roles.add("Speed")
    themes = {k for k, rx in _THEMES.items() if rx.search(text)}
    if "Creature" in line and " — " in line:
        themes.update("kindred " + k for k in line.split(" — ")[1].split())
    return dict(roles=roles, targets=hits, themes=themes, draw=bool(_DRAW.search(text)),
                answer=_answer_score(card) if hits else 0,
                category=brackets.GAME_CHANGERS.get(card["oracleId"], (False, None))[1])


def _index(source, query):
    path = analysis_catalog.index_path(source)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.25)) as db:
            yield from db.execute(query)
    except (OSError, sqlite3.Error):
        return


def _precons(db):
    """Binary inverse-document-frequency vectors for nearest-neighbor retrieval."""
    decks = []
    frequency = Counter()
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='simulator_precons'").fetchone():
        return decks, {}
    lists = []
    for raw, in db.execute("SELECT contents_json FROM simulator_precons WHERE deck_type='Commander Deck'"):
        data = json.loads(raw or "{}")
        lists.append({item["uuid"] for section in ("commander", "mainBoard")
                      for item in data.get(section, []) if item.get("uuid")})
    uuids = list(set().union(*lists))
    by_uuid = dict(db.execute("""SELECT cc.card_uuid,p.oracle_id FROM chaos_cards cc
            JOIN card_gameplay_printings p USING(scryfall_id)
            WHERE cc.card_uuid IN (SELECT value FROM json_each(?))""", (json.dumps(uuids),)))
    for printing_ids in lists:
        cards = {by_uuid[uid] for uid in printing_ids if uid in by_uuid}
        if cards:
            frequency.update(cards)
            decks.append(cards)
    weights = {key: log((1+len(decks))/n)**2 for key, n in frequency.items()}
    return [(deck, sqrt(sum(weights[c] for c in deck))) for deck in decks], weights


def _affinity(model, present):
    decks, weights = model
    scores = Counter()
    neighbors = []
    for deck, norm in decks:
        shared = deck & present
        if len(shared) >= 3 and norm:
            neighbors.append((sum(weights[c] for c in shared)/norm, deck))
    for weight, deck in sorted(neighbors, key=lambda t: -t[0])[:10]:
        for key in deck - present:
            scores[key] += weight * sqrt(weights[key])
    peak = max(scores.values(), default=0) or 1
    return {k: v/peak for k, v in scores.items()}


def _reference_data(db):
    tags = {oid: set(json.loads(data)) for oid, data in _index("oracle-tags", "SELECT * FROM roles")}
    combos = defaultdict(set)
    # The ingredients key is (oracle_id, combo_id). Grouping the small
    # membership table avoids joining against every detailed combo record.
    for x, y in _index("spellbook", """SELECT MIN(oracle_id),MAX(oracle_id) FROM ingredients
                                        GROUP BY combo_id HAVING COUNT(*)=2"""):
        combos[x].add(y)
        combos[y].add(x)
    return tags, _precons(db), combos


def _build(db, tags, uuids=None):
    """Use indexed lookups for a personal collection, or load the full library once."""
    by_uuid, prints = {}, {}
    digital = get_custom_draft_digital_set_sql()
    subset = "AND cc.card_uuid IN (SELECT value FROM json_each(?))" if uuids is not None else ""
    params = (json.dumps(list(uuids)),) if subset else ()
    for uid, key, rank, num in db.execute(f"""
            SELECT cc.card_uuid,p.oracle_id,cc.edhrec_rank,cc.collector_number
            FROM chaos_cards cc JOIN card_gameplay_printings p USING(scryfall_id)
            JOIN sets s ON cc.set_code=s.set_code
            WHERE NOT {digital} AND NOT EXISTS (SELECT 1 FROM custom_cards x WHERE x.card_uuid=cc.card_uuid)
            {subset} ORDER BY cc.is_booster DESC, s.release_date DESC, cc.card_uuid""", params):
        by_uuid[uid] = key
        if key not in prints and (subset or "†" not in (num or "")):
            prints[key] = (uid, rank or 100000)
    restrict = "AND oracle_id IN (SELECT value FROM json_each(?))" if subset else ""
    params = (json.dumps(list(prints)),) if subset else ()
    faces = defaultdict(list)
    for oid, text in db.execute(f"""SELECT oracle_id,oracle_text FROM card_gameplay_faces
                                 WHERE oracle_text IS NOT NULL {restrict} ORDER BY oracle_id,face_index""", params):
        faces[oid].append(text)
    pool = {}
    for oid, name, line, mv, identity, produces, rules, cost, power, toughness, words, colors, layout in db.execute(f"""
            SELECT oracle_id,card_name,type_line,mana_value,color_identity_json,produced_mana_json,oracle_text,
                   mana_cost,power,toughness,keywords_json,colors_json,layout
            FROM card_gameplay WHERE commander_legality='legal' AND has_paper_printing=1 {restrict}""", params):
        if oid not in prints or not line:
            continue
        uid, rank = prints[oid]
        card = dict(oracleId=oid, name=name, type_line=line, mana_value=mv or 0,
                    identity=set(json.loads(identity or "[]")), produces=set(json.loads(produces or "[]")),
                    text=rules or "\n".join(faces[oid]), printing=uid, rank=rank)
        card.update(card_name=name, mana_cost=cost, power=power, toughness=toughness, layout=layout,
                    keywords=json.loads(words or "[]"), colors=json.loads(colors or "[]"),
                    roleTags=tags.get(oid, frozenset()))
        pool[oid] = card
    return pool, by_uuid


def _model(db, uuids=None):
    # Only the public card pool and bundled lists are cached, never a user's cards.
    versions = tuple(map(tuple, db.execute("""SELECT * FROM import_metadata WHERE metadata_key IN
                                          ('gameplay_catalog_v1','simulator_precons_source') ORDER BY metadata_key""")))
    paths = [analysis_catalog.index_path(s) for s in ("spellbook", "oracle-tags")]
    key = (db.execute("PRAGMA database_list").fetchone()[2], versions,
           *(p.stat().st_mtime_ns if p.exists() else None for p in paths))
    with _cache_lock:
        if _cache.get("key") != key:
            _cache.clear()
            _cache.update(key=key, reference=_reference_data(db))
        tags, neighbors, combos = _cache["reference"]
        if uuids is None and "library" not in _cache:
            _cache["library"] = _build(db, tags)
        if "library" in _cache:
            pool, by_uuid = _cache["library"]
            return pool, by_uuid, neighbors, combos
    pool, by_uuid = _build(db, tags, uuids)
    return pool, by_uuid, neighbors, combos


def _annotate(card):
    # A collection request only needs features for the deck and its eligible lots.
    # Publish the complete set together, so readers never see a partial record.
    if "themes" not in card:
        card.update(_features(card, card["roleTags"]))
    return card


def _profile(main):
    counts = Counter()
    for c in main:
        counts.update(c["themes"])
    lead = {k for c in main if c["leader"] for k in c["themes"]}
    leader_text = "\n".join(c["text"].lower() for c in main if c["leader"])
    profile = {}
    for k, n in counts.items():
        if k.startswith("kindred "):
            kind = k[8:].lower()
            if n >= 18 or n >= 5 and re.search(r"\b"+re.escape(kind)+r"(?:s|es)?\b", leader_text):
                profile[k] = 5
        elif n >= 8 or k in lead:
            profile[k] = min(3, n/5) + (2 if k in lead else 0)
    # Moving a finality counter or tracking a named land counter isn't a
    # general payoff for putting +1/+1 counters on creatures.
    if "counters" in profile and not re.search(r"proliferate|\+1/\+1 counter|with counters on", leader_text):
        profile["counters"] = min(profile["counters"], 1.5)
    return profile


def _strategy(deck, profile):
    """Check what a commander actually rewards before scoring keyword overlap."""
    leaders = [c for c in deck["cards"] if c["role"] != "main" and c.get("oracleId")]
    shared = strategy_support.matching_rules(leaders)
    leader_text = " ".join(c["text"].lower() for c in leaders)
    focus = {
        "toughness": "combat damage equal to its toughness" in leader_text,
        "entry": "gain offspring" in leader_text,
        "lands": "every land type" in leader_text or "land types among" in leader_text,
        "tokens": "attacking tokens" in leader_text or "tokens you control attack" in leader_text,
        "gear": "equipment" in leader_text and "equipped" in leader_text,
        "counters": "proliferate" in leader_text and "counter" in leader_text,
    }
    tribes = [k[8:] for k in profile if k.startswith("kindred ")]
    leader = deck["commander"]

    def match(c):
        text = c["text"].lower()
        line = c["type_line"].split(" // ")[0]
        result = []
        for pair in shared(c):
            _, reason = pair
            if reason == "Creatures with entry triggers" and not re.search(
                    r"\bwhen (?:this (?:artifact |enchantment )?creature|this permanent|this artifact) enters", text):
                continue
            if reason == "Permanents with counters" and "Land" in line:
                continue
            if reason == "Permanents with counters" and not re.search(
                    r"\+1/\+1 counter|shield counter|proliferate|counters? on (?:each|target) creature", text):
                continue
            if reason == "Toughness above power" and int(c["toughness"]) < 4:
                continue
            if pair not in result:
                result.append(pair)
        if focus["lands"] and re.search(r"land types? (?:among|you control)|\bdomain\b|for each (?:gate|forest|island) you control", text):
            result.insert(0, (leader, "Rewards for multiple land types"))
        if focus["tokens"] and re.search(r"create [^.\n]*creature tokens?|creature tokens? you control|populate", text):
            result.insert(0, (leader, "Creature tokens for combat"))
        if focus["counters"] and re.search(r"(?:one or more|twice that many)[^.\n]*counters? (?:would be |are )put", text):
            result.insert(0, (leader, "Increase the counters you place"))
        if focus["gear"] and re.search(r"equip abilities|equipment (?:enters|spell)|whenever [^.\n]*equipped creature", text):
            result.insert(0, (leader, "Payoffs for Equipment"))
        for kind in tribes:
            word = re.escape(kind.lower())
            if re.search(rf"\b{word}(?:s|es)? (?:creatures? |spells? )?(?:you control|you cast|enters|cards?)", text):
                result.insert(0, (leader or kind+" cards", kind+" support"))
            elif "Creature" in line and kind in line.split() and not result:
                result.append((leader or kind+" cards", kind+" synergy"))
        return result

    return match, focus


def _plan_score(c, profile, matches, focus):
    text = c["text"].lower()
    reasons = {reason for _, reason in matches}
    score = sum(profile[k] for k in c["themes"] & profile.keys())
    if focus["toughness"] or focus["lands"] or focus["gear"] or focus["entry"]:
        score *= .5
    if matches:
        score += 5 + min(3, 2*(len(reasons)-1))
    if "Toughness above power" in reasons:
        score += min(5, max(0, int(c["toughness"])-int(c["power"])-1))
        if "Defender" in c["keywords"]:
            score += 2
    if "Creatures with entry triggers" in reasons and c["mana_value"] <= 4:
        score += 3
    if "Rewards for multiple land types" in reasons or "Payoffs for Equipment" in reasons:
        score += 4
    if profile.get("counters", 0) >= 2 and "counters" in c["themes"]:
        if re.search(r"proliferate|twice that many|additional \+1/\+1 counter|double the number", text):
            score += 2.5
        if re.search(r"whenever [^.\n]*(?:counter|enters)|one or more [^.\n]*counter[^.\n]*would be put", text):
            score += 2
        if not re.search(r"\+1/\+1 counter|shield counter|proliferate|counters? on (?:a |each )?permanent", text):
            score -= 2
    if "tokens" in profile and re.search(r"twice that many|tokens? you control (?:get|have)|whenever [^.\n]*tokens?", text):
        score += 2
    if "equipment" in profile and re.search(r"equip abilities|whenever an equipment|equipped creatures you control", text):
        score += 2
    if "landfall" in profile and ("additional land" in text or "lands from your graveyard" in text):
        score += 2
    if any(reason.endswith(" support") for reason in reasons):
        score += 3
    return score


def _mana(c, colors):
    info = mana_lands.classify(c["type_line"].lower(), c["text"].lower(), frozenset(c["produces"]), frozenset(colors))
    return info, {k for k in colors if info.mana & mana_lands.mask(k)}


def _sources(main, colors):
    """Count direct sources and demand for the deck's least supported colors."""
    supply, demand = Counter(), Counter()
    for c in main:
        c["sources"] = set()
        if "Mana Base" in c["roles"]:
            c["land"], c["sources"] = _mana(c, colors)
            for k in c["sources"]:
                supply[k] += c["quantity"]
        else:
            demand.update(k for k in re.findall(r"[WUBRGC]", c["mana_cost"] or "") if k in colors)
    return {k: (1 + demand[k])/(1 + supply[k]) for k in colors}


def _reason(c, role, profile, main):
    shared = sorted(c["themes"] & profile.keys(), key=lambda k: (-profile[k], k))
    if role == "Game Plan" and c["match"]:
        leader, title = c["match"][0]
        if title == "Permanents with counters" and c["type_line"].startswith(("Sorcery", "Instant")):
            title = "Add counters to your board"
        who = leader.split(" // ")[0]
        intro = {
            "Creatures with entry triggers": f"With {who}, paying the offspring cost gives you another entry trigger from the token.",
            "One-power creatures": f"This creature has the base power that {who} rewards.",
            "Toughness above power": f"{who} lets this {c['power']}/{c['toughness']} creature deal combat damage using its toughness.",
            "Increase the counters you place": f"Builds a larger supply of counters for {who} to work with.",
            "Permanents with counters": f"This gives {who} another way to get counters into play.",
            "Add counters to your board": f"Set up creatures for {who} to proliferate.",
            "Enchantments with miracle": f"{who} can give this enchantment a reduced miracle cost.",
            "Creature tokens for combat": f"Provides support for the attacking tokens that {who} rewards.",
        }.get(title, f"Supports {who}.")
    elif role == "Game Plan" and shared:
        theme = shared[0]
        peers = [x["name"].split(" // ")[0] for x in main if theme in x["themes"]][:2]
        title = (theme[8:] + " synergy" if theme.startswith("kindred ") else "Support " + theme)
        if theme == "counters" and "proliferate" in c["text"].lower():
            title = "Build on existing counters"
            intro = "Proliferate can grow counters already placed by your deck."
        elif theme == "counters" and "+1/+1 counter" in c["text"].lower():
            title = "Add +1/+1 counter support"
            intro = "Works with the counter effects in " + " and ".join(peers) + "."
        else:
            intro = "Shares a theme with " + " and ".join(peers) + "."
    elif role == "Mana Base":
        title, intro = "Improve color access", "This land can supply " + " / ".join(sorted(c["sources"])) + "."
    elif role == "Speed":
        title, intro = "Develop mana earlier", "Adds acceleration at mana value " + str(int(c["mana_value"])) + "."
    elif c["targets"]:
        title = "Answer " + ", ".join(TARGETS[k]+"s" for k in c["targets"])
        intro = "Can be cast at instant speed." if "Instant" in c["type_line"] else ""
    elif role == "Interaction":
        title, intro = "Add interaction", "Gives you another way to respond to opposing plays."
    elif c["draw"]:
        title, intro = "Keep cards flowing", "Adds a way to draw into your next play."
    else:
        title, intro = "Support your game plan", "Appears in Commander lists with similar cards."
    rules = c["text"].strip().replace("\n", " ")
    excerpt = rules[:327].rsplit(" ", 1)[0]+"…" if len(rules)>330 else rules
    return title, "\n".join(filter(None, (intro, excerpt)))


def _cut(main, incoming, protected, profile, used):
    options = []
    for c in main:
        if (c["leader"] or c["oracleId"] in protected or c["oracleId"] in used or c["category"]
                or c["match"] or c["themes"] & profile.keys() or c["draw"] or "Speed" in c["roles"]):
            continue
        if "counters" in profile and re.search(r"\bcounters? (?:on|from)\b|proliferate|\bexplores?\b|\badapt \d|\bbolster \d|\bsupport \d", c["text"], re.I):
            continue
        if ("Mana Base" in c["roles"]) != ("Mana Base" in incoming["roles"]):
            continue
        if "Mana Base" in c["roles"]:
            if "Basic " in c["type_line"] or c["land"].entry not in ("tapped", "slow", "reveal", "typed"):
                continue
            if not incoming["sources"].issuperset(c["sources"]) or incoming.get("entry") != "open":
                continue
            if not c["sources"]:
                continue
        elif "Interaction" in c["roles"] and "Interaction" not in incoming["roles"]:
            continue
        elif c["targets"] and (not incoming["targets"] or
                               not set(c["targets"]).intersection(incoming["targets"])):
            continue
        elif "Interaction" in c["roles"] and c["mana_value"] <= 2:
            continue
        elif ("Board wipes" in c["roleTags"] and "Board wipes" not in incoming["roleTags"] or
              "Protection" in c["roleTags"] and "Protection" not in incoming["roleTags"] or
              "counter target" in c["text"].lower() and "counter target" not in incoming["text"].lower()):
            continue
        same_role = bool(c["roles"] & incoming["roles"])
        same_type = ("Creature" in c["type_line"]) == ("Creature" in incoming["type_line"])
        options.append((same_role, same_type, c["mana_value"], c["rank"], c["name"], c))
    return max(options, key=lambda t: t[:-1])[-1] if options else None


def recommend(db, deck, inventory, *, level, count, mode, only, cuts, allow, page):
    uuids = set(inventory).union(c["printing"] for c in deck["cards"]) if only else None
    pool, by_uuid, neighbors, combos = _model(db, uuids)
    tier = min(level, 5)
    colors = set(deck["identity"])
    all_cards = deck["cards"] + deck["side"]
    present = {c.get("oracleId") for c in all_cards}
    names = {c["card_name"].casefold() for c in all_cards}
    free = {}
    for uid in inventory:
        if uid in by_uuid:
            free.setdefault(by_uuid[uid], uid)
    main = []
    gc = fast = 0
    for entry in deck["cards"]:
        key = entry.get("oracleId")
        cat = brackets.GAME_CHANGERS.get(key, (False, None))[1]
        gc += entry["quantity"] if cat else 0
        fast += entry["quantity"] if cat == "fastmana" else 0
        if key in pool:
            c = _annotate(pool[key])
            main.append(dict(c, printing=entry["printing"], leader=entry["role"] != "main",
                             quantity=entry["quantity"]))
    if not main or not deck["identity"]:
        raise ValueError("Deck Analysis needs identifiable cards and a color identity to suggest upgrades.")
    cap, subcap = (EDITION[key][tier-1] for key in ("limits", "fast"))
    remaining = 99 if cap is None else cap-gc
    fast_remaining = 99 if subcap is None else subcap-fast
    profile = _profile(main)
    match, focus = _strategy(deck, profile)
    for c in main:
        c["match"] = match(c)
    demand = _sources(main, colors)
    affinity = _affinity(neighbors, {c["oracleId"] for c in main})
    main_ids = {c["oracleId"] for c in main}
    paired = {other for key in main_ids for other in combos.get(key, ())}
    protected = paired & main_ids
    review = EDITION["review"]
    avoid_pairs = tier in review["pair"]
    restricted = {kind for kind in ("land", "turn") if tier in review[kind]}
    coverage = Counter(role for c in main for role in c["roles"])
    ranked = []
    for key in (free if only else pool):
        c = pool.get(key)
        if (not c or key in present or c["name"].casefold() in names or
                not c["identity"] <= colors or "Basic Land" in c["type_line"] or
                (avoid_pairs and key in paired)):
            continue
        _annotate(c)
        cat = c["category"]
        if cat and (not allow or remaining <= 0 or (cat == "fastmana" and fast_remaining <= 0)):
            continue
        roles = c["roles"]
        targets = c["targets"]
        related = affinity.get(key, 0)
        land = "Mana Base" in roles
        sources = set()
        if land:
            mana, sources = _mana(c, colors)
            if len(sources) < min(len(colors), 2) or mana.needs_body:
                continue
        if mode.endswith("Removal"):
            if not targets or (mode != "Mixed Removal" and mode[0] not in targets):
                continue
            role = "Interaction"
        elif mode not in ("Auto", "Game Plan"):
            if mode not in roles:
                continue
            role = mode
        matches = [] if land else match(c)
        fit = _plan_score(c, profile, matches, focus)
        if mode == "Game Plan":
            if land or (fit < 2 and not related):
                continue
            role = mode
        elif mode == "Auto":
            if land:
                role = "Mana Base"
            elif fit >= 2:
                role = "Game Plan"
            elif roles:
                role = "Speed" if "Speed" in roles else "Interaction"
            elif related or c["draw"]:
                role = "Game Plan"
            else:
                continue
        # Rank efficient, well-supported answers first at higher brackets.
        efficiency = max(0, 5-c["mana_value"])
        score = 2.3*(5-log10(max(1, c["rank"]))) + 5*related
        synergy = min(20, fit*1.9)
        if mode.endswith("Removal") or mode == "Speed":
            synergy *= .26
        elif land:
            synergy *= .18
        score += synergy + (level if cat else 0)
        if level == 6 and not land:
            score += 1.5*efficiency + (4 if key in paired else 0)
        if land:
            text = c["text"].lower()
            score += len(sources) + sum(min(1.5, demand[k]) for k in sources)
            score += {"open": 2, "fast": 1, "tapped": -4, "bounce": -3}.get(mana.entry, 0)
            if re.search(r"\{[12]\}, \{t\}: add one mana", text):
                score -= 4
        else:
            score += efficiency * (.25*level)
            if mode == "Game Plan":
                score += 2 if "Creature" in c["type_line"] or "Enchantment" in c["type_line"] else 0
                if "counters" in profile and "proliferate" in c["text"].lower():
                    score += 4
            else:
                score += 1.6*len(targets) + ("Instant" in c["type_line"])
        if mode.endswith("Removal"):
            score += c["answer"] + .3*len(targets)
            if re.search(r"with flying|you own|its owner's hand|with mana value|attacking creature|blocking creature", c["text"], re.I):
                score -= 2
        elif mode == "Interaction" and targets:
            score += c["answer"]*.75
        elif mode == "Auto" and targets:
            score += min(1, c["answer"]*.45)
        if role == "Speed":
            score += 1.5*efficiency
        if mode == "Auto" and role in ("Interaction", "Speed"):
            score += max(0, 9-coverage[role]) * .4
        ranked.append((score, key, role, sources, matches))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    if page and ranked:
        start = page*min(count, max(1, len(ranked)//2)) % len(ranked)
        ranked = ranked[start:] + ranked[:start]
    if allow and remaining > 0:
        # Honor Yes with the strongest eligible Game Changer, then rank normally.
        preferred = next((row for row in ranked if pool[row[1]]["category"]), None)
        if preferred:
            ranked.remove(preferred)
            ranked.insert(0, preferred)
    result, used = [], set()
    needed = set(TARGETS)
    # For Mixed Removal, cover the three permanent types before repeating one.
    for coverage_pass in ([True, False] if mode == "Mixed Removal" else [False]):
        for _, key, role, sources, matches in ranked:
            if len(result) >= count or (coverage_pass and not needed):
                break
            c = pool[key]
            if (key in used or (avoid_pairs and key in paired) or
                    (coverage_pass and not needed.intersection(c["targets"]))):
                continue
            if c["category"] and (remaining <= 0 or c["category"] == "fastmana" and fast_remaining <= 0):
                continue
            if mode == "Auto" and cuts and role == "Mana Base" and sum(
                    p["type"] == role for p in result) >= max(1, count//3):
                continue
            if restricted and any(p["kind"] in restricted for p in diagnostics.patterns([c])):
                continue
            add = dict(c, sources=sources, match=matches, printing=free.get(key, c["printing"]))
            if "Mana Base" in c["roles"]:
                add["entry"] = _mana(c, colors)[0].entry
            out = _cut(main, add, protected, profile, used) if cuts else None
            if cuts and not out:
                continue
            title, why = _reason(add, role, profile, main)
            cost = ""
            if out:
                used.add(out["oracleId"])
                delta = out["mana_value"]-c["mana_value"]
                if "Mana Base" in c["roles"]:
                    comparison = "Keeps the same colors available with a faster land."
                elif delta > 0 and "{X}" not in (c["mana_cost"] or ""):
                    comparison = f"Lowers this slot’s mana value by {delta:g}."
                elif delta < 0:
                    comparison = f"Raises this slot’s mana value by {-delta:g}."
                else:
                    comparison = "Keeps this slot’s mana value."
                lost = out["text"].strip()
                cost = comparison + " You give up " + out["name"] + ".\n" + (lost[:235].rsplit(" ", 1)[0]+"…" if len(lost)>240 else lost)
            result.append(dict(idx=len(result), type=role, targets=c["targets"], title=title,
                               why=why, cost=cost, add=add["printing"], out=out["printing"] if out else None))
            needed.difference_update(c["targets"])
            used.add(key)
            paired.update(combos.get(key, ()))
            remaining -= int(bool(c["category"]))
            fast_remaining -= int(c["category"] == "fastmana")
    notes = []
    if not deck["commander"]:
        notes.append("Using deck colors until a commander is selected.")
    if avoid_pairs and not combos:
        notes.append("The local combo index is unavailable.")
    if gc > (cap if cap is not None else gc) or fast > (subcap if subcap is not None else fast):
        notes.append("The current deck already exceeds the target limits.")
    if any(row["kind"] in restricted for row in diagnostics.patterns(deck["cards"])) or (avoid_pairs and protected):
        notes.append("Review existing play patterns in Bracket Lab.")
    return dict(pairs=result, notes=notes, gc=gc, fast=fast, cap=cap, fastCap=subcap,
                sideCount=sum(c["quantity"] for c in deck["side"]))
