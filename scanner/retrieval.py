"""Resolve camera readings against the printing library, independent of ownership and art.

Build once per library revision, off the capture thread. The resulting snapshot has
no open database handles and can be shared by workers. Results identify printings
only. A capture session owns the physical count, finish decision and catalogue write.
"""
from array import array
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from unicodedata import combining, normalize


@dataclass(frozen=True, slots=True)
class Reading:
    name: str = ""
    set_code: str = ""
    collector_number: str = ""
    # All codes compatible with the observed symbol. An empty tuple means unknown.
    symbol_codes: tuple[str, ...] = ()
    is_token: bool | None = None
    # True/False only for a verified List mark or its verified absence.
    list_mark: bool | None = None
    # Catalogue suffixes and promo codes are often absent from physical footers.
    printed_footer: bool = False
    silver_stamp: bool = False
    stamp_year: str = ""
    # Older frames can supply a copyright year and printed set size instead of a code.
    legacy_codes: tuple[str, ...] = ()
    # A review-only tie breaker for a title without a printed code or number.
    review_border: str = ""
    review_year: str = ""
    review_artists: tuple[str, ...] = ()
    promo_indicator: bool = False


def _title(value):
    text = normalize("NFKD", str(value or "").casefold())
    text = "".join(c for c in text if not combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def _code(value):
    return re.sub(r"\s+", "", str(value or "")).upper()


def _number(value):
    text = normalize("NFKC", str(value if value is not None else "")).upper()
    text = re.sub(r"\s+", "", text).lstrip("#")
    return re.sub(r"(?<=\d)/\d+$", "", text)


def _unpadded(number):
    # Keep the literal number too. Padding is only a secondary key.
    return re.sub(r"^0+(?=\d)", "", number)


_VARIANT_NUMBER = re.compile(r"(\d+)([A-Z★†Φ]{1,2})")


def _hidden_number(number):
    # Historical boxed and championship printings can add player initials
    # and a sideboard suffix around the original printed collector number.
    match = re.fullmatch(r"[A-Z]+(\d+)[A-Z]*", number)
    return _unpadded(match[1]) if match else None


def _ocr_number(number):
    # Never replace letters in an arbitrary prefix, suffix or reprint number.
    if re.fullmatch(r"[0-9OIL]+", number):
        return number.translate(str.maketrans("OIL", "011"))
    return number


def _trigrams(name):
    return {name[i:i + 3] for i in range(len(name) - 2)}


def _digital(games):
    if not games:
        return False
    try:
        modes = json.loads(games)
    except (ValueError, TypeError):
        return False
    return (isinstance(modes, list) and bool(modes)
            and all(mode in ("arena", "mtgo") for mode in modes))


@dataclass(frozen=True, slots=True)
class _Printing:
    uuid: str
    name: str
    code: str
    number: str
    layout: str
    token: bool
    # Some imported reprints retain the original expansion and number on paper.
    original_code: str = ""
    original_number: str = ""
    alternate_code: str = ""
    silver_stamp: bool = False
    stamp_year: str = ""
    finishes: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    border: str = ""
    frame: str = ""
    promo: bool = False

    def codes(self):
        return (self.code, self.original_code, self.alternate_code)


def _printings(db):
    have_default = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scryfall_default_cards'"
    ).fetchone()
    extra = "s.games, s.set_code" if have_default else "NULL, NULL"
    join = "LEFT JOIN scryfall_default_cards s ON s.scryfall_id=c.scryfall_id" if have_default else ""
    columns = {row[1] for row in db.execute("PRAGMA table_info(chaos_cards)")}
    promo = "c.promo_types_json" if "promo_types_json" in columns else "NULL"
    border = "c.border_color" if "border_color" in columns else "NULL"
    frame = "c.frame_version" if "frame_version" in columns else "NULL"
    # Project only the small metadata fields. Do not load face JSON or image columns.
    return db.execute(f"""
        SELECT c.card_uuid, c.card_name, c.set_code, c.collector_number,
               c.face_name, c.front_face_name, c.back_face_name,
               c.scryfall_id, c.layout, c.type_line, {extra}, {promo}, {border}, {frame}
        FROM chaos_cards c {join}
        ORDER BY c.set_code COLLATE NOCASE, c.collector_number COLLATE NOCASE
    """)


