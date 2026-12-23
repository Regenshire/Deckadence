"""Printed pregame and additional payment conditions on mana sources."""


def pregame_land(text):
    return ("in your opening hand" in text and "not the starting player" in text
            and "exile a card from your hand" in text and "luck counter" in text
            and "{t}: add {c}." in text and "instead add one mana of any color" in text)


def discard_land(text):
    return ("you may discard a land card instead" in text and
            "put it into its owner's graveyard" in text and
            "{t}: add one mana of any color." in text)


def imprint(text):
    return ("exile a nonartifact, nonland card from your hand" in text and
            "add one mana of any of the exiled card's colors" in text)


def front_types(card):
    return set((card.get("type_line") or "").lower().split(" // ")[0].split())


def imprint_colors(card):
    if front_types(card) & {"land","artifact"}:
        return ()
    # MDFCs and Adventures have only their front characteristics in hand.
    face=(card.get("faces_json") or [card])[0] if card.get("layout")!="split" else card
    colors=face.get("colors")
    if colors is None and face is not card:
        # Face payloads may omit colors. Never use identity from the back.
        if "devoid" in (face.get("oracle_text") or "").lower():
            return ()
        colors=[c for c in "WUBRG" if c in (face.get("mana_cost") or "")]
    return tuple(c for c in (colors or ()) if c in "WUBRG")
