"""Printed batches of creature tokens. No assumed combat, death or Saga rewind."""
from functools import lru_cache
import re

_ROMAN = ("I", "II", "III", "IV", "V", "VI")
_COUNTS = {"a":1, "an":1, "one":1, "two":2, "three":3, "four":4,
           "five":5, "six":6, "seven":7, "eight":8, "nine":9, "ten":10}
_START = re.compile(r"^(?:(?P<chap>[iv]+(?:, [iv]+)*) \u2014 |when [^,\n.\"]+ (?P<trigger>dies|enters), )?"
                    r"(?P<each>for each opponent, (?:you )?)?create (?P<body>[^.\"\n]+)", re.I)
_BATCH = re.compile(r"(?:^| and (?:create )?)(?P<qty>a|an|one|two|three|four|five|six|seven|eight|nine|ten) "
                    r"(?:tapped )?(?P<size>[1-9]\d*/\d+) (?:[\w'-]+ ){0,10}creature tokens?\b"
                    r"(?: with (?P<trait>deathtouch|lifelink|flying|trample|menace|haste|reach|first strike)\b)?", re.I)


@lru_cache(maxsize=4096)
def _batches(text, name):
    result = []
    for line in text.splitlines():
        step = _START.match(line)
        if not step:
            continue
        body = step["body"]
        if re.search(r"\b(?:unless|instead|if|at random|chosen|exile (?:it|them)|"
                     r"sacrifice (?:it|them)|defender|can't attack)\b",body,re.I):
            continue
        chapters = (step["chap"] or "").upper().split(", ")
        if step["chap"] and not all(ch in _ROMAN for ch in chapters):
            continue
        lore = re.search(r" for each lore counter on (.+)$",body,re.I)
        if lore:
            if not step["chap"] or lore[1].casefold() not in (name.casefold(), "this saga"):
                continue
        elif re.search(r"\b(?:for each|equal to|that many)\b",body,re.I):
            continue
        # Quoted abilities on a newly made token aren't a second batch.
        parts = [(_COUNTS[m["qty"].lower()],m["size"],(m["trait"] or "").lower()) for m in _BATCH.finditer(body)]
        if not parts:
            continue
        if step["chap"]:
            event = "Chapter " if len(chapters)==1 else "Chapters "
            event += ", ".join(chapters)
        else:
            event = {"dies":"On death","enters":"On entry"}.get((step["trigger"] or "").lower(),"On resolution")
        pieces = []
        total = 0
        for qty,stats,trait in parts:
            if lore:
                nums = [qty*(_ROMAN.index(ch)+1) for ch in chapters]
                pieces.append(stats+" tokens at normal lore counts ("+", then ".join(map(str,nums))+")")
                total += sum(nums)
            else:
                pieces.append(str(qty)+" \u00d7 "+stats+(" with "+trait if trait else ""))
                total += qty*len(chapters)
        desc = event + " \u00b7 " + " and ".join(pieces)
        if not lore and len(chapters)>1:
            desc += " per chapter"
        if step["each"]:
            desc += " per opponent"
        result.append((desc,total,bool(step["each"])))
    return tuple(result)


def batches(card):
    face = (card.get("faces_json") or [card])[0]
    text = (face.get("oracle_text") or face.get("text") or "").split(" // ")[0]
    if "creature token" not in text.lower():
        return ()
    name = face.get("face_name") or card.get("card_name") or ""
    rows = _batches(text,name)
    if sum(r[1] for r in rows) < 2 and not any(r[2] for r in rows):
        return ()
    return tuple(r[0] for r in rows)
