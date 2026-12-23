"""Count commander defense only on turns that can support its actual route."""
from functools import lru_cache
from math import ceil,comb
import re

from .graveyard_routes import castable_faces

_SAVE = re.compile(r"\b(?:indestructible|hexproof|shroud|protection from|phases? out|ward \{|gains? persist\b|when this creature dies, return it to the battlefield)")
_FLASH = re.compile(r"(?:^|\n|, )flash(?:$|\n|,| \()")
_ACTIVATE = re.compile(r"^(?P<pay>[^:\n]+): (?P<effect>.+)$")
_ARMY = re.compile(r"(?<!commander )\b(?:creatures|permanents|artifacts) you control\b[^\n.]*"
                   r"\b(?:indestructible|phase out|persist)\b")


def protects_team(text):
    """Targeting protection alone will not answer a mass destruction spell."""
    return bool(_ARMY.search(text) or re.search(
        r"\ball creatures gain [^.\n]*indestructible|any number of (?:other )?target (?:nonland )?"
        r"(?:permanents|creatures) you control phase out|any number of target creatures\."
        r" each of those creatures gains persist|creature you control[^.\n]*\. those creatures gain [^.\n]*indestructible",text))


def harmful(text):
    return ("choose target opponent" in text and "they gain protection" in text
            or "enchanted creature" in text and ("loses all other abilities" in text
            or "is goaded" in text and "exile enchanted creature" in text))


def _recipient(effect,leader):
    types = (leader.get("type_line") or "").lower().split(" // ")[0].split()
    if ("you don't control" in effect or "an opponent controls" in effect
            or re.search(r"modified creatures|creatures? (?:you control )?with (?:a |an )?[^.\n]*counter on (?:them|it)|"
                         r"if the gift was promised, all permanents you control phase out|"
                         r"that had a counter|you control with (?:flying|power|toughness)",effect)):
        return False
    for color,symbol in (("white","W"),("blue","U"),("black","B"),("red","R"),("green","G")):
        if color+" creatures you control" in effect and symbol not in (leader.get("colors") or ()):
            return False
    if "non-angel" in effect and "angel" in types:
        return False
    if "legendary" in effect and "legendary" not in types:
        return False
    if re.search(r"\b(?:token|attacking|blocking|tapped|untapped|enchanted|equipped|other attacking|other blocking) creatures you control\b",effect):
        return False
    if "artifact creatures you control" in effect:
        return "artifact" in types and "creature" in types
    if re.search(r"\b(?:permanents you control|target (?:legendary |nonland )?permanents?|commanders you control)\b",effect):
        return True
    if ("artifact or creature" in effect or "creature or artifact" in effect):
        return "artifact" in types or "creature" in types
    if "artifacts you control" in effect or "target artifact" in effect:
        return "artifact" in types
    if "creature" not in types:
        return False
    return bool(re.search(
        r"\b(?:target (?:legendary |other |non-angel )?creatures?|(?:enchant|equipped|enchanted) creature|"
        r"(?:all|other) creatures|creatures you control|commander creatures)\b",effect))


def _benefit(text):
    if "when this creature dies, return it to the battlefield" in text or "gains persist" in text:
        return "Leave the commander in the graveyard to return it after destruction. Exile still works."
    if "phase out" in text or "phases out" in text:
        return "Phases out"
    if "protection from" in text:
        if "each color" in text:
            return "Protection from each color"
        if "of your choice" in text or "chosen color" in text:
            return "Protection from the chosen color"
        match = re.search(r"protection from ((?:white|blue|black|red|green)(?: and from (?:white|blue|black|red|green))?)",text)
        return "Protection from " + match[1] if match else "Protection against specific sources"
    if "hexproof from" in text:
        match = re.search(r"hexproof from ((?:white|blue|black|red|green)(?: and from (?:white|blue|black|red|green))?)",text)
        return "Hexproof from " + match[1] if match else "Hexproof from the chosen color"
    if "if the gift was promised" in text and "hexproof" in text and "indestructible" in text:
        return "Hexproof. Indestructible requires a gift."
    effects = [k for k in ("hexproof","shroud","indestructible","ward") if k in text]
    return " and ".join(effects).capitalize()


def _payment(pay,name):
    # Never assume an expendable land, a second creature or counters.
    parts = pay.split(", ")
    if any(part not in ("{t}","sacrifice this creature","sacrifice this artifact","sacrifice "+name)
           and not re.fullmatch(r"(?:\{(?:[0-9]+|[wubrgc](?:/[pwubrg])?)\})+",part)
           for part in parts):
        return None
    return sum(int(symbol) if symbol.isdecimal() else 1 for symbol in re.findall(r"\{([^}]+)\}",pay) if symbol!="t")


