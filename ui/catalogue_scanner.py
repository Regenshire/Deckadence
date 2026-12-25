"""Loopback-only scan operations. No scanner endpoint writes to inventory."""
from contextlib import closing
from pathlib import Path
import json
import math
import sqlite3
import re
import sys

from flask import (Blueprint, Response, abort, current_app, jsonify, make_response,
                   render_template, request, url_for)

from db import database
from db.card_treatments import FOILS, foil_treatments, treatment_tags
from settings import CARD_SIZE_PERCENTAGES
from ui.lifecycle import local_request

bp = Blueprint("catalogue_scanner", __name__, url_prefix="/card-catalogue/scanner")


@bp.before_request
def local_only():
    if not local_request() or request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
        abort(403)
    if request.method == "POST":
        if request.origin != request.host_url.rstrip("/"):
            abort(403)
        request.max_content_length = 20_000_000


@bp.after_request
def private(response):
    response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN",
                             "Cross-Origin-Resource-Policy": "same-origin"})
    return response


@bp.get("/picker")
def picker():
    return render_template("catalogue_scan_picker.html", global_card_size_percentages=CARD_SIZE_PERCENTAGES,
                           card_frame_effect_options=database.get_card_frame_effect_options)


def _thumbnail(uid):
    return url_for("catalogue_scanner.thumbnail", uid=uid)


@bp.get("/thumbnail/<uid>")
def thumbnail(uid):
    # The normal preview redirects cache misses to the image provider. Keep
    # scan review local, including an automatic shortlist the user didn't type.
    preview = current_app.view_functions["chaos_card_image_preview"]
    image = make_response(preview(card_uuid=uid))
    if image.status_code == 200 or image.status_code == 304:
        return image
    image.close()
    return current_app.send_static_file("img/moxfield_empty.svg")


