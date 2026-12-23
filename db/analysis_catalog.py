"""Read-only, replaceable local indexes of public data. No deck is sent upstream."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import gzip
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import time
from urllib.parse import urlsplit

import requests
import paths
from . import combo_setup

LOG = logging.getLogger(__name__)
TAG_SOURCE = "https://api.scryfall.com/bulk-data"
COMBO_SOURCE = "https://json.commanderspellbook.com/variants.json.gz"
VERSION = 1
FRESH_SECONDS = 7 * 86400
_lock = threading.Lock()


def index_path(source):
    return Path(paths.DATA_ROOT_DIR) / "cache" / f"{source}-v{VERSION}.sqlite3"


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def variants(stream):
    """Stream a single JSON array without retaining the ~800 MB document."""
    decoder = json.JSONDecoder()
    chunk = 256 * 1024
    buf = stream.read(chunk)
    start = re.search(r'"variants"\s*:\s*\[', buf)
    if not start:
        raise ValueError("Missing Spellbook variants array.")
    pos = start.end()
    first = True
    eof = False
    while True:
        if not eof and len(buf) - pos < 65536:
            more = stream.read(chunk)
            buf, pos, eof = buf[pos:] + more, 0, not more
        while pos < len(buf) and buf[pos].isspace():
            pos += 1
        if buf[pos:pos+1] == "]":
            # The export also includes a table of retired variant aliases.
            # Consume the whole gzip stream to verify the CRC.
            tail = buf[pos+1:]
            while block := stream.read(chunk):
                tail = (tail[-10:] + block)
            if not tail.rstrip().endswith("}"):
                raise ValueError("Invalid Spellbook footer.")
            return
        if not first:
            if buf[pos:pos+1] != ",":
                raise ValueError("Truncated Spellbook data.")
            pos += 1
        first = False
        while pos < len(buf) and buf[pos].isspace():
            pos += 1
        while True:
            try:
                variant, pos = decoder.raw_decode(buf, pos)
                break
            except json.JSONDecodeError:
                if eof or len(buf) - pos > 4 * 1024 * 1024:
                    raise
                more = stream.read(chunk)
                buf, pos, eof = buf[pos:] + more, 0, not more
        yield variant


def _ingredient(item, template=False):
    card = item["template" if template else "card"]
    result = {"name": card["name"], "quantity": int(item.get("quantity", 1))}
    if not template:
        result["oracleId"] = card["oracleId"]
    if item.get("mustBeCommander"):
        result["commander"] = True
    result["zones"] = item.get("zoneLocations", [])
    result["states"] = [item[key] for key in ("battlefieldCardState", "exileCardState",
                        "libraryCardState", "graveyardCardState") if item.get(key)]
    return result


def _combos(db, source):
    db.executescript("""
        CREATE TABLE combos (id TEXT PRIMARY KEY, identity TEXT, n INTEGER, detail TEXT);
        CREATE TABLE ingredients (oracle_id TEXT, combo_id TEXT, PRIMARY KEY(oracle_id, combo_id)) WITHOUT ROWID;
    """)
    count = 0
    with gzip.open(source, "rt", encoding="utf-8") as f:
        for v in variants(f):
            if v["status"] != "OK" or v["legalities"].get("commander") is not True or v.get("spoiler"):
                continue
            pieces = [_ingredient(item) for item in v["uses"]]
            ids = {c["oracleId"] for c in pieces}
            if not ids or not all(ids):
                continue
            requirements = [_ingredient(t, True) for t in v["requires"]]
            results = list(dict.fromkeys(p["feature"]["name"] for p in v["produces"]))
            results.sort(key=lambda x: (bool(re.search(r"triggers?| ETB| LTB|storm count", x)), len(x)))
            detail = dict(id=v["id"], pieces=pieces, requires=requirements, results=results,
                          mana=v.get("manaNeeded") or "", prerequisites=[v[k] for k in
                          ("easyPrerequisites", "notablePrerequisites") if v.get(k)],
                          steps=v.get("description") or "", notes=v.get("notes") or "")
            db.execute("INSERT INTO combos VALUES (?,?,?,?)", (v["id"], v["identity"], len(ids), _json(detail)))
            db.executemany("INSERT INTO ingredients VALUES (?,?)", ((oid, v["id"]) for oid in ids))
            count += 1
    return count


# A spell required in hand is another card slot. Cast history and storm
# are events, handled separately. Do not turn an opponent's card or a spell
# that is merely on the stack into a card the player must draw.
_EXTRA = re.compile(
    r"(?:\byou (?:must )?have |^)(?:at least )?"
    r"(?P<amount>an?|any|another|one|two|three|[123]) (?:additional |other )?"
    r"(?:(?P<kind>instant (?:and/or|or) sorcery|sorcery or instant|instant|sorcery|noncreature|"
    r"(?:artifact |enchantment )?creature|artifact|enchantment) )?"
    r"(?:(?:cards?|spells?)\b(?: in (?:your )?hand)?|in (?:your )?hand\b)"
    r"(?: with mana value (?P<limit>\d{1,3}) or less)?", re.I)


def extra_spell(record):
    for clause in record.get("prerequisites", ()):
        for text in clause.splitlines():
            text = " ".join(text.lower().split())
            match = _EXTRA.search(text)
            if not match or re.search(r"\b(?:if desired|optionally)\b",text[:match.start()]):
                continue
            if re.search(r"\bor (?:an? |your )?opponent\b|, or (?:you )?control\b|with mana value|only colorless mana|that can be cast for",text[match.end():]):
                continue
            wording = match[0]
            kind = (match["kind"] or "spell").replace(" and/or ", " or ")
            explicit = bool(re.search(r"\b(?:another|other|additional)\b",wording))
            if not match["kind"] and not (explicit and wording.startswith("you ") or "spell" in wording):
                continue
            if not re.search(r"\bin (?:your )?hand\b",wording):
                if not wording.startswith("you ") or wording.endswith(("card","cards")) or re.match(
                        r" (?:in|on|from) ",text[match.end():]):
                    continue
            quantity = {"two":2, "three":3, "2":2, "3":3}.get(match["amount"], 1)
            limit = int(match["limit"]) if match["limit"] else None
            if not match["kind"] and "card" in wording:
                kind = "card"
            in_hand = kind == "card" or ("card" in wording and kind not in ("instant or sorcery","instant","sorcery")
                                        and "cast" not in text and "cast" not in (record.get("steps") or "").lower())
            if quantity == 1:
                label = "Another " + kind
            else:
                noun = "cards" if in_hand else "spells"
                label = f"{quantity} additional " + (noun if kind in ("card","spell") else f"{kind} {noun}")
            if limit is not None:
                label += f" (mana value {limit} or less)"
            return dict(kind=kind, quantity=quantity, inHandOnly=in_hand, limit=limit, label=label)
    return None


def _starter_matches(card, need):
    if card.get("role") != "main":
        return False
    faces = card.get("faces_json") or [card]
    in_hand = need.get("inHandOnly", False)
    if in_hand or card.get("layout") not in ("adventure", "modal_dfc", "split"):
        faces = faces[:1]
    for face in faces:
        kinds = (face.get("type_line") or "").lower().split()
        value = face.get("mana_value")
        if not kinds or (not in_hand and ("land" in kinds or not face.get("mana_cost"))):
            continue
        if need["limit"] is not None and (value is None or value > need["limit"]):
            continue
        kind = need["kind"]
        if (kind in ("spell","card") or (kind == "noncreature" and "creature" not in kinds)
                or any(all(word in kinds for word in k.split()) for k in kind.split(" or "))):
            return True
    return False


def pair_type(record):
    """Classify stated requirements only. A match cannot prove intent or a win."""
    pieces = record["pieces"]
    if (len(pieces) != 2 or len({p["oracleId"] for p in pieces}) != 2 or
            any(p["quantity"] != 1 for p in pieces) or record["requires"] or
            record["wrongZone"] or record["missing"] or record.get("extraSpell") or extra_spell(record) or
            (record["setupRequirement"] if "setupRequirement" in record else combo_setup.requirement(record))):
        return None
    prerequisites = record["prerequisites"]
    # Equipping one named piece to the other adds no third piece.
    attachments = {a["name"]+" attached to "+b["name"]+"." for a,b in (pieces,pieces[::-1])}
    if any(re.search(r"\b(?:opponents?|another player)\b", p, re.I) for p in prerequisites):
        return "opponent"
    if (any(p.strip() not in attachments for p in prerequisites) or any(p["states"] for p in pieces) or
            any("E" in p["zones"] or "G" in p["zones"] for p in pieces)):
        return "setup"
    return "pair"


def _lookup_combos(db, cards, identity):
    counts = Counter()
    by_id = {c["oracleId"]: c for c in cards if c.get("oracleId")}
    leaders = set()
    for c in cards:
        if not c.get("oracleId") or c.get("layout") in ("token", "double_faced_token", "emblem"):
            continue
        counts[c["oracleId"]] += c["quantity"]
        if c["role"] in ("commander", "partner"):
            leaders.add(c["oracleId"])
    result = {"included": [], "conditional": [], "missing": []}
    # Count different Oracle identities first, then check quantities and the command zone.
    hits = Counter()
    ids = list(counts)
    for start in range(0, len(ids), 400):
        batch = ids[start:start+400]
        params = ",".join("?" for _ in batch)
        for key, n in db.execute(f"SELECT combo_id,COUNT(*) FROM ingredients WHERE oracle_id IN ({params}) GROUP BY combo_id", batch):
            hits[key] += n
    candidates = [k for k, n in hits.items() if n >= 2]
    for start in range(0, len(candidates), 400):
        batch = candidates[start:start+400]
        params = ",".join("?" for _ in batch)
        for key, colors, size, payload in db.execute(f"SELECT * FROM combos WHERE id IN ({params})", batch):
            if hits[key] < size-1:
                continue
            record = json.loads(payload)
            need = Counter()
            for piece in record["pieces"]:
                need[piece["oracleId"]] += piece["quantity"]
            missing = need - counts
            if sum(missing.values()) > 1:
                continue
            if missing and (not identity or set(colors)-set(identity+"C") or record["requires"]):
                continue
            wrong_zone = [p["name"] for p in record["pieces"] if p.get("commander") and p["oracleId"] not in leaders]
            if wrong_zone and missing:
                continue
            record.update(missing=dict(missing), wrongZone=wrong_zone)
            extra = extra_spell(record)
            if extra:
                # The named ingredients cannot also be the original spell.
                matches = [c for c in cards if c.get("oracleId") and c["oracleId"] not in need
                           and _starter_matches(c, extra)]
                extra["ids"] = sorted({c["oracleId"] for c in matches})
                extra["available"] = sum(c["quantity"] for c in matches)
                record["extraSpell"] = extra
            record["setupRequirement"] = combo_setup.requirement(record, by_id)
            record["pairType"] = pair_type(record)
            key = "missing" if missing else "conditional" if wrong_zone or record["requires"] or (extra and extra["available"] < extra["quantity"]) else "included"
            result[key].append(record)
    # Each pair has one summary entry. Prefer the least restrictive route
    # across variants. Preserve all the individual variants in Combo pieces.
    rank = {"pair": 0, "setup": 1, "opponent": 2}
    pairs = {}
    for key, items in list(result.items()):
        items.sort(key=lambda v: (len(v["pieces"])+len(v["requires"]), len(v["prerequisites"]), v["id"]))
        if key == "included":
            for variant in items:
                kind = variant["pairType"]
                if kind is None:
                    continue
                ids = tuple(sorted(p["oracleId"] for p in variant["pieces"]))
                if ids not in pairs or rank[kind] < rank[pairs[ids][0]]:
                    pairs[ids] = (kind, variant["id"])
        result[key+"Count"] = len(items)
        # Bound the response for very large or deliberately repetitive lists.
        result[key] = items[:150]
    result["identified"] = len(counts)
    # Build these from the full match set, before the 150-detail display limit.
    for kind, field in (("pair", "pairs"), ("setup", "setupPairs"), ("opponent", "opponentPairs")):
        result[field] = [{"ids": list(ids), "variant": variant}
                         for ids, (category, variant) in pairs.items() if category == kind]
    result["pairCount"] = len(result["pairs"])
    return result


# Store the precise supporting slug, not just the broad parent. Some tags
# have multiple parents, e.g. a land search also belongs to tutor-to-hand.
ROLE_ROOTS = {
    "Ramp": ("ramp", "cost-reducer"),
    "Card draw": ("draw",),
    "Interaction": ("removal", "counterspell"),
    "Board wipes": ("sweeper",),
    "Protection": ("protection",),
    "Tutors": ("tutor",),
    "Recursion": ("recursion",),
    "Tokens": ("repeatable-token-generator", "token-increaser", "copy-token", "creates-token-of-a-card"),
}


def _tags(db, source):
    with gzip.open(source, "rt", encoding="utf-8") as f:
        tags = {t["slug"]: t for t in map(json.loads, f) if t["type"] == "oracle"}
    by_id = {t["id"]: slug for slug, t in tags.items()}

    def family(root):
        if root not in tags:
            raise ValueError(f"Missing Scryfall tag {root}.")
        seen, pending = set(), [root]
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(by_id[k] for k in tags[name]["child_ids"])
        return seen

    families = {key: set().union(*(family(root) for root in roots)) for key, roots in ROLE_ROOTS.items()}
    families["Land search"] = family("tutor-land")
    families["Tutors"] -= families["Land search"] | family("tutor-from-opponent")
    families["Interaction"] -= families["Board wipes"]
    families["Protection"] -= family("protects-self")
    families["Card draw"].discard("repeatable-clues")
    families["Ramp"] -= {"cost-reducer-equip-ability", "cost-reducer-activated-ability"}
    evidence = defaultdict(lambda: defaultdict(list))
    for role, slugs in families.items():
        for slug in sorted(slugs):
            for link in tags[slug]["taggings"]:
                evidence[link["oracle_id"]][role].append(slug)
    for roles in evidence.values():
        if "Land search" in roles and "Tutors" in roles:
            # A destination alone (to-hand, to-battlefield) doesn't make
            # a land-only search into a second, unrestricted tutor.
            roles["Tutors"] = [s for s in roles["Tutors"] if not s.startswith("tutor-to-")]
            if not roles["Tutors"]:
                del roles["Tutors"]
        if "Board wipes" in roles and not set(roles.get("Interaction", [])) & {"spot-removal", "counterspell"}:
            roles.pop("Interaction", None)
    db.execute("CREATE TABLE roles (oracle_id TEXT PRIMARY KEY, evidence TEXT) WITHOUT ROWID")
    db.executemany("INSERT INTO roles VALUES (?,?)", ((oid, _json(roles)) for oid, roles in evidence.items()))
    return len(evidence)


def enrich(snapshot):
    """Analysis never fetches a remote resource, even if a local cache is missing."""
    cards = snapshot["cards"]
    for source in ("oracle-tags", "spellbook"):
        if source == "spellbook" and not snapshot["isCommander"]:
            continue
        path = index_path(source)
        try:
            if not path.is_file():
                continue
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.25)) as db:
                stamp = db.execute("SELECT stamp FROM metadata").fetchone()[0]
                if source == "spellbook":
                    snapshot["combos"] = dict(_lookup_combos(db, cards, snapshot["identity"]), updated=stamp)
                else:
                    ids = list({c["oracleId"] for c in cards if c.get("oracleId")})
                    tags = {}
                    for i in range(0, len(ids), 400):
                        batch = ids[i:i+400]
                        marks = ",".join("?" for _ in batch)
                        rows = db.execute(f"SELECT oracle_id,evidence FROM roles WHERE oracle_id IN ({marks})", batch)
                        tags.update((key, json.loads(value)) for key, value in rows)
                    for card in cards:
                        if card.get("oracleId"):
                            card["roleTags"] = tags.get(card["oracleId"], {})
                    snapshot["tagsUpdated"] = stamp
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError):
            LOG.warning("Cannot read optional %s index", source, exc_info=True)


def build_index(source, archive, stamp):
    # Build beside the previous index and publish only after validation.
    out = index_path(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA cache_size=-48000")
            count = (_combos if source == "spellbook" else _tags)(db, archive)
            minimum = 50000 if source == "spellbook" else 10000
            if count < minimum:
                raise ValueError(f"Incomplete {source} index ({count} records).")
            db.execute("CREATE TABLE metadata (stamp TEXT)")
            db.execute("INSERT INTO metadata VALUES (?)", (stamp,))
        os.replace(temp, out)
        return count
    finally:
        temp.unlink(missing_ok=True)


def _download(source, user_agent):
    out = index_path(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    stamp = None
    url = COMBO_SOURCE
    if source == "oracle-tags":
        with requests.get(TAG_SOURCE, headers=headers, timeout=(8, 25)) as response:
            response.raise_for_status()
            entry = next(x for x in response.json()["data"] if x["type"] == "oracle_tags")
            stamp = entry["updated_at"]
            url = entry["jsonl_download_uri"]
            if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "data.scryfall.io":
                raise ValueError("Unexpected Scryfall tag download location.")
        if out.exists():
            try:
                with closing(sqlite3.connect(out)) as db:
                    if db.execute("SELECT stamp FROM metadata").fetchone() == (stamp,):
                        os.utime(out, None)
                        return
            except sqlite3.Error:
                pass
    headers.update({"Accept":"application/gzip,application/json", "Accept-Encoding":"identity"})
    with requests.get(url, stream=True, headers=headers, timeout=(10, 60)) as response:
        response.raise_for_status()
        # Spellbook marks the .gz file as Content-Encoding: gzip. Keep its
        # compressed bytes and stream-decode once when building the index.
        stamp = stamp or datetime.now(timezone.utc).isoformat()
        with tempfile.TemporaryFile(dir=out.parent) as archive:
            for block in response.raw.stream(256 * 1024, decode_content=False):
                archive.write(block)
                if archive.tell() > 160 * 1024 * 1024:
                    raise ValueError("Unexpectedly large catalog download.")
            archive.seek(0)
            build_index(source, archive, stamp)


def refresh(user_agent, *, max_age=FRESH_SECONDS):
    if not _lock.acquire(blocking=False):
        return
    try:
        for source in ("oracle-tags", "spellbook"):
            try:
                path = index_path(source)
                if path.is_file() and time.time()-path.stat().st_mtime < max_age:
                    continue
                _download(source, user_agent)
            except Exception:
                LOG.warning("Keeping existing %s index after a refresh failure", source, exc_info=True)
    finally:
        _lock.release()


def start_refresh(user_agent, *, max_age=FRESH_SECONDS):
    threading.Thread(target=refresh, args=(user_agent,), kwargs={"max_age": max_age},
                     name="Commander reference data", daemon=True).start()