class PrintingIndex:
    """In-memory inverted indexes. Never scans the full library for an individual card."""

    @classmethod
    def open(cls, database=None, *, use_metadata=True):
        from paths import DATABASE_PATH, SET_LIST_PATH
        from . import metadata, legacy, valuation
        source = Path(database or DATABASE_PATH).resolve()
        local = use_metadata and source == Path(DATABASE_PATH).resolve()
        artists = {}
        extras = metadata.load(artists=artists) if local else {}
        older = legacy.load_sets(SET_LIST_PATH) if local else {}
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            quotes = valuation.load_quotes(db) if local else {}
            return cls(db, extras=extras, legacy_sets=older, quotes=quotes, artists=artists)

    def __init__(self, db, *, extras=None, legacy_sets=None, quotes=None, artists=None):
        self.quotes = quotes or {}
        self._early_titles = {}
        self._artists = {}
        artists = artists or {}
        if extras is None:
            extras = {}
        # The printed year can resolve a dated promo only when the local
        # metadata explicitly identifies the treatment and the release year.
        years = {}
        if db.execute("SELECT 1 FROM pragma_table_info('sets') WHERE name='release_date'").fetchone():
            years = {code: year[:4] for code, year in db.execute(
                "SELECT set_code, release_date FROM sets WHERE release_date IS NOT NULL")
                if isinstance(year, str) and year[:4].isdigit()}
        self.legacy_sets = legacy_sets or {}
        self._years = years
        self._standard_sets = set()
        block_sources = defaultdict(list)
        promo_blocks = {}
        columns = {row[1] for row in db.execute("PRAGMA table_info(sets)")}
        promo_sets = set()
        if "set_type" in columns:
            kinds = dict(db.execute("SELECT set_code, set_type FROM sets"))
            promo_sets = {_code(code) for code, kind in kinds.items() if kind == "promo"}
            self._standard_sets = {code for code, kind in kinds.items()
                                   if kind in ("core", "expansion", "commander", "duel_deck", "masters")}
        if {"set_code", "set_block", "set_type"} <= columns:
            for code, block, kind in db.execute("SELECT set_code, set_block, set_type FROM sets"):
                if block and kind == "promo":
                    promo_blocks[_code(code)] = block
                elif block and kind in ("expansion", "core"):
                    block_sources[block].append(_code(code))
        block_promos = {}
        self._cards = []
        self._by_title = defaultdict(list)
        self._by_number = defaultdict(list)
        self._by_pair = defaultdict(list)
        self._grams = defaultdict(lambda: array("I"))
        seen = {}
        # Shared codes and numbers repeat across the entire printing list.
        # Release these normalization caches after the index is built.
        clean = lru_cache(maxsize=65536)(_title)
        set_code = lru_cache(maxsize=2048)(_code)
        normalize_number = lru_cache(maxsize=4096)(_number)
        digital = lru_cache(maxsize=64)(_digital)
        for row in _printings(db):
            uid, name, code, number, face, front, back, sid, layout, types, games, alt, promo, border, frame = row
            if digital(games) or not uid or not name:
                continue
            code, number = set_code(code), normalize_number(number)
            finishes, aliases = extras.get(sid, ((), ()))
            if layout == "normal" and ("1993" <= years.get(code, "") <= "1998" or sid in artists):
                for printed in (name, *aliases):
                    compact = clean(printed).replace(" ", "")
                    previous = self._early_titles.setdefault(compact, printed)
                    if previous is not None and clean(previous) != clean(printed):
                        self._early_titles[compact] = None
            # A later printing can reuse the entire early frame and credit.
            # Apply the same evidence to all records carrying that artist.
            if sid in artists:
                self._artists[uid] = clean(artists[sid]).replace(" ", "")
            key = sid or uid
            idx = seen.get(key)
            if idx is None or front:
                original = re.fullmatch(r"([A-Z0-9]+)-(.+)", number) if code == "PLST" else None
                source, source_number = original.groups() if original else ("", "")
                token = "token" in (layout or "") or "Token" in (types or "").split(" — ")[0].split()
                # A P in the rarity slot is separate from both overprinted
                # stamps and the collector suffix used for promo packs.
                promo_face = (code in promo_sets or '"buyabox"' in (promo or "")
                              or '"bundle"' in (promo or "") or '"storechampionship"' in (promo or "")
                              or '"promopack"' in (promo or ""))
                card = _Printing(uid, name, code, number, layout or "", token,
                                 source, source_number, set_code(alt) if set_code(alt) != code else "",
                                 '"planeswalkerstamped"' in (promo or ""),
                                 years.get(code, "") if '"datestamped"' in (promo or "") else "",
                                 finishes, aliases, "black" if border == "black" else
                                 "white" if border == "white" else "", frame or "",
                                 promo_face and '"datestamped"' not in (promo or "")
                                 and '"planeswalkerstamped"' not in (promo or ""))
                if idx is None:
                    idx = seen[key] = len(self._cards)
                    self._cards.append(card)
                    for value in {number, source_number} - {""}:
                        n = _unpadded(value)
                        self._by_number[n].append(idx)
                        for sc in set(card.codes()) - {""}:
                            self._by_pair[sc, n].append(idx)
                else:
                    # Prefer the front UUID even when a back face was encountered first.
                    self._cards[idx] = card
            if code in promo_blocks and '"setpromo"' in (promo or ""):
                block_promos[idx] = promo_blocks[code]
            for alias in {name, face, front, back, *name.split(" // "), *aliases}:
                title = clean(alias)
                if title:
                    hits = self._by_title[title]
                    if not hits or hits[-1] != idx:
                        hits.append(idx)
        # Keep literal database queries distinct from a camera reading. A stamped
        # promo can show the base set's code and number even though its catalogue
        # record uses a P-prefixed set and a p/s suffix. Starred finishes and
        # alternate layouts also sometimes keep a plain printed number.
        self._printed_variants = defaultdict(list)
        self._set_codes = frozenset(code for code, _ in self._by_pair)
        siblings = defaultdict(list)
        for idx, card in enumerate(self._cards):
            suffix = _VARIANT_NUMBER.fullmatch(card.number)
            if not suffix and not (card.number.isdigit() and
                                   (card.code.startswith("P") or idx in block_promos)):
                continue
            key = _unpadded(suffix[1] if suffix else card.number)
            if suffix:
                siblings[card.code, key, card.name].append(idx)
            codes = [card.code] if suffix else []
            if card.code.startswith("P"):
                codes.append(card.code[1:])
            # A promo product can reuse multiple expansions' footers. Only
            # consider base cards in its own block with the same name and number.
            if idx in block_promos:
                codes.extend(block_sources.get(block_promos[idx], ()))
            for code in set(codes):
                originals = self._by_pair.get((code, key), ())
                if any(self._cards[base].name == card.name and self._cards[base].code == code
                       for base in originals):
                    self._printed_variants[code, key].append(idx)
                    if suffix and suffix[2] == "P" and card.silver_stamp and code != card.code:
                        # Explicit 115p with a base set code still refers to
                        # the stamped printing. Never manufacture this suffix.
                        self._printed_variants[code, _unpadded(card.number)].append(idx)
        # Some printings are catalogued solely as 12a, 12b, etc. Even if
        # no plain 12 exists, a camera reading of 12 can identify the family.
        for (code, key, _), group in siblings.items():
            if len(group) > 1:
                options = self._printed_variants[code, key]
                options.extend(idx for idx in group if idx not in options)
        self._names = tuple(self._by_title)
        for position, name in enumerate(self._names):
            for gram in _trigrams(name):
                self._grams[gram].append(position)

    def __len__(self):
        return len(self._cards)

    def early_title(self, text):
        """Require a unique older title, allowing only punctuation and spacing normalization."""
        compact = _title(text).replace(" ", "")
        return self._early_titles.get(compact) if len(compact) >= 3 else None

    def has_set_code(self, code):
        return _code(code) in self._set_codes

    def has_collector(self, code, number):
        return (_code(code), _unpadded(_number(number))) in self._by_pair

    def legacy_supported(self, item, year):
        """Require agreement with the library and check for hidden reprint prefixes."""
        code = item["set_code"]
        if code not in self._standard_sets or self._years.get(code) != year:
            return False
        number = _unpadded(item["collector_number"])
        for idx in self._by_title.get(_title(item["name"]), ()):
            other = self._cards[idx]
            if _hidden_number(other.number) == number:
                return False
        return True

    def _near_names(self, title):
        if len(title) < 4:
            return {}
        # Bound edit comparison to a shortlist. Approximate titles are review-only.
        overlap = Counter()
        for gram in sorted(_trigrams(title)):
            overlap.update(self._grams.get(gram, ()))
        result = {}
        for i, _ in overlap.most_common(20):
            alias = self._names[i]
            similarity = SequenceMatcher(None, title, alias, autojunk=False).ratio()
            if similarity >= 0.77:
                for idx in self._by_title[alias]:
                    result[idx] = max(similarity, result.get(idx, 0))
        return result

    def lookup(self, reading: Reading, limit=5):
        """Return a bounded, JSON-ready shortlist with explicit reasons, never a probability."""
        title = _title(reading.name)[:180]
        code = _code(reading.set_code)
        symbols = {_code(s) for s in reading.symbol_codes} - {""}
        number = _number(reading.collector_number)
        keys = {_unpadded(n) for n in (number, _ocr_number(number)) if n}
        exact = set(self._by_title.get(title, ()))
        near = self._near_names(title) if title and not exact else {}
        # Intersect reliable keys early. In particular, a basic land can have
        # hundreds of printings. Retain both sides of a contradictory reading.
        older = {_code(c) for c in reading.legacy_codes} - {""}
        sets = {code} if code else older or symbols
        pairs, variants, symbol_variants = set(), set(), set()
        for n in keys:
            if sets:
                for sc in sets:
                    pairs.update(self._by_pair.get((sc, n), ()))
                    if reading.printed_footer:
                        others = self._printed_variants.get((sc, n), ())
                        variants.update(others)
                        if sc in symbols:
                            symbol_variants.update(others)
            else:
                pairs.update(self._by_number.get(n, ()))
        pairs.update(variants)
        hidden = {i for i in exact if _hidden_number(self._cards[i].number) in keys} if older else set()
        pairs.update(hidden)
        pool = (exact & pairs) or (set(near) & pairs) or exact.union(near, pairs)
        # Several different physical promotions share "P 0001 / PRM",
        # including different illustrations of one title. The catalogue
        # assigns these products their own codes and collector numbers.
        shared_promo = reading.promo_indicator and code == "PRM" and bool(exact)
        if shared_promo:
            pool = exact
        ranked = []
        for idx in pool:
            card = self._cards[idx]
            matches, conflicts, weak = [], [], []
            if idx in exact:
                matches.append("name")
                if not sets and not number:
                    # Review hints may change the order, never eligibility.
                    if card.border and reading.review_border == card.border:
                        matches.append("border")
                    if reading.review_year and self._years.get(card.code) == reading.review_year:
                        matches.append("release_year")
                    if reading.review_artists and self._artists.get(card.uuid) in reading.review_artists:
                        matches.append("artist")
            elif idx in near:
                weak.append("similar_name")
            elif title:
                conflicts.append("name")
            if reading.promo_indicator and idx in exact and card.promo:
                matches.append("promo_indicator")
            if shared_promo:
                weak.append("shared_promo_footer")
            elif code:
                (matches if code in card.codes() or idx in variants else conflicts).append("set_code")
            if idx in hidden:
                weak.append("possible_reprint")
            elif older:
                (matches if older.intersection(card.codes()) or (idx in variants and (not code or code in older))
                 else conflicts).append("year_and_size")
            if symbols:
                (matches if symbols.intersection(card.codes()) or idx in symbol_variants
                 else conflicts).append("symbol")
            if number and not shared_promo:
                values = {card.number} - {""}
                if card.original_code and (not code or code == card.original_code):
                    values.add(card.original_number)
                suffix = _VARIANT_NUMBER.fullmatch(card.number) if idx in variants else None
                if idx in hidden or (suffix and _unpadded(number) == _unpadded(suffix[1])):
                    matches.append("shared_printed_number")
                elif number in values:
                    matches.append("number")
                elif _unpadded(number) in {_unpadded(v) for v in values}:
                    matches.append("padded_number")
                elif keys.intersection(_unpadded(v) for v in values):
                    weak.append("possible_ocr_number")
                else:
                    conflicts.append("number")
            if reading.is_token is not None:
                (matches if reading.is_token == card.token else conflicts).append("token")
            if reading.stamp_year:
                (matches if card.stamp_year == reading.stamp_year else conflicts).append("stamp_year")
            if reading.silver_stamp:
                (matches if card.silver_stamp else conflicts).append("silver_stamp")
            if reading.list_mark is not None:
                (matches if reading.list_mark == (card.code == "PLST") else conflicts).append("list_mark")
            # Never make a weak correction or a contradictory read an automatic choice.
            # Title and number must agree with a printed code or a strong symbol
            # suggestion. Test uniqueness across every compatible code before limiting.
            eligible = bool(title and sets and number and not conflicts and not weak)
            # A matching title plus footer takes priority over partial matches.
            rank = (eligible, -len(conflicts), len(matches), idx in exact, near.get(idx, 0))
            item = dict(card_uuid=card.uuid, name=card.name, set_code=card.code,
                        collector_number=card.number, layout=card.layout, is_token=card.token,
                        finishes=card.finishes, printed_names=card.aliases,
                        matches=matches, conflicts=conflicts, uncertain=weak)
            ranked.append((rank, item))

        # Fully tied alternatives have a reproducible order across library refreshes.
        ranked.sort(key=lambda p: (p[1]["set_code"], p[1]["collector_number"], p[1]["card_uuid"]))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        eligible_count = sum(rank[0] for rank, item in ranked)
        if not ranked:
            status, reason = "unresolved", "no_candidates"
        elif hidden:
            status, reason = "review", "variant_evidence_required"
        elif eligible_count == 1:
            status = "matched"
            reason = "unique_identifiers" if code else ("legacy_footer" if older else "symbol_and_text")
        elif eligible_count > 1:
            status = "review"
            reason = "variant_evidence_required" if variants.intersection(pool) else "ambiguous_printing"
        elif ranked[0][1]["conflicts"]:
            status, reason = "review", "conflicting_evidence"
        elif ranked[0][1]["uncertain"]:
            status, reason = "review", "uncertain_text"
        else:
            status, reason = "review", "partial_evidence"
        return dict(status=status, reason=reason, candidate_count=len(ranked),
                    candidates=[item for _, item in ranked[:max(1, min(20, limit))]])
