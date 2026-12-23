"""Read the displayed report for one deck via EDHPowerLevel's public deck link."""
import datetime
import re
import unicodedata
from collections import Counter
from urllib.parse import quote_plus

from .browser import browser_session

BASE = "https://edhpowerlevel.com/?d="


class ReportError(Exception):
    pass


def deck_url(commander, cards, partner=""):
    lines = ["// Commander", "1 " + commander, *(["1 " + partner] if partner else []), "", "// Mainboard", *cards.splitlines()]
    # https://edhpowerlevel.com/button/
    return BASE + quote_plus("~".join(lines).replace("’", "'")) + "~Z~"


def key(name):
    return unicodedata.normalize("NFC", name.split(" // ")[0].strip().lower().replace("’", "'"))


def card_counts(commander, cards, partner=""):
    if not isinstance(commander, str) or not isinstance(cards, str) or len(cards) > 12500:
        raise ValueError("Invalid deck list.")
    counts = Counter()
    for line in ["1 " + commander, *(["1 " + partner] if partner else []), *cards.splitlines()]:
        match = re.fullmatch(r"([1-9]\d?) ([^~\r\n]{1,150})", line)
        if not match or not key(match[2]):
            raise ValueError("Expected a quantity and card name on each line.")
        counts[key(match[2])] += int(match[1])
    if counts.total() != 100:
        raise ValueError("Scoring starts at 100 cards including the commander.")
    return counts


def extract(text):
    # Use only the site's final Overview and its explicit bracket, never numeric thresholds.
    if not re.search(r"\b100\s+total cards imported", text, re.I):
        raise ReportError("The provider did not recognize all 100 cards.")
    overview = text.partition("Deck Overview")[2].partition("Your Bracket Details")[0]
    values = {}
    for field, label, suffix in [
        ("power", "Power Level", r"/\s*10\b"),
        ("efficiency", "Efficiency", r"/\s*10\b"),
        ("tipping", "Tipping Point", r"(?=\s|$)"),
        ("score", "Score", r"/\s*1000\b"),
        ("playable", "Average Playability", "%"),
        ("bracket", "Your Bracket:", r"(?=\s|$)"),
    ]:
        match = re.search(r"\b" + label + r"\s*(\d+(?:\.\d+)?)\s*" + suffix, overview)
        if not match:
            raise ReportError(f"EDHPowerLevel did not display {label.rstrip(':')}.")
        values[field] = float(match[1]) if "." in match[1] else int(match[1])
    if (values["bracket"] not in range(1, 6) or values["power"] > 10 or values["efficiency"] > 10
            or values["score"] > 1000 or values["playable"] > 100):
        raise ReportError("EDHPowerLevel returned an unexpected report.")
    values["checked"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    return values


def bracket_details(entries):
    """Copy the site's labeled ratings and warning lists without interpreting the rules."""
    details, reasons = {}, []
    active = False
    for tag, value in entries:
        if tag == "STRONG":
            for field, label in (("minimumBracket", "Minimum"), ("recommendedBracket", "Recommended")):
                match = re.search(rf"\b{label} Bracket:\s*([1-5])\b", value)
                if match:
                    details[field] = int(match[1])
            active = value.startswith("⚠")
            if active:
                reasons.append([value.lstrip("⚠\ufe0f ").strip()])
        elif tag == "LI" and active and value:
            reasons[-1].append(value)
    if reasons:
        details["restrictions"] = [" · ".join(group)[:600] for group in reasons[:10]]
    return details


def report_details(page):
    from playwright.sync_api import Error
    try:
        button = page.get_by_role("button", name="Your Bracket Details", exact=True)
        if button.get_attribute("aria-expanded", timeout=1500) != "true":
            button.click(timeout=2000)
        panel = button.locator("xpath=ancestor::h2/following-sibling::*[1]")
        panel.wait_for(state="visible", timeout=2000)
        entries = panel.locator("strong, li").evaluate_all(
            "els => els.map(el => [el.tagName, el.innerText.trim()])")
        return bracket_details(entries)
    except Error:
        # This panel is optional. A change to it should not invalidate a verified overview.
        return {}


def analyze(commander, cards, partner=""):
    expected = card_counts(commander, cards, partner)
    with browser_session() as browser:
        page = browser.new_page()
        page.set_default_timeout(30000)
        page.goto(deck_url(commander, cards, partner), wait_until="domcontentloaded")
        page.get_by_role("heading", name=re.compile(r"Your Bracket:\s*[1-5]")).wait_for()
        text = page.locator("body").inner_text()
        result = extract(text)
        rows = page.get_by_role("row").evaluate_all("""rows => rows.map(row =>
            Array.from(row.cells || [], cell => cell.innerText.trim()))""")
        actual = Counter()
        leaders = set()
        for row in rows:
            if len(row) < 5:
                continue
            quantity, name = row[:2]
            # A trophy replaces the quantity for a singleton Game Changer.
            if quantity == "🏆":
                quantity = "1"
            name = key(name.split("∟")[0].replace("🏆", ""))
            if "👑" in quantity:
                leaders.add(name)
                actual[name] += 1
            elif quantity.isdigit():
                actual[name] += int(quantity)
        if actual != expected or leaders != {key(n) for n in (commander, partner) if n}:
            missing = list((expected - actual).keys())[:3]
            extra = list((actual - expected).keys())[:3]
            raise ReportError(f"The returned list or commander did not match. Missing {missing!a}, extra {extra!a}.")
        result.update(report_details(page))
        return result
