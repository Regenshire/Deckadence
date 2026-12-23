"""Read public profile pages and decklists using Deckadence's Moxfield client."""
import re
from urllib.parse import urlsplit, unquote

from external_decks.core import ExternalDeckSearchFilters
from external_decks.moxfield import MoxfieldDeckProvider

PUBLIC_ID = re.compile(r"[\w-]{8,90}", re.ASCII)


def deck_url(public_id):
    if not isinstance(public_id, str) or not PUBLIC_ID.fullmatch(public_id):
        return ""
    return f"https://moxfield.com/decks/{public_id}"


def username(url):
    if not isinstance(url, str) or len(url) > 512:
        raise ValueError("Paste a Moxfield profile URL.")
    url = url.strip()
    parsed = urlsplit(url if "://" in url else "https://" + url)
    match = re.fullmatch(r"/users/([a-zA-Z0-9_.-]{1,80})/?", unquote(parsed.path), re.I)
    if (parsed.scheme not in {"https", "http"} or parsed.netloc.lower() not in {"www.moxfield.com", "moxfield.com"}
            or not match or match[1] in {".", ".."}):
        raise ValueError("Enter a profile URL like https://moxfield.com/users/ExamplePlayer.")
    return match[1]


class ProfileProvider(MoxfieldDeckProvider):
    def __init__(self):
        super().__init__(timeout=(6, 18), max_retries=2)
        self.dates = {}
        self.hubs = []

    def _normalize_search_item(self, item):
        summary = super()._normalize_search_item(item)
        self.dates[summary.external_id] = item.get("lastUpdatedAtUtc")
        return summary

    def _normalize_deck(self, payload):
        deck = super()._normalize_deck(payload)
        if (payload.get("visibility") or "").lower() != "public":
            raise ValueError("The deck is no longer public.")
        self.dates[deck.summary.external_id] = payload.get("lastUpdatedAtUtc") or payload.get("createdAtUtc")
        self.hubs = [h["name"] for h in payload.get("hubs") or [] if isinstance(h, dict) and h.get("name")]
        return deck


def discover(provider, owner):
    filters = ExternalDeckSearchFilters(format="", author_usernames=(owner,), sfw=False)
    items = {}
    number = 1
    while True:
        page = provider.search_decks(filters, page_number=number, page_size=100)
        if page.page_number != number:
            raise ValueError("Moxfield returned an unexpected page. Try again.")
        before = len(items)
        for row in page.decks:
            if row.author.casefold() != owner.casefold():
                raise ValueError("Moxfield returned a deck by a different author. Check the profile link.")
            if not PUBLIC_ID.fullmatch(row.external_id):
                raise ValueError("Moxfield returned an invalid public deck ID.")
            items[row.external_id] = dict(publicId=row.external_id, name=row.name, format=row.format,
                                          modified=provider.dates.get(row.external_id))
        if number >= page.total_pages:
            if len(items) < page.total_results:
                raise ValueError("The profile changed during import. Try the link again.")
            return list(items.values())
        if len(items) == before:
            raise ValueError("Moxfield stopped returning new decks. Please retry.")
        number += 1


def fetch_deck(provider, owner, public_id):
    if not isinstance(public_id, str) or not PUBLIC_ID.fullmatch(public_id):
        raise ValueError("Invalid public deck ID.")
    deck = provider.get_deck(public_id)
    s = deck.summary
    if s.external_id != public_id or (owner and s.author.casefold() != owner.casefold()):
        raise ValueError("Moxfield returned a different deck or owner.")
    return deck
