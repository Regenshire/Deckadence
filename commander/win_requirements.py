"""Evidence for conditional win clauses, independent of card names."""
from collections import Counter
from math import comb

from . import artifact_finish, counter_finish, turn_finish
import re

from .resource_roles import rules


_EMPTY = re.compile(r"your library has no cards in it|(?:you have|there are) no cards in your library|"
                    r"x is greater than or equal to the number of cards in your library")
_GATE = re.compile(r"control (ten|\d+) or more gates with different names")
_LARGE = re.compile(r"have (\d+) or more cards in your library")
_CONSULT = re.compile(r"choose a card name\. exile the top six cards of your library, then reveal cards "
                      r"from the top of your library until you reveal a card with the chosen name\. "
                      r"put that card into your hand and exile all other cards revealed this way")
_EXILE = re.compile(r"(?:^|, |: )exile (?:all (?:the )?cards from )?your library\.$",re.M)


_ROLL = re.compile(r"\broll x six-sided dice, where x is the number of ([a-z]+)s you control\."
                   r"[^:\n]*if you rolled ([1-6]) exactly (\w+) times, you win the game\.")


def _dice(match, eligible, faces):
    """Show the odds for unmodified dice in a single activation, never
    a deck win rate. Copies, rerolls or extra dice require separate setup.
    """
    n=counter_finish.number(match[3])
    if not n:
        return None
    subtype=match[1]
    cards=[c for c in eligible if subtype in faces[c["oracleId"]][1]]
    dice=sum(c["quantity"] for c in cards)
    if not 0<=dice<=100:
        return None
    chance=comb(dice,n)*5**(dice-n)/6**dice if dice>=n else 0.
    return dict(kind="dice",needed=n,face=int(match[2]),subtype=subtype.title(),
                printed=dice,probability=chance,supported=False,sources=[])


def _front(card):
    face = (card.get("faces_json") or [card])[0]
    return rules(face.get("oracle_text") or face.get("text") or ""), (
        face.get("type_line") or card.get("type_line") or "").lower().split(" // ")[0].split()


def _empty_source(t, singleton, basics):
    # An ordinary looter, finite self-mill or a search that repopulates the
    # library is not a deliberate way to empty it. Respect deck constraints.
    return bool(_CONSULT.search(t) or _EXILE.search(t)
                or (singleton and "exile the top card of your library" in t
                    and "repeat this process until you put a card into your hand or you exile two cards with the same name" in t)
                or (not basics and "reveal cards from the top of your library until you reveal a basic land card" in t
                    and "all other cards revealed this way into your graveyard" in t)
                or "exile the top card of your library: prevent the next 1 damage" in t)


def _lines(catalog, key, present):
    found=set()
    pending=[]
    for row in (catalog or {}).get("included", ()) or ():
        if (any(row.get(k) for k in ("missing","wrongZone","requires","setupRequirement"))
                or row.get("pairType")=="opponent"):
            continue
        pieces=row.get("pieces") or ()
        ids={p.get("oracleId") for p in pieces}
        if len(ids)<2 or not ids<=present or any(p.get("quantity",1)!=1 for p in pieces):
            continue
        results=set(row.get("results") or ())
        pre=row.get("prerequisites") or ()
        if pre:
            # A graveyard loop with a real fuel cost remains an option.
            # Preserve the whole route and its prerequisites in the UI.
            if ("Infinite self-mill" in results and key not in ids and
                    all(re.fullmatch(r"you have at least \w+ other cards in (?:hand and/or |your )?graveyard[^.]*\.",p,re.I)
                        for p in pre)):
                pending.append(dict(sources=sorted(ids),setup=" ".join(pre)))
            continue
        if key in ids and "Win the game" in results:
            found.update(ids-{key})
        elif key not in ids and results.intersection({"Exile your library","Infinite self-mill"}):
            found.update(ids)
    return found, pending


def assess(cards, catalog):
    """Only apply a gate when a concrete requirement is understood.

    Independent uses of the card (draw, combat, etc.) remain intact. Always
    recompute from this deck, even for Builder previews and hypothetical swaps.
    """
    if not any("you win the game" in (c.get("text") or "").lower() for c in cards):
        return {}
    eligible=[c for c in cards if c.get("oracleId") and not c.get("unknown")
              and c.get("role") in ("main","commander","partner") and c.get("quantity",0)>0]
    faces={c["oracleId"]:_front(c) for c in eligible}
    copies=Counter()
    for c in eligible:
        if c["role"]=="main":
            copies[c["oracleId"]]+=c["quantity"]
    singleton=bool(copies) and max(copies.values())==1
    basics=any("basic" in faces[k][1] and "land" in faces[k][1] for k in copies)
    result={}
    for oid,(text,_) in faces.items():
        wins=[line for line in text.splitlines() if "you win the game" in line]
        if not wins:
            continue
        if len(wins)==1 and (match:=_ROLL.search(wins[0])):
            if check:=_dice(match,eligible,faces):
                result[oid]=check
        elif len(wins)==1 and (needed:=counter_finish.threshold(text,wins[0])):
            result[oid]=counter_finish.measure(eligible,oid,needed)
        elif len(wins)==1 and (target:=turn_finish.requirement(text,wins[0])):
            result[oid]=turn_finish.measure(eligible,oid,target)
        elif len(wins)==1 and (target:=artifact_finish.requirement(text,wins[0])):
            result[oid]=artifact_finish.measure(eligible,catalog,oid,target)
        elif all(_EMPTY.search(line) for line in wins):
            sources, pending=_lines(catalog,oid,set(faces))
            sources.update(k for k,(t,_) in faces.items() if k!=oid and _empty_source(t,singleton,basics))
            result[oid]=dict(kind="empty",supported=bool(sources),sources=sorted(sources))
            if pending and not sources:
                result[oid]["conditional"]=pending
        elif len(wins)==1 and (m:=_GATE.search(wins[0])):
            needed=10 if m[1]=="ten" else int(m[1])
            # A land with all nonbasic land types already counts, even
            # in the library. Counters grant types only on the battlefield.
            lands={k for k,(_,types) in faces.items() if k!=oid and "land" in types and k in copies}
            sources=sorted(k for k in lands if "gate" in faces[k][1] or
                           "this land is every nonbasic land type." in faces[k][0])
            result[oid]=dict(kind="gates",supported=len(sources)>=needed,sources=sources,needed=needed)
            grants=sorted(k for k,(t,_) in faces.items() if k!=oid and
                          "put an everything counter" in t and
                          "each land with an everything counter on it is every land type" in t)
            if len(sources)<needed<=len(lands) and grants:
                result[oid].update(typeSources=grants,conditionalTypes=True)
        elif len(wins)==1 and (m:=_LARGE.search(wins[0])):
            needed=int(m[1])
            result[oid]=dict(kind="librarySize",supported=sum(copies.values())>=needed,sources=[],needed=needed)
    return result
