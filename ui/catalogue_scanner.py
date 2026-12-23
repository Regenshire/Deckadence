"""Loopback-only scan operations. No scanner endpoint writes to inventory."""
from contextlib import closing
from pathlib import Path
import math
import re
import sys

from flask import (Blueprint, Response, abort, current_app, jsonify, make_response,
                   render_template, request, url_for)

from db import database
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
    for item in data.get("results", ()):
        item["image_src"] = _thumbnail(item["card_uuid"])
    return jsonify(data)


QUERY = """
 SELECT c.card_uuid uid, c.card_name name, c.set_code code, c.collector_number no,
        c.rarity, s.set_name AS 'set', s.local_icon_svg_path icon
 FROM chaos_cards c LEFT JOIN sets s USING (set_code)
"""


def printings(where, values):
    with closing(database.get_db_connection()) as db:
        found = [dict(r) for r in db.execute(QUERY + where, values)]
    for item in found:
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
        " ORDER BY (c.card_name=? COLLATE NOCASE) DESC,s.release_date DESC LIMIT 40",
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


@bp.post("/identify")
def identify():
    image = decode()
    try:
        return jsonify(classify(image,compare_art=request.headers.get("X-Compare-Art")=="1"))
    except ImportError:
        return jsonify(message="Local reader unavailable. Choose a printing manually."), 503


def classify(image, *, compare_art):
    result = camera().identify(Path(database.DATABASE_PATH), image, include_appearance=compare_art)
    ids = [c["card_uuid"] for c in result["candidates"][:12]]
    cards = []
    if ids:
        found = printings(" WHERE c.card_uuid IN (" + ",".join("?" for _ in ids) + ")", ids)
        cards = sorted(found, key=lambda p: ids.index(p["uid"]))
    reply = dict(status=result["status"], cards=cards, finish=result.get("finish"),
                 evidence=result.get("evidence"), regions=result.get("regions"),
                 rotation=result.get("rotation", 0))
    if result.get("appearance"):
        reply["appearance"] = result["appearance"]
    if result.get("layout",{}).get("mark"):
        reply["mark"] = result["layout"]["mark"]
    return reply
