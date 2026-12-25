"""Cards > Decks > Commander Decks."""
import re
import sqlite3
from contextlib import closing
from threading import Lock

from flask import Blueprint, g, has_request_context, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.datastructures import MultiDict

from db.database import get_config
from external_decks.core import ExternalDeckError, ExternalDeckRateLimitedError
from ui.lifecycle import local_request
from . import analysis, credentials, decklist, edh, imports, library, lists, local_scoring, printing, profile, portraits, scrycheck
from .browser import BrowserUnavailable
from .upgrades import Suggestions
from . import OPTIONAL_SCORERS, PROVIDERS, scorer_enabled, score_timing, score_trial


def register_commander_routes(app, config, print_defaults, set_overrides, compose, respond,
                              begin_progress=None, update_progress=None, builder_payload=None):
    suggestions = Suggestions()
    bp = Blueprint("commander", __name__, url_prefix="/deck-builder/commander")
    def allowed(provider):
        if provider not in OPTIONAL_SCORERS:
            return True
        # A queued job can outlive the request and a change in settings.
        return scorer_enabled(provider, config() if has_request_context() else get_config())

    def scorers():
        return {key: PROVIDERS[key] for key in ("local", *OPTIONAL_SCORERS) if allowed(key)}

    reports = library.Reports(allowed)
    app.jinja_env.globals.update(commander_key_source=credentials.source, commander_key_local=local_request,
                                 commander_scorers=scorers)
    app.extensions.setdefault("update_activity_checks", []).append(lambda: reports.running)
    write_lock = Lock()

    @bp.before_request
    def prepare():
        if request.endpoint == "commander.art":
            return
        if request.method == "POST":
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                return jsonify(error="Use Deckadence to submit this request."), 403
            if request.endpoint == "commander.print_cards" and not request.is_json:
                if request.headers.get("X-Requested-With") != "XMLHttpRequest":
                    return "Use Print / Export to print Commander decks.", 400
                data = request.form
            elif request.is_json and isinstance(request.get_json(), dict):
                data = request.json
            else:
                return jsonify(error="Expected a JSON request."), 400
            g.provider = data.get("provider", "local")
            if not isinstance(g.provider, str) or g.provider not in library.PROVIDERS:
                raise ValueError("Choose a supported scoring provider.")
            if not allowed(g.provider):
                raise ValueError(f"Enable {PROVIDERS[g.provider]} in Config → Advanced → Card Scoring first.")
            if g.provider == "scrycheck" and not scrycheck.configured():
                raise ValueError(scrycheck.MISSING_KEY)
        if request.endpoint not in ("commander.deck_analysis", "commander.deck_upgrades", "commander.score_test"):
            library.ensure_schema()

    @bp.errorhandler(ValueError)
    def invalid(exc):
        if request.endpoint == "commander.print_cards" and not request.is_json:
            return str(exc), 400, {"Content-Type": "text/plain; charset=utf-8"}
        return jsonify(error=str(exc)), 400

    @bp.errorhandler(BrowserUnavailable)
    def browser_missing(exc):
        if request.endpoint == "commander.print_cards" and not request.is_json:
            return str(exc), 503, {"Content-Type": "text/plain; charset=utf-8"}
        return jsonify(error=str(exc)), 503

    @bp.get("")
    def index():
        settings = print_defaults(config())
        return render_template("commander.html", print_export_defaults=settings, options={
            "templates": printing.templates(), "template": settings.get("print_template"),
        })

    @bp.post("/scoring-key")
    def scoring_key():
        if not local_request():
            return jsonify(error="Manage scoring keys on the computer running Deckadence."), 403
        with write_lock:
            action = request.json.get("action")
            credentials.update(action, request.json.get("key"))
            if action == "remove":
                lists.clear_provider("scrycheck")
            return jsonify(keySource=credentials.source()), 200, {"Cache-Control": "no-store"}

    @bp.get("/art/<uuid:sid>")
    def art(sid):
        return send_file(portraits.portrait(str(sid)), mimetype="image/jpeg", max_age=86400)

    @bp.post("/<int:deck_id>/upgrades")
    def deck_upgrades(deck_id):
        data = request.json
        result = suggestions.run(deck_id, data)
        if "packageId" in result:
            result["url"] = url_for("print_package_detail", package_id=result["packageId"])
        if data.get("action") in ("apply", "undo") and data.get("builder") and builder_payload:
            result["builder"] = builder_payload(deck_id)
        return jsonify(result), 200, {"Cache-Control": "no-store"}

    @bp.post("/<int:deck_id>/analysis")
    def deck_analysis(deck_id):
        with closing(library.get_db_connection()) as db:
            db.execute("BEGIN")
            result = analysis.snapshot(db, deck_id, request.json, allow_scrycheck=scrycheck.configured())
        if result is None:
            return jsonify(error="This deck is no longer available."), 404
        # Evaluate the actual preview, including unsaved Builder changes. Never retain a
        # saved score when the current card facts or indexes cannot support it.
        result["providers"] = {k: v for k, v in result["providers"].items() if k != "local" and allowed(k)}
        try:
            local = local_scoring.evaluate(result)
            if local:
                result["providers"]["local"] = local
                result["scoreTest"] = dict(commanders=score_trial.commander_choices(result["cards"]))
                result["scoreTiming"] = score_timing.timeline(result, local)
        except (ArithmeticError, KeyError, TypeError, ValueError, IndexError):
            # The local score is optional. The analysis page still works without it.
            import logging
            logging.getLogger(__name__).warning("Local Commander scoring unavailable", exc_info=True)
        response = jsonify(result)
        response.cache_control.no_store = True
        return response

    @bp.post("/<int:deck_id>/score-test")
    def score_test(deck_id):
        # No external reports, schema preparation or saved deck updates.
        try:
            with closing(library.get_db_connection()) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                if "query" in request.json:
                    result = dict(cards=score_trial.find_cards(db, request.json["query"]))
                else:
                    result = score_trial.compare(db, deck_id, request.json)
        except sqlite3.Error:
            return jsonify(error="The local card catalog is unavailable. Try again shortly."), 503
        except (ArithmeticError, KeyError, TypeError, IndexError):
            return jsonify(error="Card information is incomplete. Try another change."), 422
        return jsonify(result), 200, {"Cache-Control":"no-store"}

    @bp.post("/library")
    def overview():
        refresh = request.json.get("refresh") is True
        catalog = lists.catalog()
        for item in catalog:
            if not allowed(item["defaultProvider"]):
                item["defaultProvider"] = "local"
        lid = str(request.json.get("list") or "")
        active = next((item for item in catalog if item["id"] == lid), None)
        members = set(active["members"]) if active else set()
        # Resolve the default before queuing a single lookup. Polls and temporary
        # comparisons continue with the provider explicitly selected in the UI.
        provider = g.provider
        if active and (request.json.get("useListDefault") is True or "provider" not in request.json):
            provider = active["defaultProvider"] or provider
        current = request.json.get("current")
        only_current = request.json.get("onlyCurrent") is True
        decks = []
        for d in library.all_decks(provider):
            in_scope = (not lid or d["id"] in members) and (not only_current or d["id"] == current)
            decks.append(reports.public(d, refresh=refresh and in_scope, priority=d["id"] == current))
        return jsonify(decks=decks, lists=catalog, provider=provider)

    @bp.post("/lists")
    def change_list():
        default = request.json.get("defaultProvider", "")
        if not isinstance(default, str) or not allowed(default):
            raise ValueError("Choose an enabled default scoring provider.")
        with write_lock:
            return jsonify(id=lists.change(request.json))

    def imported(deck_id, status):
        return jsonify(id=deck_id, created=status == "created", status=status,
                       deck=reports.public(library.read(deck_id, provider=g.provider), refresh=True))

    @bp.get("/<int:deck_id>/edh/<version>")
    def edh_link(deck_id, version):
        # Build the provider's full decklist URL only on click, never in library responses.
        if not allowed("edh"):
            return "Enable EDHPowerLevel in Config → Advanced → Card Scoring first.", 403
        deck = library.read(deck_id, provider="edh")
        if not deck or not deck["eligible"] or deck["version"] != version:
            return "This deck changed or is incomplete. Reopen it in Commander Decks.", 409
        response = redirect(edh.deck_url(deck["leaders"][0], deck["cards"], *deck["leaders"][1:]))
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        return response

    @bp.post("/<int:deck_id>")
    def report(deck_id):
        data = request.json
        params = {}
        if "strategy" in data:
            strategy, plan = data.get("strategy"), data.get("plan")
            if not isinstance(strategy, str) or len(strategy) > 25 or not isinstance(plan, str) or len(plan) > 164:
                raise ValueError("Enter a strategy up to 25 characters and a description up to 164 characters.")
            params["edit"] = (strategy.strip(), " ".join(plan.split()))
        annotations = {}
        if "tag" in data:
            if not isinstance(data["tag"], str) or len(data["tag"]) > 40:
                raise ValueError("Enter a report card tag of up to 40 characters.")
            annotations["tag"] = " ".join(data["tag"].split())
        if "notes" in data:
            if not isinstance(data["notes"], str) or len(data["notes"]) > 4000:
                raise ValueError("Enter up to 4,000 characters of deck notes.")
            annotations["notes"] = data["notes"].strip()
        if "bracketOverride" in data:
            override = data["bracketOverride"]
            if override is not None and (type(override) is not int or not 1 <= override <= 5):
                raise ValueError("Choose automatic scoring or a bracket from 1 to 5.")
            annotations["bracketOverride"] = override
        if annotations:
            params["annotations"] = annotations
        current = library.read(deck_id, provider=g.provider, **params)
        if not current and annotations:
            return jsonify(error="This Commander deck is no longer available."), 404
        if "linkVersion" in data:
            if not current or current["version"] != data["linkVersion"] or not current["eligible"]:
                return jsonify(error="This deck changed. Reopen its report card."), 409
            # Older ArcMind reports predate saved links. Resolve just this deck on demand.
            refresh = data.get("refresh") is True and not library.analysis_url(current)
            deck = reports.public(current, refresh=refresh, force=refresh, priority=True)
        else:
            deck = reports.public(current, refresh=data.get("refresh") is True,
                                  force=data.get("force") is True, priority=True)
        return jsonify(deck=deck)

    @bp.post("/paste")
    def paste():
        with write_lock:
            return imported(*imports.save(decklist.parse(request.json), lists.target(request.json.get("list"))))

    @bp.post("/moxfield/<operation>")
    @bp.post("/<int:deck_id>/sync", defaults={"operation": "deck"})
    def moxfield(operation, deck_id=None):
        data = request.json
        try:
            client = profile.ProfileProvider()
            with closing(client.session):
                if operation == "profile":
                    owner = profile.username(data.get("url"))
                    return jsonify(owner=owner, decks=profile.discover(client, owner))
                if operation != "deck":
                    raise ValueError("Unknown import action.")
                if deck_id is not None:
                    owner, public_id = None, imports.linked_deck(deck_id)["external_id"]
                elif "publicId" in data:
                    owner, public_id = profile.username(data.get("url")), data["publicId"]
                else:
                    owner, public_id = None, client.normalize_deck_identifier(data.get("url"))
                external = profile.fetch_deck(client, owner, public_id)
                plan = " ".join((external.description or "").split())
                with write_lock:
                    return imported(*imports.save(
                        external, None if deck_id is not None else lists.target(data.get("list")),
                        owner=owner, sync_id=deck_id,
                        modified=client.dates.get(public_id), strategy=next(iter(client.hubs), "")[:25],
                        plan=plan[:164] if not re.search(r"https?://", plan) else ""))
        except ExternalDeckRateLimitedError:
            return jsonify(error="Moxfield paused requests. Retry the same link later."), 429
        except ExternalDeckError:
            return jsonify(error="Moxfield could not load this public list. Check the link and try again."), 502

    @bp.post("/print")
    def print_cards():
        if request.is_json:
            data = request.json
        else:
            data = dict(request.form, ids=request.form.getlist("ids"))
        layout = data.get("layout")
        ids = data.get("ids")
        size = data.get("size", "letter")
        if layout not in ("report", "draw", "back", "roster") or size not in ("letter", "a4"):
            raise ValueError("Choose a report, draw cards, matching backs or a roster.")
        if not isinstance(ids, list) or not ids or any(not re.fullmatch(r"\d{1,15}", str(i)) for i in ids):
            raise ValueError("Choose one or more decks.")
        rows = {d["id"]: reports.public(d) for d in library.all_decks(g.provider)}
        if any(str(i) not in rows for i in ids):
            raise ValueError("A deck was removed. Reload the library before printing.")
        decks = [rows[str(i)] for i in ids]
        for deck in decks:
            deck.pop("notes", None)
        if layout == "roster":
            if begin_progress:
                begin_progress(data)
        else:
            template = data.get("template") if request.is_json else request.form.get("print_template")
            if not isinstance(template, str) or template not in printing.templates():
                raise ValueError("Choose an available Deckadence card print template.")
            if request.is_json:
                settings = MultiDict(dict(print_template=template,
                    pdf_cutting_guides="1" if data.get("guides") else "0",
                    print_card_backs="1" if data.get("backs") else "0",
                    silhouette_registration_marks="1" if data.get("cutter") else "0",
                    cutter_profile=str(data.get("cutter") or "")))
            else:
                settings = request.form.copy()
            for option in ("include_pack_label_cards", "no_wasted_space_enabled", "show_print_export_labels"):
                settings[option] = "0"
            if layout == "back":
                settings["print_card_backs"] = "0"
            set_overrides(settings, card_layout_only=True)
        pdf = printing.render(app.static_folder, decks, layout, size, compose, progress=update_progress)
        return respond(pdf, f"Commander-{layout}-{len(decks)}.pdf")

    app.register_blueprint(bp)
