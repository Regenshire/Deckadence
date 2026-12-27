"""Short-lived, one-controller/one-screen broadcasts. No draft or database writes."""
from base64 import b64encode
from collections import deque
from ipaddress import ip_address
from pathlib import Path
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import unquote

from flask import Blueprint, abort, jsonify, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from paths import DATA_ROOT_DIR
from settings import resolve_chaos_sound_profile


MUSIC_FILE = Path(DATA_ROOT_DIR) / "chaos-tv.mp3"


def _key():
    return secrets.token_urlsafe(32)


def _text(value, limit=200):
    if not isinstance(value, str) or len(value) > limit:
        abort(400)
    return value


def _image(value, *prefixes):
    path = _text(value, 1024)
    decoded = unquote(path)
    if (not path.startswith(prefixes) or "\\" in decoded or ".." in decoded.split("/")
            or any(ord(char) < 32 for char in decoded)):
        abort(400)
    return path


def _presentation(data):
    """Accept display metadata only. Never relay card contents, HTML or arbitrary URLs."""
    if not isinstance(data, dict):
        abort(400)
    state = {k: _text(data.get(k, "")) for k in ("draft", "player", "theme")}
    state["campaignMode"] = data.get("campaignMode") is True
    state["portrait"] = (_image(data["portrait"], "/campaign-chaos/player-portrait/")
                         if data.get("portrait") else "")
    state["empty"] = data.get("empty") if data.get("empty") in ("no_packs", "exhausted") else ""
    packs = data.get("packs")
    if packs is None:
        return state
    stop, count = data.get("stop"), data.get("count")
    if (not isinstance(packs, list) or not 1 <= len(packs) <= 15 or
            type(stop) is not int or not 0 <= stop < len(packs) or
            type(count) is not int or not 0 <= count <= 100000):
        abort(400)
    state["packs"] = []
    for pack in packs:
        if not isinstance(pack, dict):
            abort(400)
        state["packs"].append({
            "name": _text(pack.get("name"), 512),
            "image": _image(pack.get("image"), "/static/img/pack_art/", "/runtime-pack-art/"),
        })
    effect = data.get("effect")
    state.update(stop=stop, count=count, booster=_text(data.get("booster", "")),
                 setCode=_text(data.get("setCode", ""), 64),
                 soundProfile=resolve_chaos_sound_profile(data.get("soundProfile")),
                 effect=effect if effect in ("badpack", "jackpot") else "normal")
    return state


class Display:
    def __init__(self, pin, now):
        self.pin = pin
        self.pair_token = secrets.token_urlsafe(16)
        self.viewer = _key()
        self.owner = None
        self.seen = self.updated = self.created = now
        self.revision = 0
        self.events = deque(maxlen=12)
        self.last_id = None

    def publish(self, state, event_id=None):
        if event_id and event_id == self.last_id:
            return
        self.last_id = event_id
        self.revision += 1
        self.events.append({"revision": self.revision, "state": state, "animate": bool(event_id)})


