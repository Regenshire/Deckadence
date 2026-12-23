"""Derive report cards from the Deck Builder's current, saved card rows."""
from collections import Counter, OrderedDict
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
import logging
import re
import threading
import time

from db.database import ensure_column_exists, get_db_connection
from db.externaldeckdb import ensure_external_deck_schema
from .browser import BrowserUnavailable
from .edh import analyze, ReportError
from . import PROVIDERS, arcmind, lists, local_scoring, profile, scrycheck


def saved_reports(row):
    """Read original single-provider rows without discarding their verified scores."""
    data = json.loads(row["scores"])
    if not data or "power" in data:
        return {"edh": dict(scores=data, attempted=row["last_attempt"], error=row["error"])}
    return data


def ensure_schema():
    ensure_external_deck_schema()
    with closing(get_db_connection()) as db, db:
        lists.ensure_schema(db)
        db.execute("""CREATE TABLE IF NOT EXISTS deck_commander_reports (
            deck_id INTEGER PRIMARY KEY REFERENCES decks(deck_id) ON DELETE CASCADE,
            strategy TEXT NOT NULL DEFAULT '', plan TEXT NOT NULL DEFAULT '',
            report_tag TEXT NOT NULL DEFAULT '',
            bracket_override INTEGER CHECK(bracket_override BETWEEN 1 AND 5),
            version TEXT NOT NULL, updated_on TEXT NOT NULL,
            list_key TEXT NOT NULL, scores TEXT NOT NULL DEFAULT '{}',
            last_attempt INTEGER DEFAULT 0, error TEXT NOT NULL DEFAULT ''
        )""")
        columns = {c[1] for c in db.execute("PRAGMA table_info(deck_commander_reports)")}
        if not {"bracket_override", "report_tag"}.issubset(columns):
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            ensure_column_exists(db.cursor(), "deck_commander_reports", "bracket_override",
                                 "INTEGER CHECK(bracket_override BETWEEN 1 AND 5)")
            ensure_column_exists(db.cursor(), "deck_commander_reports", "report_tag", "TEXT NOT NULL DEFAULT ''")
        # Some legacy Deck Builder connections do not enable foreign key enforcement.
        db.execute("""CREATE TRIGGER IF NOT EXISTS delete_commander_report AFTER DELETE ON decks
                      BEGIN DELETE FROM deck_commander_reports WHERE deck_id = OLD.deck_id; END""")


def digest(items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def display_date(value):
    if value:
        try:
            stamp = datetime.fromisoformat(value.replace(" UTC", "+00:00").replace("Z", "+00:00"))
            return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc).astimezone().date().isoformat()
        except ValueError:
            pass
    return ""


