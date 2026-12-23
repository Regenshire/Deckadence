"""Rule-based engine progress with a second, distinct setup requirement.

The commander is available from its zone. Match the rest against real library
slots. These signals describe possible progress, never additional combo pairs.
"""
import re

from . import win_outlets

DAMAGE = "Cast spells to deal damage and draw"


def text(c):
    return (c.get("text") or "").lower()


def types(c):
    return set(c["type_line"].lower().split(" // ")[0].split())


def colored_trigger(t):
    return ("deals x damage to each opponent" in t and
            "number of colors that spell is" in t)


def draws_on_damage(t):
    # Damage to an opponent is broader than combat damage. The attached or
    # paired creature must be the source, and the trigger must draw cards.
    return bool(re.search(
        r"whenever (?:enchanted creature|this creature) deals damage to an opponent, (?:you may )?draw a card\.", t)
        and ("enchant creature\n" in t or "each of those creatures has" in t and "paired with" in t)
        and "only once" not in t)


def cast_damage(t):
    return bool(re.search(r"whenever you cast a noncreature spell, [^.\n]*deals (?:1|x) damage to each opponent",t)
                and ("deals 1 damage" in t or colored_trigger(t)))


def _starter(c, colored):
    # Ordinary proactive follow-up. Exclude reactive targets, extra payments,
    # unsupported faces, conditional free casts and the initial attachment.
    rule=text(c)
    return (not (types(c) & {"creature","land","aura"}) and
            (not colored or c.get("colors")) and
            c.get("mana_value") in (0,1) and c.get("mana_cost") and
            "{X}" not in c["mana_cost"] and " // " not in c["type_line"] and
            not re.search(r"\btarget\b|as an additional cost|cast (?:it|this spell) only|unless you discard",rule))


def _land_finish(library, parts):
    # Returning lands are tapped. Sacrificing a land does not require tapping.
    # The copy and sacrifice together cost eight, including three green.
    copy={k for k in parts if "{2}{g}{g}: this land becomes a copy of target permanent card in your graveyard" in text(library[k])}
    analyst={k for k in parts if "{3}{g}, sacrifice this creature: return all land cards from your graveyard to the battlefield tapped" in text(library[k])}
    sac={k for k in parts if "sacrifice a land: add one mana of any type the sacrificed land could produce" in text(library[k])}
    if not (copy and analyst and sac) or len(copy|analyst|sac)!=3:
        return
    producers=[set(c.get("produces") or ()) for k,c in library.items()
               if k not in parts and "land" in types(c) and c.get("produces")
               for _ in range(c["quantity"])]
    if len(producers)<9 or not any("B" in p and sum("G" in q for j,q in enumerate(producers) if j!=i)>=3
                                   for i,p in enumerate(producers)):
        return
    # A surveil land can load the yard once the loop operates. A tap-only
    # damage land is not an outlet for repeated tapped entries.
    if not any("land" in types(c) and c.get("produces") and "when this land enters, surveil" in text(c) for c in library.values()):
        return
    if not any("each nonland card in your graveyard has escape" in text(c) for c in library.values()):
        return
    if not any("target player draws cards equal to half the number of cards in their library and loses half their life. round up" in text(c)
               for c in library.values()):
        return
    return ("Land recursion into repeated life loss",copy,analyst|sac,("Copy land or tutor","Land recovery, sacrifice or tutor"),
            "Needs delirium, a creature in the graveyard and eight mana per cycle, including three green. "
            "Returned lands are tapped. Nine other mana lands can produce a surplus. "
            "Repeated escape needs black mana and three more graveyard cards per cast.")


def _blink_finish(library, parts):
    blink={k for k in parts if "{3}: exile another target creature you control, then return it to the battlefield" in text(library[k])}
    untap={k for k in parts if re.search(r"when [^.\n]+ enters and whenever [^.\n]*, you may tap or untap target permanent\.",text(library[k]))}
    mana={k for k in parts if "{t}: for each color among permanents you control, add one mana of that color" in text(library[k])}
    if not (blink and untap and mana) or len(blink|untap|mana)!=3:
        return
    # Use permanent colors. A land's identity is not a colored permanent.
    colors={color for c in library.values() if types(c)&{"creature","artifact","enchantment","planeswalker","battle"}
            for color in (c.get("colors") or ())}
    if not set("WUBRG")<=colors:
        return
    if not any("land" in types(c) and re.search(r"\{1\}\{b\}\{r\}, \{t\}: [^.\n]*deals 1 damage to each opponent\.",text(c))
               for c in library.values()):
        return
    return ("Blink and untap into damage to each opponent",mana,blink|untap,("Mana creature or tutor","Blink, untap or tutor"),
            "The mana creature must be able to tap. Three colors break even on a three-mana blink. "
            "Five colors allow banking red and black, then untapping the damage land repeatedly.")


def cast_package(leader,library):
    rule=text(leader)
    if not cast_damage(rule) or "creature" not in types(leader):
        return
    draws={k for k,c in library.items() if draws_on_damage(text(c)) and c.get("mana_value") in (1,2,3)}
    if draws:
        colored=colored_trigger(rule)
        spells={k for k,c in library.items() if _starter(c,colored)}
        if spells:
            return (DAMAGE,draws,spells,("Damage draw effect or tutor","Follow-up spell"),
                   "Attach or pair the draw effect first. A later " + ("colored " if colored else "") +
                   "noncreature spell can draw a card per opponent damaged. The chain can run out of spells or mana.")


def permanent_loop(line,library):
    pieces=line.get("pieces") or ()
    if (len(pieces)!=3 or line.get("setupRequirement") or line.get("wrongZone") or line.get("requires") or line.get("missing")
            or line.get("pairType")=="opponent" or any(p.get("quantity",1)!=1 for p in pieces)):
        return
    parts={p["oracleId"] for p in pieces}
    if len(parts)!=3 or not parts<=library.keys():
        return
    results={r.lower() for r in line.get("results",())}
    if "infinite landfall triggers" in results and "infinite mana lands you control can produce" in results:
        return _land_finish(library,parts)
    elif {"infinite blinking","infinite untap of permanents you control"}<=results:
        return _blink_finish(library,parts)


def packages(s, leaders, library):
    """Yield title, two distinct progress roles, labels and remaining conditions."""
    for leader in leaders:
        if route:=cast_package(leader,library):
            yield route
    for line in s.get("combos",{}).get("included",()):
        if route:=permanent_loop(line,library):
            yield route
    yield from win_outlets.packages(s, leaders, library)
