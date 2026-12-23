"""Mana abilities that require permanents in play.

The access estimate checks for cheap material in the first ten. The
on-curve solver separately verifies prior payments for those permanents.
"""
from math import comb
import re

from .opening_mana import front_types, discard_land


AMBER = "Colored legendary creature or planeswalker"
METAL = "Two other artifacts"
CREATURES = "Mana per creature"
ENCHANTMENTS = "Mana per enchantment"
SCALING_LANDS = (CREATURES, ENCHANTMENTS)
NEED = {AMBER:1, METAL:2, CREATURES:2, ENCHANTMENTS:2}


def kind(text):
    if "{t}: add one mana of any color among legendary creatures and planeswalkers you control." in text:
        return AMBER
    if "{t}: add one mana of any color. activate only if you control three or more artifacts." in text:
        return METAL
    if text.count("{t}: add ")==1 and re.search(
            r"(?m)^\{t\}: add \{[wubrg]\} for each creature you control\.$",text):
        return CREATURES
    if text.count("{t}: add ")==1 and re.search(
            r"(?m)^\{t\}: add \{[wubrg]\} for each enchantment you control\.$",text):
        return ENCHANTMENTS
    return None


def colors(card):
    faces=card.get("faces_json") or ()
    if faces:
        face=faces[0]
        if "devoid" in (face.get("oracle_text") or "").lower():
            return ()
        if "colors" in face:
            return tuple(face.get("colors") or ())
        if " // " in card.get("type_line",""):
            return tuple(c for c in "WUBRG" if c in (face.get("mana_cost") or ""))
    if "devoid" in (card.get("text") or "").lower():
        return ()
    if card.get("colors") is None:
        return tuple(c for c in "WUBRG" if c in (card.get("mana_cost") or ""))
    return tuple(c for c in (card.get("colors") or ()) if c in "WUBRG")


def matches(card,role):
    types=front_types(card)
    if role==AMBER:
        return bool("legendary" in types and types & {"creature","planeswalker"} and colors(card))
    return {METAL:"artifact", CREATURES:"creature", ENCHANTMENTS:"enchantment"}[role] in types


def simple(card):
    """Permanents that can be cast for the printed cost and remain in play."""
    text=(card.get("text") or "").lower().split(" // ")[0]
    price=(card.get("mana_cost") or "").split(" // ")[0]
    return bool(price and "{X}" not in price and "land" not in front_types(card)
                and not ("creature" in front_types(card) and str(card.get("toughness"))=="0"
                         and "enters with" not in text)
                and not discard_land(text) and not re.search(
                    r"as an additional cost to cast|cast this spell only|unless you sacrifice|"
                    r"enters with x |at the beginning of the end step, sacrifice",text))


def cheap(card,role):
    mv=card.get("mana_value")
    if not matches(card,role):
        return False
    if "land" in front_types(card):
        return role in (METAL, CREATURES, ENCHANTMENTS)
    return mv in (0,1,2) and simple(card)


def needed(leaders,role):
    return max(0,NEED[role]-sum(cheap(c,role) for c in leaders))


def coverage(cards,source,role,size):
    leaders=[c for c in cards if c["role"] in ("commander","partner") and c is not source]
    required=needed(leaders,role)
    n=sum(c["quantity"] for c in cards if c["role"]=="main" and c is not source and cheap(c,role))
    remaining=size-int(source["role"]=="main")
    draw=min(remaining,10-int(source["role"]=="main"))
    if not required:
        return 1.
    if remaining<0 or draw<0 or required>n or required>draw:
        return 0.
    return 1-sum(comb(n,k)*comb(remaining-n,draw-k) for k in range(required))/comb(remaining,draw)