def deck_data(db, deck_id, *, imported=None, edit=None, annotations=None, provider="local", persist=True):
    row = db.execute("""SELECT d.deck_name,d.updated_at_utc,d.created_at_utc,d.notes,r.*,
               s.external_id AS moxfield_id
        FROM decks d LEFT JOIN deck_commander_reports r USING(deck_id)
        LEFT JOIN deck_external_sources s ON s.deck_id=d.deck_id AND s.provider='moxfield'
        WHERE d.deck_id=? AND d.status='active' AND d.deck_format='Commander'""", (deck_id,)).fetchone()
    if not row:
        return None
    cards = db.execute("""SELECT dc.card_uuid, dc.card_name, dc.deck_role, dc.deck_zone, dc.quantity,
               cc.scryfall_id,cc.color_identity_json,cc.layout
        FROM deck_cards dc LEFT JOIN chaos_cards cc ON cc.card_uuid=dc.card_uuid
            AND (dc.deck_role!='main' OR instr(dc.card_name,' // ')>0)
        WHERE dc.deck_id=? ORDER BY dc.deck_zone,dc.deck_role,dc.card_name,dc.card_uuid""", (deck_id,)).fetchall()
    main = Counter()
    leaders = []
    count = 0
    for card in cards:
        if card["deck_zone"] != "deck":
            continue
        count += card["quantity"]
        if card["deck_role"] in {"commander", "partner"}:
            leaders.append(card)
        else:
            main[card["card_name"]] += card["quantity"]
    names = [c["card_name"] for c in leaders]
    eligible = (count == 100 and 1 <= len(leaders) <= 2 and leaders[0]["deck_role"] == "commander"
                and all(c["quantity"] == 1 for c in leaders))
    lines = "\n".join(f"{n} {name}" for name, n in sorted(main.items()))
    key = digest([names, lines, eligible])
    # Meld printings share the name of the combined back. ArcMind interprets
    # that as the same card twice. Keep identity and the saved deck unchanged.
    submitted = names
    if provider != "edh":
        meld = {c["card_name"]: c["card_name"].split(" // ")[0] for c in cards if c["layout"] == "meld"}
        if meld:
            submitted = [meld.get(name, name) for name in names]
            lines = "\n".join(f"{n} {meld.get(name, name)}" for name, n in sorted(main.items()))
    source = imported or {}
    strategy, plan = row["strategy"] or "", row["plan"] or ""
    if imported:
        if not strategy or strategy == source.get("previous_strategy"):
            strategy = source["strategy"]
        if not plan or plan == source.get("previous_plan"):
            plan = source["plan"]
    if edit is not None:
        strategy, plan = edit
    version = digest([row["deck_name"], strategy, plan, [tuple(c)[:5] for c in cards]])
    updated = row["updated_on"]
    if not row["version"]:
        updated = display_date(source.get("modified")) or display_date(row["updated_at_utc"] or row["created_at_utc"])
    elif version != row["version"]:
        updated = date.today().isoformat() if edit else (
            display_date(source.get("modified")) or display_date(row["updated_at_utc"]) or date.today().isoformat())
    if persist and row["version"] != version:
        db.execute("""INSERT INTO deck_commander_reports(deck_id, strategy, plan, version, updated_on, list_key)
            VALUES (?,?,?,?,?,?) ON CONFLICT(deck_id) DO UPDATE SET
                strategy=excluded.strategy, plan=excluded.plan, version=excluded.version, updated_on=excluded.updated_on,
                scores=CASE WHEN list_key=excluded.list_key THEN scores ELSE '{}' END,
                last_attempt=CASE WHEN list_key=excluded.list_key THEN last_attempt ELSE 0 END,
                error=CASE WHEN list_key=excluded.list_key THEN error ELSE '' END, list_key=excluded.list_key""",
                   (deck_id, strategy, plan, version, updated, key))
    # Local annotations survive reimports and do not change the deck version or cached scores.
    notes, override = row["notes"] or "", row["bracket_override"]
    # Analysis can read a pre-migration report before Commander Decks is first opened.
    tag = (row["report_tag"] or "") if "report_tag" in row.keys() else ""
    if persist and annotations and "tag" in annotations:
        tag = annotations["tag"]
        db.execute("UPDATE deck_commander_reports SET report_tag=? WHERE deck_id=?", (tag, deck_id))
    if persist and annotations and "notes" in annotations:
        notes = annotations["notes"]
        db.execute("UPDATE decks SET notes=? WHERE deck_id=?", (notes, deck_id))
    if persist and annotations and "bracketOverride" in annotations:
        override = annotations["bracketOverride"]
        db.execute("UPDATE deck_commander_reports SET bracket_override=? WHERE deck_id=?", (override, deck_id))
    current = row["list_key"] == key
    reports = saved_reports(row) if current else {}
    if reports.get("local", {}).get("scores", {}).get("modelVersion") != local_scoring.VERSION:
        if reports.get("local", {}).get("scores"):
            reports.pop("local")
    report = reports.get(provider, {})
    scores = report.get("scores", {})
    colors = set()
    for card in leaders:
        colors.update(json.loads(card["color_identity_json"] or "[]") or [])
    sid = leaders[0]["scryfall_id"] if leaders else ""
    moxfield_url = profile.deck_url(row["moxfield_id"])
    return dict(id=str(deck_id), name=row["deck_name"], commander=" & ".join(names),
                moxfieldLinked=bool(moxfield_url), moxfieldUrl=moxfield_url,
                identity="".join(c for c in "WUBRG" if c in colors) or "C",
                art=sid if re.fullmatch("[a-f0-9-]{36}", sid or "") else "",
                type=strategy, plan=plan, updatedOn=updated, count=count, eligible=eligible,
                tag=tag, notes=notes, bracketOverride=override, bracket=override or scores.get("bracket"),
                provider=provider, reports=reports, scores=scores, error=report.get("error", ""),
                version=version, key=key, leaders=submitted, cards=lines, attempted=report.get("attempted", 0))


def read(deck_id, **kwargs):
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return deck_data(db, deck_id, **kwargs)


def all_decks(provider="local"):
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        ids = db.execute("""SELECT deck_id FROM decks WHERE deck_format='Commander' AND status='active'
                            ORDER BY deck_name COLLATE NOCASE,deck_id""").fetchall()
        return [deck_data(db, row[0], provider=provider) for row in ids]


