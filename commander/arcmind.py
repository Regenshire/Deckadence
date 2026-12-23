"""Read ArcMind's public bracket calculator, including its explicit final bracket."""
from datetime import datetime, timezone
import re

from .browser import browser_session
from .edh import card_counts, key, ReportError

CALCULATOR = "https://arcmind.cards/mtg-bracket-calculator"
ANALYSIS = re.compile(r"^https://arcmind\.cards/analysis\?d=[a-zA-Z0-9_-]{1,128}$")
AXES = {"speed": "Speed", "consistency": "Consistency", "interaction": "Interaction",
        "resilience": "Resilience", "winCondition": "Win Condition"}


def deck_text(commander, cards, partner=""):
    leaders = ["1 " + commander] + (["1 " + partner] if partner else [])
    return "\n".join(["Commander", *leaders, "", "Deck", cards]).replace("’", "'")


def extract(labels, details):
    """Match only the final power/bracket labels. Other brackets can appear nearby."""
    def one(pattern, field):
        matches = [m for label in labels if (m := re.fullmatch(pattern, label))]
        if len(matches) != 1:
            raise ReportError(f"ArcMind did not show a unique {field}.")
        return matches[0][1]

    number = r"(\d+(?:\.\d+)?)"
    power = float(one(r"Power Level " + number + r"\s*/\s*10", "power level"))
    bracket = int(one(r"Bracket ([1-5]) of 5", "final bracket"))
    profile = one(r"(Overall power level: .+;.+)", "axis profile")
    overall = re.match(r"Overall power level: " + number + r"\.\s", profile)
    if not overall or float(overall[1]) != power or power > 10:
        raise ReportError("ArcMind displayed inconsistent power scores.")
    result = dict(power=power, bracket=bracket)
    for field, label in AXES.items():
        values = re.findall(r"\b" + label + r":\s*" + number + r"\s*/\s*10\b", profile)
        if len(values) != 1 or float(values[0]) > 10:
            raise ReportError(f"ArcMind did not display a valid {label} rating.")
        result[field] = float(values[0])
    # Subscores are explanatory only. Never calculate or override the final bracket.
    for field, label in (("scoreBracket", "Score"), ("restrictionBracket", "Restrictions")):
        match = re.search(r"\b" + label + r"\s+B([1-5])\b", details, re.I)
        if match:
            result[field] = int(match[1])
    result["checked"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return result


def verify(commander, partner, expected, heading, names, returned):
    leaders = [key(n) for n in (commander, partner) if n]
    title = heading.removeprefix("Commander: ")
    actual = [key(n) for n in title.split(" & ")] if partner else [key(title)]
    if not heading.startswith("Commander: ") or sorted(actual) != sorted(leaders):
        raise ReportError("ArcMind identified different commanders.")
    matched = {key(n) for n in names}
    if len(names) != len(expected) or matched != set(expected):
        missing = sorted(set(expected) - matched)[:3]
        extra = sorted(matched - set(expected))[:3]
        raise ReportError(f"ArcMind did not match the list. Missing {missing!a}, extra {extra!a}.")
    # The table has one row per distinct card. The Edit List view retains quantities.
    lines = [s.strip() for s in returned.splitlines() if s.strip() and s.strip() not in {"Deck", "Commander"}]
    try:
        counts = card_counts(commander, "\n".join(lines[len(leaders):]), partner)
    except ValueError:
        counts = None
    if counts != expected or [key(s) for s in lines[:len(leaders)]] != ["1 " + n for n in leaders]:
        raise ReportError("ArcMind did not return the submitted 100-card list.")


def card_names(page):
    # ArcMind paginates the card explorer independently of the rest of the report.
    names = []
    table = page.get_by_role("table").filter(has=page.get_by_role("columnheader", name="Name", exact=True))
    rows = table.locator("tbody tr:has(td)")
    progress = page.get_by_text(re.compile(r"^\d+[–-]\d+ of \d+ cards$"))
    while len(names) < 100:
        progress.wait_for()
        start, end, total = map(int, re.findall(r"\d+", progress.inner_text()))
        if start != len(names) + 1 or not start <= end <= total <= 100:
            break
        rows.nth(end - start).wait_for()
        batch = rows.evaluate_all("rows => rows.map(row => row.cells[0].innerText.trim())")
        if len(batch) != end - start + 1:
            break
        names.extend(batch)
        if end == total:
            return names
        page.get_by_role("listitem", name="Next Page", exact=True).click()
        page.get_by_text(re.compile(rf"^{end + 1}[–-]\d+ of {total} cards$")).wait_for()
    raise ReportError("Could not verify all pages of ArcMind’s card table.")


def violations(text):
    """Only copy rules ArcMind explicitly flags, with any card names it displays."""
    return [" · ".join(line.strip().rstrip("!") for line in block.splitlines() if line.strip())[:600]
            for block in re.findall(r"🚫([^🚫✅]+)", text) if block.strip()][:10]


def report_details(page, result):
    from playwright.sync_api import Error
    # ArcMind replaces /analysis with its share address after rendering the score.
    # A missing link or tooltip must not discard an otherwise verified rating.
    try:
        page.wait_for_url(ANALYSIS, wait_until="commit", timeout=4000)
        if ANALYSIS.fullmatch(page.url):
            result["deckUrl"] = page.url
    except Error:
        pass
    lower = result.get("scoreBracket")
    if not lower or lower >= result.get("restrictionBracket", 0):
        return
    label = re.compile(rf"^Bracket {lower} — ")
    try:
        page.get_by_role("button", name=label).click(timeout=2000)
        dialog = page.get_by_role("dialog", name=label)
        reasons = violations(dialog.inner_text(timeout=2000))
        if reasons:
            result["restrictions"] = reasons
    except Error:
        pass
    finally:
        page.keyboard.press("Escape")


def analyze(commander, cards, partner=""):
    expected = card_counts(commander, cards, partner)
    with browser_session() as browser:
        page = browser.new_page(locale="en-US")
        page.set_default_timeout(30000)
        page.goto(CALCULATOR, wait_until="domcontentloaded")
        box = page.get_by_role("textbox", name="Paste your decklist", exact=True)
        box.wait_for()
        decline = page.get_by_role("button", name="Decline optional uses", exact=True)
        if decline.is_visible():
            decline.click()
        box.fill(deck_text(commander, cards, partner))
        page.get_by_role("button", name="Analyze Deck", exact=True).click()
        heading = page.get_by_role("heading", name=re.compile(r"^Commander: "))
        heading.wait_for()
        title = heading.get_attribute("aria-label")
        page.get_by_role("group", name=re.compile(r"^Bracket [1-5] of 5$")).wait_for()
        labels = page.locator("[aria-label]:visible").evaluate_all(
            "els => els.map(el => el.getAttribute('aria-label'))")
        details = page.get_by_role("group", name="Bracket details", exact=True).inner_text()
        result = extract(labels, details)
        names = card_names(page)
        report_details(page, result)
        page.get_by_role("button", name=re.compile(r"Edit list$", re.I)).click()
        returned = page.get_by_role("textbox", name="Edit List", exact=True).input_value()
        verify(commander, partner, expected, title, names, returned)
        return result
