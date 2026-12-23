"""Read-only Commander construction checks and card-level evidence (CR 702.124, 903)."""
from collections import defaultdict
import re

LANDS = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def _front(card):
    faces = card.get("faces_json") or []
    return faces[0] if faces else card


def _types(card):
    return (_front(card).get("type_line") or "").split(" // ")[0]


def _text(card):
    return (_front(card).get("oracle_text") or card.get("text") or "").replace("’", "'")


def _eligible(card):
    types = _types(card)
    text = _text(card)
    return (bool(re.search(r"\bcan be your commander\b", text, re.I)) or
            ("Legendary" in types and ("Creature" in types or "Vehicle" in types or
             ("Spacecraft" in types and
              all(_front(card).get(k) is not None for k in ("power", "toughness"))))))


def _partner_kinds(card):
    # The umbrella keyword in Scryfall's keywords list also appears on
    # 'Partner with'. Resolve the printed ability on the front face instead.
    text = _text(card).lower()
    kinds = set()
    for line in text.splitlines():
        ability = line.split(" (")[0].strip().rstrip(".")
        if ability in {"partner", "friends forever", "choose a background", "doctor's companion"}:
            kinds.add(ability)
        elif re.match(r"partner\s*[—-]", ability):
            kinds.add(re.sub(r"\s*[—-]\s*", "—", ability))
        elif ability.startswith("partner with "):
            kinds.add(ability)
    return kinds


def _pair(a, b):
    if not all("Legendary" in _types(c) for c in (a,b)):
        return False
    for first, other in ((a,b),(b,a)):
        skills = _partner_kinds(first)
        counterpart = _partner_kinds(other)
        if any(s in {"partner", "friends forever"} or s.startswith("partner—") for s in skills & counterpart):
            return True
        name = lambda c: "partner with " + c["card_name"].split(" // ")[0].lower().replace("’", "'")
        if name(other) in skills and name(first) in counterpart:
            return True
        if "choose a background" in skills and "Background" in _types(other) and "Enchantment" in _types(other):
            return True
        if ("doctor's companion" in skills and "Creature" in _types(first) and
                "Creature" in _types(other) and _types(other).endswith("— Time Lord Doctor")):
            return True
    return False


def _limit(card):
    if re.search(r"\bBasic\b.*\bLand\b", _types(card)):
        return None
    text = _text(card)
    if re.search(r"a deck can have any number of cards named", text, re.I):
        return None
    cap = re.search(r"a deck can have up to (\w+) cards named", text, re.I)
    if cap:
        numbers = "zero one two three four five six seven eight nine ten eleven twelve".split()
        value = cap[1].lower()
        return int(value) if value.isdigit() else numbers.index(value) if value in numbers else None
    return 1


def construction(cards):
    groups = defaultdict(list)
    issues = []

    def note(title, reason, rows):
        if rows:
            issues.append(dict(title=title, note=reason, indices=rows))

    leaders = [i for i,c in enumerate(cards) if c["role"] in ("commander","partner")]
    known = [i for i,c in enumerate(cards) if c.get("oracleId") and
             c.get("layout") not in ("token", "double_faced_token", "emblem")]
    for i in known:
        c = cards[i]
        groups[c["card_name"].casefold()].append(i)
    for status, title in [("banned", "Banned in Commander"), ("not_legal", "Outside Commander")]:
        note(title, "Check these cards against the Commander card pool before playing.",
             [i for i in known if cards[i].get("legality") == status])
    repeats = []
    for indices in groups.values():
        cap = _limit(cards[indices[0]])
        if cap is not None and sum(cards[i]["quantity"] for i in indices) > cap:
            repeats.extend(indices)
    note("Copy limits", "Copies across printings exceed the limit for these names.", repeats)
    if not leaders or any(i not in known for i in leaders):
        return issues
    zone = [cards[i] for i in leaders]
    if sum(c["quantity"] for c in zone) > 2 or any(c["quantity"] != 1 for c in zone):
        note("Command zone", "Check the number of designated commanders and their quantities.", leaders)
    elif len(zone) == 2 and not _pair(*zone):
        note("Commander pairing", "Check the partner abilities on both cards. They need to form a compatible pair.", leaders)
    elif len(zone) == 1 and not _eligible(zone[0]):
        note("Commander choice", "Check the front face and whether an ability lets this card be your commander.", leaders)
    if any(_special(c) for c in zone):
        note("Special construction", "Check this commander’s deck-building ability before evaluating colors.", leaders)
        return issues
    identity = {k for c in zone for k in c["color_identity_json"]}
    outside = []
    for i in known:
        c = cards[i]
        required = set(c["color_identity_json"])
        if any(t in _types(c).split() for t in LANDS):
            required.update(set(c["produces"]) & set("WUBRG"))
        if required - identity:
            outside.append(i)
    note("Color identity", "These cards need colors outside the combined command zone identity.", outside)
    return issues