def analysis_url(deck):
    """Accept only provider report URLs for a verified score of this deck version."""
    pattern = {"arcmind": arcmind.ANALYSIS, "scrycheck": scrycheck.ANALYSIS}.get(deck["provider"])
    url = deck["scores"].get("deckUrl")
    if pattern and isinstance(url, str) and pattern.fullmatch(url) and deck["scores"].get("checked"):
        return url
    return ""


def scan(deck, *, force=False):
    provider = deck["provider"]
    try:
        args = (deck["leaders"][0], deck["cards"], *deck["leaders"][1:])
        if provider == "local":
            from . import analysis
            with closing(get_db_connection()) as db:
                db.execute("BEGIN")
                snapshot = analysis.snapshot(db, deck["id"], {})
                scores = local_scoring.evaluate(snapshot)
            if not scores:
                raise ValueError("Local score unavailable. Check the card data, deck construction and analysis indexes.")
        elif provider == "scrycheck":
            scores = scrycheck.analyze(*args, previous=deck["scores"], force=force)
        else:
            if provider not in ("edh", "arcmind"):
                raise ValueError("Unknown scoring provider.")
            scores = arcmind.analyze(*args) if provider == "arcmind" else analyze(*args)
        error = ""
    except (BrowserUnavailable, ReportError, ValueError) as exc:
        error = str(exc)
    except Exception:
        # Never log the provider URL. It contains the entire submitted list.
        error = ("Could not calculate this deck locally. Try refreshing its report."
                 if provider == "local" else f"Could not read {PROVIDERS[provider]}. Check your connection or try again later.")
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = deck_data(db, deck["id"], provider=provider)
        if current and current["key"] == deck["key"]:
            # Merge under the write lock. An earlier lookup for a different provider
            # may have finished since this deck was queued.
            reports = current["reports"]
            reports[provider] = dict(scores=current["scores"] if error else scores,
                                     error=error, attempted=int(time.time()))
            db.execute("""UPDATE deck_commander_reports SET scores=?,error='',last_attempt=0 WHERE deck_id=?""",
                       (json.dumps(reports), deck["id"]))


class Reports:
    """One serial provider queue per application, independent of the lifetime of a tab."""
    def __init__(self, allowed=lambda provider: True):
        self.allowed = allowed
        self.lock = threading.Lock()
        self.pending = OrderedDict()
        self.running = False
        self.next_request = {}

    def public(self, deck, *, refresh=False, force=False, priority=False):
        if not deck:
            return None
        item = {k: v for k, v in deck.items() if k not in ("key", "leaders", "cards", "attempted", "reports")}
        item["analysisUrl"] = analysis_url(deck)
        provider = deck["provider"]
        job = (deck["id"], provider)
        with self.lock:
            wait = 600 if deck["error"] else (604800 if provider == "arcmind" else 86400)
            if refresh and deck["eligible"] and (force or time.time() - deck["attempted"] > wait):
                if self.pending.get(job, (None,))[0] != deck["key"]:
                    self.pending[job] = (deck["key"], force)
                if priority or force:
                    self.pending.move_to_end(job, last=False)
                if not self.running:
                    self.running = True
                    threading.Thread(target=self._worker, daemon=True, name="Commander reports").start()
            item["pending"] = self.pending.get(job, (None,))[0] == deck["key"]
            item["comparison"] = {}
            for name, report in deck["reports"].items():
                score = report["scores"]
                if name in PROVIDERS and self.allowed(name) and score.get("checked"):
                    item["comparison"][name] = {k: score[k] for k in ("power", "bracket", "checked")}
        return item

    def _worker(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.running = False
                    return
                now = time.monotonic()
                job = next((j for j in self.pending if self.next_request.get(j[1], 0) <= now), None)
                if job:
                    deck_id, provider = job
                    key, force = self.pending[job]
            if not job:
                time.sleep(.5)
                continue
            try:
                deck = read(deck_id, provider=provider)
                if provider == "scrycheck" and not scrycheck.configured():
                    continue
                if deck and deck["eligible"] and deck["key"] == key and self.allowed(provider):
                    self.next_request[provider] = time.monotonic() + {"arcmind": 10, "scrycheck": 1.1}.get(provider, 0)
                    scan(deck, force=force)
            except Exception:
                logging.exception("Could not update Commander report for deck %s", deck_id)
            finally:
                with self.lock:
                    if self.pending.get(job, (None,))[0] == key:
                        del self.pending[job]