def register_draft_tv(app, get_config, build_access_url, build_qr_code_png_bytes):
    bp = Blueprint("draft_tv", __name__, url_prefix="/tv")
    screens = {}
    failures = {}
    lock = Lock()

    def sweep(now):
        for key, screen in list(screens.items()):
            if (now - screen.seen > 120 or now - screen.updated > 600 or
                    (not screen.owner and now - screen.created > 300)):
                del screens[key]
        for address, (_, expires) in list(failures.items()):
            if expires <= now:
                del failures[address]

    def create(now):
        if len(screens) >= 32:
            abort(429)
        pins = {s.pin for s in screens.values()}
        pin = None
        while not pin or pin in pins:
            pin = f"{secrets.randbelow(10000):04d}"
        screen = Display(pin, now)
        screens[screen.viewer] = screen
        return screen

    @bp.before_request
    def local_only():
        try:
            addr = ip_address(request.remote_addr)
        except ValueError:
            abort(403)
        if not (addr.is_private or addr.is_loopback):
            abort(403)
        if request.method == "POST":
            request.max_content_length = 48000
            if (request.origin != request.host_url.rstrip("/") or
                    request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"):
                abort(403)
            if not isinstance(request.get_json(silent=True), dict):
                abort(400)

    @bp.after_request
    def private(response):
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"})
        return response

    @bp.errorhandler(HTTPException)
    def error(exc):
        return jsonify(message={
            400: "Invalid TV update.",
            403: "Check the code on the TV and try again.",
            410: "The broadcast ended. Pair the TV again.",
            429: "Too many pairing attempts or screens. Wait a minute and try again.",
        }.get(exc.code, "Could not reach the TV.")), exc.code

    @bp.app_template_global()
    def draft_music_available():
        return MUSIC_FILE.is_file()

    @bp.get("", strict_slashes=False)
    def display():
        enabled = get_config().get("sound_enabled", "1") == "1"
        return render_template("draft_tv.html", sound_enabled=enabled,
                               music_available=enabled and draft_music_available())

    @bp.get("/music")
    def music():
        with lock:
            sweep(monotonic())
            target = screens.get(request.headers.get("X-Draft-TV"))
            if not target or not target.owner:
                abort(403)
        return draft_music()

    @bp.post("/draft-music")
    def draft_music():
        # The controller uses the same local, same-origin POST checks as highlights.
        if get_config().get("sound_enabled", "1") != "1" or not draft_music_available():
            abort(404)
        return send_file(MUSIC_FILE, mimetype="audio/mpeg")

    @bp.post("/highlights")
    def highlights():
        # No session, selected variant, tracked pack ID or contents are needed.
        from modes.chaos_highlights import pack_highlights
        body = request.get_json()
        code = _text(body.get("setCode"), 64).strip().upper()
        booster = _text(body.get("booster")).strip().lower()
        if not code or not booster:
            abort(400)
        return jsonify(cards=pack_highlights(code, booster, get_config()))

    @bp.post("/screen")
    def screen():
        body = request.get_json()
        viewer = request.headers.get("X-Draft-TV", "")
        since = body.get("since")
        with lock:
            now = monotonic()
            sweep(now)
            target = screens.get(viewer)
            if not target:
                if viewer:
                    abort(410)
                target = create(now)
            target.seen = now
            if target.owner:
                # Opening or refreshing a display shows the latest result immediately.
                if type(since) is not int or since < target.revision - len(target.events):
                    events = [dict(target.events[-1], animate=False)]
                else:
                    events = [e for e in target.events if e["revision"] > since]
                # Offer the remote control after three missed phone check-ins.
                return jsonify(revision=target.revision, events=events, controllerAway=now - target.updated > 30)
            pending = dict(viewer=target.viewer, code=target.pin, revision=0)
            pair_token = target.pair_token

        # Render once on load or refresh, outside the lock. The fragment stays out of HTTP logs.
        if not viewer or since is None:
            link = f"{build_access_url()}{url_for('play_draft')}#tv-pair={pair_token}"
            try:
                png = build_qr_code_png_bytes(link)
                pending["qr"] = "data:image/png;base64," + b64encode(png).decode("ascii")
            except Exception:
                app.logger.warning("TV QR code unavailable. Manual pairing is still available.")
        return jsonify(pending)

    @bp.post("/leave")
    def leave():
        # A display may detach itself, but never control or stop another screen.
        viewer = request.headers.get("X-Draft-TV", "")
        with lock:
            if screens.pop(viewer, None) is None:
                abort(410)
        return jsonify(stopped=True)

    @bp.post("/connect")
    def connect():
        data = request.get_json()
        state = _presentation(data.get("state"))
        local_tab = data.get("localTab") is True
        pair_token = _text(data.get("pairToken", ""), 64)
        with lock:
            now = monotonic()
            sweep(now)
            if local_tab:
                target = create(now)
            else:
                address = request.remote_addr
                attempts, expires = failures.get(address, (0, now + 60))
                if attempts >= 8:
                    abort(429)
                target = next((s for s in screens.values() if not s.owner and
                               (s.pair_token == pair_token if pair_token else s.pin == data.get("code"))), None)
                if not target:
                    failures[address] = (attempts + 1, expires)
                    abort(403)
                failures.pop(address, None)
            target.owner = _key()
            target.pin = None
            target.pair_token = None
            target.updated = now
            target.publish(state)
            return jsonify(owner=target.owner, viewer=target.viewer if local_tab else None)

    @bp.post("/controller")
    def controller():
        key = request.headers.get("X-Draft-TV", "")
        data = request.get_json()
        with lock:
            now = monotonic()
            sweep(now)
            target = next((s for s in screens.values() if key and s.owner == key), None)
            if not target:
                abort(410)
            if data.get("stop") is True:
                del screens[target.viewer]
                return jsonify(stopped=True)
            if "state" in data:
                target.publish(_presentation(data["state"]), _text(data.get("event", ""), 80))
            target.updated = now
            return jsonify(online=now - target.seen < 8)

    app.register_blueprint(bp)