def route(card,leader,*,include_effect=False):
    """Return only confirmed modes. Unresolved conditions keep their ordinary role."""
    for j,face in enumerate(castable_faces(card)):
        line = (face.get("type_line") or "").lower()
        code = face.get("mana_cost") or ""
        mv = face.get("mana_value")
        if not code or mv is None or mv<0:
            continue
        price = ceil(mv)
        name = face.get("face_name") or card.get("card_name") or ""
        text = (face.get("oracle_text") or face.get("text") or "").lower()
        text = re.sub(r"\([^()]*\)","",text)
        if not _SAVE.search(text) or harmful(text):
            continue
        def result(mode,fee,effect,note=""):
            data = dict(mode=mode,face=j,setup=price,fee=fee,benefit=_benefit(effect),note=note)
            if include_effect:
                data["effect"] = effect
            return data
        if "equipment" in line and "equipped creature" in text and _recipient(text,leader):
            fees = [(_payment(m[1],name.lower()),m[1]) for m in re.finditer(r"(?m)^equip (?:commander )?(\{[^\n ]+)",text)]
            available = [(v,code) for v,code in fees if v is not None]
            equip_effect = next((part for part in text.splitlines() if re.search(r"equipped creature[^\n]*"+_SAVE.pattern,part)),None)
            if available and equip_effect:
                fee,symbols = min(available)
                note = "Equip after resolution. Opponents can respond."
                if ": " in equip_effect:
                    activation,equip_effect = equip_effect.split(": ",1)
                    pay = activation.split(" — ")[-1]
                    extra = _payment(pay,name.lower())
                    if extra is None or "activate only" in equip_effect:
                        continue
                    fee += extra
                    symbols += pay
                    note = "Pay for equip and the activation. Opponents can respond."
                data = result("equip",fee,equip_effect,note)
                if include_effect:
                    data["symbols"] = symbols
                return data
        if "instant" in line or _FLASH.search(text) or "as though it had flash if it targets a commander" in text:
            # Ignore a later attach trigger or attack trigger when evaluating
            # the protection immediately available on the spell or its entry.
            direct = "\n".join(s for s in text.splitlines() if not s.startswith(("whenever ","at the beginning")) and ": " not in s)
            if "•" in direct:
                direct = "\n".join(s for s in direct.splitlines() if not s.startswith("•") or _SAVE.search(s))
            if (not _SAVE.search(direct) or not _recipient(direct,leader)
                    or "as an additional cost to cast" in direct):
                continue
            note = ""
            if "{X}" in code:
                if not re.search(r"creatures you control gain indestructible|target creature you control gets \+x/\+x and gains hexproof",direct):
                    continue
                note = "X = 0 still grants protection."
            if "if you control a commander, you may cast this spell without paying its mana cost" in direct:
                return result("hand",0,direct,"Free once your commander resolves.")
            if "aura" in line:
                note = "Flash when targeting a commander." if "as though it had flash" in direct else "Flash Aura. Cast directly on your commander."
            return result("hand",price,direct,note)
        if "{X}" in code:
            continue
        for ability in text.splitlines():
            match = _ACTIVATE.match(ability)
            if not match or "activate only" in ability or not _SAVE.search(match["effect"]):
                continue
            fee = _payment(match["pay"],name.lower())
            if fee is not None and _recipient(match["effect"],leader):
                note = match["pay"].replace(name.lower(),name).replace("sacrifice","Sacrifice")
                note = re.sub(r"\{[^}]+\}",lambda m:m[0].upper(),note)
                if "phases out until" in match["effect"]:
                    note += ". Stays phased out until the source leaves."
                return result("activate",fee,match["effect"],note)
    return None


@lru_cache(maxsize=2048)
def deployed(size,lands,turn,leader,methods,opening=7):
    """A defense drawn and cast earlier, with enough mana left on this turn.

    Group the first draws by land count. For each possible last draw, count
    hands containing any eligible activation, including repeated copies.
    """
    draws = opening + turn - 1
    if draws>=size or turn<leader or turn<2:
        return 0.
    spells = size-lands
    hits = 0
    for n in range(max(0,draws-spells),min(lands,draws)+1):
        for last,ways in ((1,lands-n),(0,spells-(draws-n))):
            if not ways:
                continue
            prior = min(n,turn-1)
            budget = min(n+last,turn)-leader
            available = sum(q for setup,fee,q in methods if setup<=prior and fee<=budget)
            if available:
                hits += comb(lands,n)*ways*(comb(spells,draws-n)-comb(spells-available,draws-n))
    return hits/(comb(size,draws)*(size-draws))
