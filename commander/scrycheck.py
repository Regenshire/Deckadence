"""ScryCheck partner API. Only public scores and analysis links leave this module."""
from datetime import datetime, timezone
import re
import time

import requests

from . import credentials
from .edh import card_counts, key, ReportError

API = "https://scrycheck.com/api/v1"
ANALYSIS = re.compile(r"https://scrycheck\.com/deck/[\w-]+")
VECTORS = ("velocity", "consistency", "interaction", "efficiency", "lethality")
MISSING_KEY = "Add a scoring API key in Settings before using this provider."
_retry_at = 0


def configured():
    return bool(credentials.source())


def _number(value, limit):
    return type(value) in (float, int) and 0 <= value <= limit


def _valid_hash(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value)


def extract(data, leaders, counts):
    names = data.get("commanders")
    if (not isinstance(names, list) or not all(isinstance(n, str) for n in names)
            or sorted(map(key, names)) != sorted(map(key, leaders))
            or data.get("totalCardCount") != counts.total() - len(leaders)
            or data.get("uniqueCardCount") != len(counts) - len(leaders)
            or data.get("incomplete") is not False or data.get("importWarnings") != []):
        raise ReportError("ScryCheck could not verify the commanders and complete main deck.")
    power, bracket, vectors = (data.get(k) for k in ("powerLevel", "bracket", "vectors"))
    if (not all(isinstance(v, dict) for v in (power, bracket, vectors))
            or not _number(power.get("level"), 10)
            or type(bracket.get("number")) is not int or bracket["number"] not in range(1, 6)
            or not all(_number(vectors.get(k), 100) for k in VECTORS)
            or not _valid_hash(data.get("deckHash"))):
        raise ReportError("ScryCheck returned an incomplete or invalid score.")
    result = dict(power=power["level"], bracket=bracket["number"], deckHash=data["deckHash"],
                  checked=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  scoringVersion=data.get("scoringVersion"), **{k: vectors[k] for k in VECTORS})
    url = data.get("deckUrl")
    if isinstance(url, str) and ANALYSIS.fullmatch(url):
        result["deckUrl"] = url
    interval = power.get("interval")
    if isinstance(interval, dict) and all(_number(interval.get(k), 10) for k in ("low", "high")):
        result.update(low=interval["low"], high=interval["high"])
    basis = bracket.get("basis")
    if isinstance(basis, dict) and isinstance(basis.get("explanation"), str):
        result["explanation"] = basis["explanation"][:600]
    speed = data.get("winSpeed")
    if isinstance(speed, dict) and isinstance(speed.get("display"), str):
        result["winSpeed"] = speed["display"][:100]
    return result


def _request(path, payload=None):
    global _retry_at
    if time.monotonic() < _retry_at:
        raise ReportError("ScryCheck paused requests. Try again after the provider’s cooldown.")
    token = credentials.read()
    if not token:
        raise ReportError(MISSING_KEY)
    try:
        response = requests.request("POST" if payload else "GET", API + path,
            headers={"Authorization": "Bearer " + token}, json=payload, timeout=(6, 40), allow_redirects=False)
        if response.status_code in (429, 503):
            delay = response.headers.get("Retry-After", "")
            seconds = int(delay) if delay.isdigit() else 60
            _retry_at = time.monotonic() + max(1, seconds)
            raise ReportError(f"ScryCheck paused requests. Try again in {seconds} seconds.")
        if response.status_code == 404 and not payload:
            error = response.json().get("error")
            if isinstance(error, dict) and error.get("code") == "NOT_ANALYZED":
                return None
        if response.status_code in (401, 403, 404):
            raise ReportError("ScryCheck denied access. Check the API key in Settings.")
        if response.status_code != 200:
            raise ReportError(f"ScryCheck could not analyze this list (HTTP {response.status_code}).")
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ReportError("Could not read ScryCheck. Check the connection and try again later.") from None
    if not isinstance(body, dict) or body.get("success") is not True or not isinstance(body.get("data"), dict):
        raise ReportError("ScryCheck did not return an analysis.")
    return body["data"]


def analyze(commander, cards, partner="", *, previous=None, force=False):
    counts = card_counts(commander, cards, partner)
    leaders = [n for n in (commander, partner) if n]
    saved_hash = (previous or {}).get("deckHash")
    if not force and _valid_hash(saved_hash):
        cached = _request("/decks/" + saved_hash)
        if cached and cached.get("deckHash") == saved_hash and (
                cached.get("freshness") or {}).get("scoringVersionCurrent") is True:
            return extract(cached, leaders, counts)
    payload = dict(commanders=leaders, deckList=cards)
    if force:
        payload["forceRefresh"] = True
    return extract(_request("/analyze", payload), leaders, counts)