@bp.get("/library")
def library():
    search = current_app.view_functions["card_library_search"]
    result = make_response(search())
    if not result.is_json or result.status_code != 200:
        return result
    data = result.get_json()
    items = data.get("results", ())
    if items:
        ids = [item["card_uuid"] for item in items]
        matches = {row["uid"]: row for row in printings(
            " WHERE c.card_uuid IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}
        for item in items:
            row = matches.get(item["card_uuid"], {})
            item.update(image_src=_thumbnail(item["card_uuid"]),
                        implicitFinish=row.get("implicitFinish", 0), surge=row.get("surge", 0),
                        printingId=row.get("printingId"), foilLabel=row.get("foilLabel"))
    return jsonify(data)


QUERY = """
 SELECT c.card_uuid uid, c.card_name name, c.set_code code, c.collector_number no,
        c.rarity, s.set_name AS 'set', s.local_icon_svg_path icon, c.scryfall_id,
        instr(c.promo_types_json, '"surgefoil"')>0 surge, c.promo_types_json
 FROM chaos_cards c LEFT JOIN sets s USING (set_code)
"""


def printings(where, values):
    with closing(database.get_db_connection()) as db:
        found = [dict(r) for r in db.execute(QUERY + where, values)]
    from db.card_finishes import automatic_finish, printing_finishes
    finishes = printing_finishes()
    for item in found:
        sid = item.pop("scryfall_id")
        item["printingId"] = sid or item["uid"]
        item["implicitFinish"] = automatic_finish(finishes, sid, item["surge"])
        foils = foil_treatments(treatment_tags(item.pop("promo_types_json")))
        if foils:
            item["foilLabel"] = " / ".join(FOILS[tag] for tag in foils)
        item["preview"] = _thumbnail(item["uid"])
        icon = item["icon"] or ""
        if not re.fullmatch(r"img/set_icons/[a-zA-Z0-9_-]+\.svg", icon):
            item["icon"] = None
    return found


@bp.get("/search")
def search():
    return search_cards(request.args.get("q", ""))


def search_cards(query):
    query = query.strip()[:100]
    words = query.replace("#", "").split()[:8]
    if not words:
        return jsonify([])
    terms = ["instr(lower(c.card_name||' '||c.set_code||' '||c.collector_number"
             "||' '||ifnull(s.set_name,'')),lower(?))>0"] * len(words)
    return jsonify(printings(" WHERE " + " AND ".join(terms) +
        " ORDER BY (c.card_name=? COLLATE NOCASE) DESC,s.release_date DESC,"
        " (instr(c.collector_number,'†')>0) LIMIT 40",
        words + [query]))


def session_id():
    key = request.headers.get("X-Scan", "")
    if not re.fullmatch(r"[0-9a-f-]{36}", key):
        abort(400)
    return key


def camera():
    # Installation of the optional scanning dependencies is independent of
    # using the catalogue. Even without them, manual capture and selection work.
    try:
        from scanner import live
        return live
    except ImportError:
        abort(503)


def decode():
    if request.mimetype != "image/jpeg":
        abort(415)
    try:
        return camera().decode(request.get_data())
    except ValueError:
        abort(400)


@bp.route("/cleanup", methods=["GET", "POST"])
def cleanup():
    """Clear volatile scanner state only. Never walk shared upload or image directories."""
    hub = current_app.extensions["phone_scanner"]
    if request.method == "POST":
        if request.get_json(silent=True) != {"confirm": "clear-scanner-photos"}:
            abort(400)
        # The optional reader can be missing or never started.
        live = sys.modules.get("scanner.live")
        if live is not None:
            with live.camera_lock:
                live.sessions.clear()
        with hub.lock:
            hub.clear(notify=True)
            hub.cleanup_version += 1
    return jsonify(version=hub.cleanup_version)


@bp.post("/end")
def end():
    key = session_id()
    camera().end(key)
    return "", 204


@bp.post("/frame")
def frame():
    key, step = session_id(), request.headers.get("X-Step")
    timestamp = request.headers.get("X-Time", type=float)
    if timestamp is None or not math.isfinite(timestamp) or timestamp < 0:
        abort(400)
    image = decode()
    try:
        result = camera().inspect_frame(key, step, timestamp, image)
    except OverflowError:
        abort(429)
    except LookupError:
        abort(409)
    except ValueError:
        abort(400)
    return Response(result, mimetype="image/jpeg") if isinstance(result, bytes) else jsonify(result)


@bp.post("/prepare")
def prepare():
    try:
        return jsonify(camera().prepare(Path(database.DATABASE_PATH)))
    except ImportError:
        return jsonify(message="Automatic reading unavailable."), 503


@bp.post("/binder")
def binder_page():
    """Return native card crops and normalized overlays, without keeping a page."""
    from base64 import b64encode
    from hashlib import blake2s

    frame = decode()
    from scanner.binder import pockets, tracking_sample
    import cv2 as cv
    cards = []
    for points, crop in pockets(frame):
        ok, photo = cv.imencode(".jpg", crop, [cv.IMWRITE_JPEG_QUALITY, 97])
        if ok:
            cards.append({"points": points, "jpeg": b64encode(photo).decode("ascii"),
                          "tracking": tracking_sample(crop),
                          "signature": blake2s(photo, digest_size=16).hexdigest()})
    return jsonify(cards=cards, ratio=frame.shape[1] / frame.shape[0])


@bp.post("/identify")
def identify():
    image = decode()
    try:
        return jsonify(classify(image,compare_art=request.headers.get("X-Compare-Art")=="1"))
    except ImportError:
        return jsonify(message="Local reader unavailable. Choose a printing manually."), 503


@bp.route("/database", methods=["GET", "POST"])
def scanner_database():
    from scanner import learning
    from scanner.updates import updater
    path = Path(database.DATABASE_PATH)
    try:
        if request.method == "POST":
            request.max_content_length = 2048
            body = request.get_json(silent=True)
            action = body.get("action") if isinstance(body, dict) else None
            if action in ("automatic", "learning") and type(body.get("enabled")) is bool:
                updater.configure(path, action, body["enabled"])
            elif action in ("update", "rebuild", "history"):
                if not updater.start(path, mode=action):
                    return jsonify(message="A database update is already running."), 409
            elif action == "cancel":
                updater.cancel()
            elif action == "forget" and body.get("confirm") is True:
                learning.clear(path)
            else:
                return jsonify(message="Invalid scanner action."), 400
        return jsonify(updater.status(path))
    except (sqlite3.Error, OSError):
        current_app.logger.exception("Scanner database unavailable")
        return jsonify(message="Cannot access the scanner database. Check the data folder."), 503


@bp.post("/corrections")
def corrections():
    from scanner import learning
    request.max_content_length = 300_000
    try:
        return jsonify(saved=learning.remember(database.DATABASE_PATH, request.get_json(silent=True)))
    except ValueError as error:
        return jsonify(message=str(error)), 400
    except (OSError, sqlite3.Error):
        return jsonify(message="Corrections could not be saved."), 503


def _prefer_standard_printing(cards):
    """Keep a dagger variant selectable, but prefer its unmarked counterpart."""
    if not cards or "†" not in (cards[0].get("no") or ""):
        return False
    lead = cards[0]
    # The model (including learned corrections) can return only the variant.
    # Always check the same card and set. In 4ED, for example, the plain #107
    # is an entirely different card from #107†.
    options = printings(
        " WHERE c.set_code=? AND c.card_name=? AND c.collector_number<>''"
        " AND instr(c.collector_number,'†')=0 ORDER BY c.card_uuid",
        (lead["code"], lead["name"]))
    if not options:
        return False
    by_number = {card["no"]: card for card in options}
    number = lead["no"]
    # POR #118†s maps to #118s, but SOI #265†a maps to #265.
    standard = (by_number.get(number.replace("†", "")) or
                by_number.get(number.partition("†")[0]))
    if not standard:
        if len(by_number) == 1:
            standard = options[0]
        else:
            standard = next((p for p in cards if p["code"] == lead["code"] and
                             p["name"] == lead["name"] and p["no"] in by_number), None)
    if not standard:
        return False
    cards[:] = [standard, *(p for p in cards if p["uid"] != standard["uid"])]
    return True


def classify(image, *, compare_art):
    from scanner import references, learning
    path = Path(database.DATABASE_PATH)
    try:
        enabled = references.options(path)["learning"]
    except (OSError, sqlite3.Error):
        enabled = False
    result = camera().identify(path, image, include_appearance=compare_art or enabled)
    ids = [c["card_uuid"] for c in result["candidates"][:12]]
    learned = None
    if enabled and result["status"] not in ("matched", "provisional"):
        try:
            learned = learning.match(path, result.get("appearance"))
        except (OSError, sqlite3.Error):
            current_app.logger.warning("Scanner corrections unavailable", exc_info=True)
        if learned:
            ids = [learned, *(uid for uid in ids if uid != learned)]
    cards = []
    if ids:
        found = printings(" WHERE c.card_uuid IN (" + ",".join("?" for _ in ids) + ")", ids)
        cards = sorted(found, key=lambda p: ids.index(p["uid"]))
    reply = dict(status=result["status"], cards=cards, finish=result.get("finish"),
                 evidence=result.get("evidence"), regions=result.get("regions"),
                 rotation=result.get("rotation", 0))
    if learned and cards and cards[0]["uid"] == learned:
        physical = result.get("finish") or {}
        # A saved identification changes the printing, not the visible star.
        finish = dict(physical, allowed=()) if physical.get("reason") == "camera_separator" else None
        reply.update(status="review", evidence="learned", finish=finish)
    if _prefer_standard_printing(cards):
        # Carry over the physical separator, not the other printing's metadata.
        physical = reply.get("finish") or {}
        reply["finish"] = (dict(physical, allowed=()) if physical.get("reason") in
                           ("camera_separator", "separator") else None)
        if reply["evidence"] != "title_only":
            reply["evidence"] = "standard_printing"
    if result.get("appearance"):
        reply["appearance"] = result["appearance"]
        reply["learning"] = enabled
    if result.get("layout",{}).get("mark"):
        reply["mark"] = result["layout"]["mark"]
    return reply
