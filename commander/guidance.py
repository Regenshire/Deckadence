"""Monitor public Wizards pages without sending decks or adopting unreviewed rules."""
from datetime import datetime, timezone
from html.parser import HTMLParser
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time

import requests
import paths
from . import brackets

# A published check-in may leave the rules unchanged. Only flag it for review.
CHECK_INS = ("2027-03-08", "2027-06-21", "2027-10-04", "2027-12-13")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.extend(data.split())


def fingerprint(page):
    parser = _Text()
    parser.feed(page)
    text = " ".join(parser.parts)
    start = text.index("Commander Brackets Overview")
    end = text.index("Latest Products", start)
    section = text[start:end]
    if len(section) < 300 or "Game Changers" not in section:
        raise ValueError("Incomplete Commander guidance.")
    return hashlib.sha256(section.encode()).hexdigest()


def publications(page):
    if "/en/news/announcements/" not in page:
        raise ValueError("Incomplete Wizards announcement page.")
    found = set()
    for slug, date in re.findall(
            r"/en/news/announcements/(commander-(?:brackets|banned-and-restricted)[a-z-]*-"
            r"([a-z]+-\d{1,2}-20\d\d))(?=[^a-z0-9-]|$)", page):
        try:
            # English URL slugs must work on non-English Windows locales.
            month, day, year = date.split("-")
            number = "january february march april may june july august september october november december".split().index(month)+1
            published = datetime(int(year), number, int(day)).date().isoformat()
        except ValueError:
            continue
        if published > brackets.CURRENT:
            found.add((published, slug))
    return sorted(found)


def _path():
    return Path(paths.DATA_ROOT_DIR)/"cache"/"commander-guidance.json"


def status():
    try:
        record = json.loads(_path().read_text(encoding="utf8"))
        if isinstance(record, dict) and record.get("edition") == brackets.CURRENT:
            return record
    except (OSError, ValueError):
        pass
    return {}


def _read(url, agent):
    with requests.get(url, headers={"User-Agent": agent}, timeout=(5, 15),
                      allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        body = bytearray()
        for block in response.iter_content(32*1024):
            body.extend(block)
            if len(body) > 4*1024*1024:
                raise ValueError("Oversize Wizards page.")
    return body.decode("utf8")


def refresh(agent):
    path = _path()
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    previous = status()
    if previous and path.is_file() and time.time()-path.stat().st_mtime < 86400:
        if today not in CHECK_INS or previous.get("checked") == today:
            return
    news = publications(_read(brackets.ANNOUNCEMENTS, agent))
    digest = fingerprint(_read(brackets.FORMAT, agent))
    record = dict(edition=brackets.CURRENT, checked=today, digest=digest,
                  changed=previous.get("changed", False) or digest != BASELINE)
    if news:
        date, slug = news[-1]
        record.update(published=date, url=brackets.ANNOUNCEMENTS+"/"+slug)
    if previous.get("published","") > record.get("published",""):
        record.update(published=previous["published"], url=previous["url"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as tmp:
        json.dump(record, tmp)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


BASELINE = "e801a3573b4061f1a63be7655395d40e535281645d8c659192d2913a76061e36"


def start_monitor(agent):
    """Run once per app process. Check the cache hourly, fetch at most daily."""
    def monitor():
        while True:
            try:
                refresh(agent)
            except Exception:
                logging.getLogger(__name__).warning("Keeping the last Wizards guidance check", exc_info=True)
            time.sleep(3600)

    threading.Thread(target=monitor, name="Commander guidance", daemon=True).start()