def companion_notes(candidate, leaders, cards):
    """A sideboard printing proves an ability, not a player's designation."""
    notes = []
    if candidate["oracleId"] == "158a6225-a246-4fd6-aa57-0df8067b4383":
        notes.append("Lutri is banned as a companion in Commander.")
    elif candidate["oracleId"] == "e15504a7-2b67-4185-b916-172145f10b19":
        notes.append("Yorion requires 20 extra cards, beyond the standard 100-card Commander deck.")
    elif candidate["legality"] in {"banned", "not_legal"}:
        notes.append("Outside the Commander card pool.")
    if leaders and all(c.get("oracleId") and not _special(c) for c in leaders):
        identity = {k for c in leaders for k in c["color_identity_json"]}
        if set(candidate["color_identity_json"]) - identity:
            notes.append("Outside the command zone’s color identity.")
    if any(c.get("oracleId") == candidate["oracleId"] for c in cards):
        notes.append("A copy is already in the starting deck.")
    return notes


def _special(card):
    return re.search(r"choose a color before the game|rulebreaker\s*—(?!.*no maximum deck size)", _text(card), re.I)


# Match an actual grant, not references to turns, skipped turns or extra phases.
EXTRA = re.compile(r"\btakes? (?:an?|one|two|three|four|five|x|that many) extra turns?\b", re.I)
DENIAL = re.compile(
    r"\b(?:destroy|exile|return) all (?:(?:artifacts|creatures|enchantments|and|nonbasic|other|snow),? ){0,5}"
    r"(?:lands|islands|plains|swamps|mountains|forests)\b(?! you control)|"
    r"\b(?:opponent|player) destroys (?:four|five|all) lands\b|"
    r"\beach player chooses [^.]*\blands?\b[^.]*sacrifices the rest|"
    r"\bplayers skip their untap steps|"
    r"\b(?:each|every) (?:player|opponent) sacrifices? (?:all|half|four|five) (?:of (?:their|the) )?lands|"
    r"\b(?:nonbasic )?lands (?:are|become) (?:mountains|islands|swamps|forests|plains)\b|"
    r"\b(?:players|opponents) can.t untap more than (?:one|two) (?:lands?|permanents?)\b|"
    r"\b(?:nonbasic )?lands (?:your opponents control )?(?:don.t|can.t) untap\b|"
    r"\b(?:opponent|player) taps? a land for mana, (?:that land|it) doesn.t untap\b|"
    r"\b(?:destroy|exile) all (?:other )?permanents[.,]", re.I)


def patterns(cards):
    evidence = []
    for i,c in enumerate(cards):
        if not c.get("oracleId") or c.get("layout") in ("token","double_faced_token","emblem"):
            continue
        for kind, regex in (("land", DENIAL), ("turn", EXTRA)):
            for line in c["text"].splitlines():
                rule = re.sub(r"\([^()]*\)", "", line).strip()
                if not regex.search(rule):
                    continue
                if kind == "land" and re.search(
                        r"nonland|land cards? (?:from|in)|lands? (?:from|in) (?:your|all|a|their|target) |"
                        r"all (?:other )?lands you control|in addition to|until end of turn|search .*library|"
                        r"except (?:for )?lands|chooses six lands", rule, re.I):
                    continue
                if kind == "turn" and re.search(r"\bopponent takes? |would take |opponent .*that player takes?", rule, re.I):
                    continue
                evidence.append(dict(index=i,kind=kind,rule=rule,conditional=bool(
                    re.search(r"\b(?:if|whenever|unless|for each|may|flip)\b|^[-−]\d", rule, re.I))))
                break
    return evidence
