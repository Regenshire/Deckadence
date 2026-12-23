"""Confirm a setup from the two actual card faces, without guessing other resources."""
from collections import defaultdict
from functools import lru_cache
import re


def normalize(text):
    return " ".join(text.lower().replace("’", "'").split()).strip(" .")


@lru_cache(maxsize=4096)
def _name_pattern(name):
    return re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")


def _faces(pieces, cards):
    """Only a unique printed name can identify a piece or its abbreviated alias."""
    names = defaultdict(set)
    facts = []
    for i, piece in enumerate(pieces):
        card = cards.get(piece.get("oracleId")) or {}
        names[normalize(piece.get("name",""))].add(i)
        for face_name in piece.get("name","").split(" // "):
            names[normalize(face_name)].add(i)
        front = (card.get("faces_json") or [card])[0]
        line = (front.get("type_line") or "").lower().split(" // ")[0]
        text = (front.get("oracle_text") or front.get("text") or "").lower()
        # Spellbook regularly uses the part before a legendary title.
        # Never shorten an arbitrary word or match an ambiguous alias.
        first = normalize(piece.get("name","").split(" // ")[0])
        if "," in first and "legendary" in line.split():
            names[first.split(",", 1)[0]].add(i)
        facts.append((line, text, str(front.get("power", ""))))
    names = {name:next(iter(ids)) for name,ids in names.items() if name and len(ids)==1}
    return sorted(names.items(),key=lambda kv:-len(kv[0])), facts


def clauses(pieces, prerequisites, cards):
    names, facts = _faces(pieces, cards)
    fields = [(s, None) for s in prerequisites]
    fields.extend((s, i) for i, p in enumerate(pieces) for s in p.get("states", ()))
    for line, owner in fields:
        # Substitute before splitting sentences. A printed name can itself
        # contain periods, whitespace or two faces.
        line = line.lower().replace("’", "'")
        for name, i in names:
            line = _name_pattern(name).sub("#"+str(i), line)
        for s in re.split(r"\n|(?<=\.)\s+",line):
            part = normalize(s)
            if part and not _confirmed(part, owner, facts, pieces):
                yield re.sub(r"#[01]", "#", part)


def _confirmed(part, owner, facts, pieces):
    # The subject of a battlefield state is its own ingredient. A general
    # prerequisite must identify the subject explicitly.
    subject = re.fullmatch(r"#([01]) (.+)",part)
    if subject:
        owner, part = int(subject[1]), subject[2]
    chosen = re.fullmatch(r'(.+) chosen with #([01])',part)
    if chosen:
        owner, part = int(chosen[2]), "with "+chosen[1]+" chosen"
    if owner is None:
        return False
    line, text, power = facts[owner]
    other = 1-owner
    target = facts[other][0].split()
    if part in ("attached to #"+str(other), "is attached to #"+str(other), "exiled by #"+str(other)):
        return True
    if part == "on top of #"+str(other):
        return bool(re.search(r"(?m)^mutate \{",text) and "creature" in target
                    and "human" not in target and "changeling" not in facts[other][1])
    if part in ("as a copy of #"+str(other), "is a copy of #"+str(other)):
        if "B" not in pieces[other].get("zones", ()) or "legendary" in target:
            return False
        # Only unconditional copy choices on entry. Exclude opponent-only
        # targets, a triggered token copy, extra sacrifices and similar costs.
        if "as an additional cost" in text:
            return False
        rule = re.search(
            r"(?m)^you may have this (?:artifact|creature|permanent) enter as a copy of "
            r"(?:any |a |an )?(creature|artifact or creature|creature or artifact|nonland permanent|permanent)"
            r"(?: on the battlefield| you control)(?=\.|, except)",text)
        if not rule:
            return False
        if "permanent" in rule[1]:
            return "land" not in target and bool({"creature","artifact","enchantment","planeswalker","battle"} & set(target))
        return any(kind in target for kind in rule[1].split(" or "))
    if re.fullmatch(r"with #"+str(owner)+r" unlocked",part):
        return "room" in line.split()
    if re.fullmatch(r"is level (?:two|three|[23])(?: or higher)?",part):
        return "class" in line.split()
    if re.fullmatch(r"does(?: not|n't) have a [+-]1/[+-]1 counter on it",part):
        # Never assume the absence of a counter that arrives on entry.
        return "creature" in line and not re.search(r"enters? with|modular|graft|undying counter",text)
    threshold = re.fullmatch(r"(?:without summoning sickness and |does not have summoning sickness,? and )?"
                             r"(?:with|has) power (\d{1,3}) or greater(?: and without summoning sickness)?",part)
    if threshold:
        return power.isdecimal() and int(power)>=int(threshold[1])
    chosen = re.fullmatch(r'with (.+) chosen',part)
    if chosen:
        choice = chosen[1].replace('"',"")
        if re.search(r"(?m)^as (?:this [a-z]+|[^\n,]+) enters, choose a creature type\.",text):
            return bool(re.fullmatch(r"[a-z-]+(?: or [a-z-]+)*",choice))
        if choice == "#"+str(other) and "choose a card name" in text:
            return True
        return bool(re.fullmatch("[a-z]+",choice) and re.search(
            r"(?m)^as this [a-z]+ enters, choose (?:[a-z]+ or )?"+choice+r"(?: or [a-z]+)?\.",text))
    return False
