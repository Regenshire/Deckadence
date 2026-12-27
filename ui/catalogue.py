"""Card Catalogue in the Cards menu, using the shared card library and print pipeline."""
import json
import sqlite3

from flask import Blueprint, g, jsonify, render_template, request, send_file

from contextlib import closing
from db import catalogue, collection_helper, price_history
from db.card_treatments import FOILS, TREATMENTS
from db.database import (isolation_operation, most_recent_printings_by_name,
                         resolve_most_recent_chaos_card_printing_for_import_item)


def selected_cards():
    """The shared Print / Export dialog and its tuning preview use the same selection."""
    return catalogue.print_selection(
        json.loads(request.form.get("catalogue_ids", "[]")),
        request.form.get("catalogue_revision", type=int),
        request.form.get("catalogue_quantities") == "1")


def register_catalogue_routes(app, services):
    bp = Blueprint("catalogue", __name__, url_prefix="/card-catalogue")

    @bp.before_request
    def local_writes():
        if request.method == "POST":
            if request.headers.get("Sec-Fetch-Site") == "cross-site" or (
                    request.origin and request.origin.rstrip("/") != request.host_url.rstrip("/")):
                return jsonify(ok=False, message="Open the catalogue in Deckadence."), 403
            if request.endpoint not in {"catalogue.print_cards", "catalogue.import_list",
                                        "catalogue.recent_printings", "catalogue.search_printings"} and not request.is_json:
                return jsonify(ok=False, message="Expected a JSON request."), 400

    @bp.errorhandler(ValueError)
    @bp.errorhandler(LookupError)
    @bp.errorhandler(sqlite3.Error)
    def invalid(exc):
        stale = isinstance(exc, catalogue.StaleCatalogue)
        message = str(exc)
        if isinstance(exc, sqlite3.Error):
            app.logger.exception("Catalogue database operation failed")
            message = "The catalogue database is unavailable. Try again."
        if request.endpoint == "catalogue.print_cards":
            return message, 409 if stale else 400, {"Content-Type": "text/plain"}
        return jsonify(ok=False, message=message), 409 if stale else 400

    @bp.get("")
    def index():
        config = services["get_request_config"]()
        return render_template("card_catalogue.html",
                               catalogue_treatments=list(TREATMENTS.items()),
                               scanner_sound_enabled=str(config.get("sound_enabled", "1")).strip() == "1",
                               print_export_defaults=services["get_print_export_defaults_from_config"](config))

    @bp.get("/artwork")
    def artwork():
        return jsonify(ok=True, artwork=catalogue.artwork())

    @bp.get("/state")
    def state():
        response = jsonify(ok=True, **catalogue.snapshot())
        response.headers["Cache-Control"] = "no-store"
        return response

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("Check the selected cards.")
        return data

    @bp.post("/price-history")
    def history():
        with closing(catalogue.get_db_connection()) as db:
            db.execute("BEGIN")
            records = price_history.read(db, body())
        return jsonify(ok=True, records=records)

    @bp.get("/collection-helper/sets")
    def helper_sets():
        return jsonify(ok=True, sets=collection_helper.set_choices(), foils=FOILS)

    @bp.post("/collection-helper")
    def helper_printings():
        return jsonify(ok=True, cards=collection_helper.printings(body().get("sets")))

    @bp.post("/collection-helper/pdf")
    def helper_pdf():
        from ui.collection_checklist import build_checklist, checklist_title
        data = body()
        pdf = build_checklist(data, services)
        return services["build_inline_pdf_response"](pdf, f"Deckadence {checklist_title(data)}.pdf")

    @bp.post("/match-printings")
    def match_printings():
        data = body()
        return jsonify(ok=True, card_uuids=catalogue.matching_printings(
            data.get("card_uuids"), data.get("catalogue_status")))

    @bp.post("/import-list")
    def import_list():
        return services["card_library_import_list_response"]()

    @bp.post("/import-list/recent")
    def recent_printings():
        # Resolve here. The client commits these entries through the same
        # revision-checked transaction and Undo as a manual multi-selection.
        text = services["read_import_text_from_request"]()
        if not text:
            raise ValueError("Paste a card list or select a file.")
        items = services["parse_custom_draft_bulk_import_text"](text)
        matches, missing = [], []
        for item in items:
            row = resolve_most_recent_chaos_card_printing_for_import_item(
                item, catalogue_status=request.form.get("catalogue_status", ""))
            name = str(item.get("card_name") or "")
            if not row or row["card_name"].casefold() != name.casefold():
                missing.append(name)
                continue
            quantity = services["parse_custom_draft_bulk_import_quantity"](item.get("quantity") or 1)
            matches.append(dict(card_uuid=row["card_uuid"], quantity=quantity))
        if not matches:
            raise ValueError("No matching cards found. Check card names and printing numbers.")
        return jsonify(ok=True, matches=matches, unmatched_count=len(missing), unmatched=missing[:50])

    @bp.post("/search/recent")
    def search_printings():
        def pages():
            page = 1
            while True:
                rows, total = services["card_library_search_page"](
                    "__CARD_IMAGE_PICKER__", (request.args.get("q") or "").strip(), page, 1000)
                yield from rows
                if not rows or page * 1000 >= total:
                    return
                page += 1

        matches, missing = most_recent_printings_by_name(pages())
        return jsonify(ok=True, matches=[dict(card_uuid=row["card_uuid"]) for row in matches.values()],
                       unmatched_count=missing)

    @bp.post("/change")
    def edit():
        return jsonify(ok=True, **catalogue.change(body()))

    @bp.post("/<key>/printing")
    def printing(key):
        return jsonify(ok=True, **catalogue.change_printing(
            key, request.args.get("revision", type=int), str(body().get("card_uuid", ""))))

    @bp.post("/print")
    @isolation_operation
    def print_cards():
        cards = selected_cards()
        title = "Card Catalogue"
        services["set_request_print_export_overrides_from_form"](request.form, default_label_text=title)
        g.print_export_include_pack_label_cards_override = False
        if request.form.get("print_export_action") == "export":
            rows = services["build_campaign_preview_image_export_rows"]({"cards": cards, "display_name": title})
            for row in rows:
                row.update(pack_tracking_code="", pack_booster_name="")
            archive = services["build_chaos_card_image_export_zip"](export_rows=rows, separate_special_slots=False)
            return send_file(archive["zip_path"], mimetype="application/zip", as_attachment=True,
                             download_name="Card Catalogue.zip", max_age=0)
        pdf = services["build_chaos_pack_pdf"](cards, title, include_pack_labels=False, pack_tracking_code=None)
        return services["build_inline_pdf_response"](pdf, "Card Catalogue.pdf")

    app.register_blueprint(bp)
    from ui.catalogue_scanner import bp as scanner_bp
    app.register_blueprint(scanner_bp)
    from ui.phone_scanner import register_phone
    register_phone(app, services)
