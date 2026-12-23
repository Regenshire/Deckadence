"""Convert a pasted Commander deck into the common Deckadence import format."""
import re
from uuid import uuid4

from external_decks.core import ExternalDeck, ExternalDeckCard, ExternalDeckSummary


def parse(data):
    title, commander, text = (data.get(key, "") for key in ("name", "commander", "text"))
    if not all(isinstance(v, str) for v in (title, commander, text)) or not title.strip() or len(title) > 128:
        raise ValueError("Enter a deck name.")
    if not text.strip() or len(text) > 24000 or len(commander) > 150:
        raise ValueError("Provide a decklist of up to 24,000 characters.")
    board = "mainboard"
    leaders = {}
    if commander.strip():
        leaders[commander.strip().casefold()] = commander.strip()
    cards = []
    for raw in text.splitlines():
        line = raw.strip().removeprefix("//").strip().strip("[]:")
        if not line:
            continue
        heading = re.sub(r"\s*\(\d+\)$", "", line.lower())
        if heading in {"commander", "commanders", "partner", "partners"}:
            board = "commanders"
            continue
        if heading in {"sideboard", "maybeboard", "considering", "tokens", "companion"}:
            board = "sideboard" if heading in {"sideboard", "companion"} else "ignore"
            continue
        if heading in {"main", "mainboard", "deck", "creatures", "artifacts", "instants", "sorceries",
                       "lands", "planeswalkers", "enchantments", "spells"}:
            board = "mainboard"
            continue
        if board == "ignore":
            continue
        match = re.fullmatch(r"(SB:\s*)?(?:(\d{1,3})x?\s+)?(.+)", line, re.I)
        count = int(match[2] or 1)
        name = re.split(r"\s+(?:\(|\[|<|#|\*CMDR\*)", match[3], flags=re.I)[0].strip()
        if not name or count < 1 or count > 100 or len(cards) > 500:
            raise ValueError("Check the card name and quantity on each line.")
        if board == "commanders" or re.search(r"\*CMDR\*|\[commander\]", raw, re.I):
            leaders[name.casefold()] = name
            if len(leaders) >= 2:
                board = "mainboard"
        else:
            cards.append(ExternalDeckCard(name, count, "sideboard" if match[1] else board))
    if not 1 <= len(leaders) <= 2:
        raise ValueError("Enter a commander or include a Commander section with one or two names.")
    cards = [c for c in cards if c.board == "sideboard" or c.name.casefold() not in leaders]
    for i, name in enumerate(leaders.values()):
        cards.append(ExternalDeckCard(name, 1, "partners" if i else "commanders"))
    return ExternalDeck(ExternalDeckSummary("text", str(uuid4()), "", title.strip(), "Commander"), tuple(cards))
