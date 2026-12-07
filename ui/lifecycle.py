"""Local Power Off and a streaming-aware request barrier shared with updates."""
import hmac
import ipaddress
import secrets
import threading
import time
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request
from werkzeug.wsgi import ClosingIterator
from werkzeug.wrappers import Response

import update_system as updates
from runtime_lifecycle import APPLICATION_ID, installation_id


def local_request():
    try:
        peer = ipaddress.ip_address(request.remote_addr or "").is_loopback
        host = urlsplit(request.host_url).hostname in {"localhost", "127.0.0.1", "::1"}
    except ValueError:
        return False
    origin = request.headers.get("Origin")
    return (peer and host and (not origin or origin.rstrip("/") == request.host_url.rstrip("/"))
            and request.headers.get("Sec-Fetch-Site") != "cross-site")


class RequestBarrier:
    def __init__(self, application, manager):
        self.application, self.manager = application, manager

    def __call__(self, environ, start_response):
        manager = self.manager
        path = environ.get("PATH_INFO", "")
        # Lifecycle handlers validate requests themselves. Update endpoints need
        # to remain accessible to the private candidate-startup handshake.
        if path.startswith(("/maintenance/lifecycle/", "/maintenance/updates/")):
            return self.application(environ, start_response)
        with manager.condition:
            if manager.lifecycle_state != "running":
                response = Response('{"ok":false,"message":"Deckadence is powering off. Wait or use the launcher to start again."}',
                                    status=503, content_type="application/json", headers={"Cache-Control": "no-store"})
                return response(environ, start_response)
            if manager.installing or (manager.packaged and updates.startup_pending(manager.root)):
                response = Response('{"ok":false,"message":"Deckadence is installing an update. This page will reconnect shortly."}',
                                    status=503, content_type="application/json", headers={"Cache-Control": "no-store"})
                return response(environ, start_response)
            manager.active_requests += 1
        finished = False
        def finish():
            nonlocal finished
            with manager.condition:
                if not finished:
                    finished = True
                    manager.active_requests -= 1
                    manager.condition.notify_all()
        try:
            return ClosingIterator(self.application(environ, start_response), finish)
        except BaseException:
            finish()
            raise


class Lifecycle:
    def __init__(self, app, manager, *, drain_timeout=60):
        self.app, self.manager = app, manager
        self.token = secrets.token_urlsafe(32)
        self.run_id = secrets.token_hex(16)
        self.installation = installation_id(manager.root)
        self.drain_timeout = drain_timeout
        self.stop_server = None
        self.worker = None
        self.message = "Deckadence is running."
        self.cleanup_started = False

    def health(self):
        with self.manager.condition:
            state = self.manager.lifecycle_state
            if state == "running" and (self.manager.installing or updates.startup_pending(self.manager.root)):
                state = "updating"
            return dict(application=APPLICATION_ID, installation=self.installation, run_id=self.run_id,
                        version=self.manager.version, state=state, message=self.message,
                        can_power_off=self.stop_server is not None)

    def request_stop(self):
        manager = self.manager
        with manager.condition:
            if manager.lifecycle_state != "running":
                return
            if self.stop_server is None:
                raise RuntimeError("Stop this development server from its console. Power Off is available with Deckadence's normal launcher.")
            if (manager.installing or manager.state["state"] in {"checking", "downloading", "verifying", "installing"}
                    or manager.plugin_updates.get("state") in {"waiting", "checking", "updating"}
                    or updates.startup_pending(manager.root)):
                raise ValueError("An update is active or needs recovery. Let it finish before powering off.")
            if manager.activity_check():
                raise ValueError("Work is still running. Finish or cancel exports, downloads, price refreshes, card refreshes, AI, upscaling, or backup jobs before powering off.")
            manager.lifecycle_state = "stopping"
            self.message = "Powering off. Waiting for current requests to finish…"
            self.worker = threading.Thread(target=self._shutdown, name="deckadence-power-off", daemon=False)
            try:
                self.worker.start()
            except Exception:
                manager.lifecycle_state = "running"
                self.message = "Could not start Power Off. Deckadence is still running."
                raise

    def _shutdown(self):
        # The Power Off response is not in the ordinary request count.
        time.sleep(0.3)
        manager = self.manager
        try:
            with manager.condition:
                if not manager.condition.wait_for(lambda: manager.active_requests == 0, timeout=self.drain_timeout):
                    raise ValueError("Power Off was cancelled because requests are still running. Let them finish and try again.")
                if manager.activity_check():
                    raise ValueError("Power Off was cancelled because a background job started. Finish or cancel it and try again.")
                self.cleanup_started = True
                self.message = "Powering off. Closing background services…"
            self.stop_server()
            with manager.condition:
                manager.lifecycle_state = "stopped"
                self.message = "Deckadence has stopped. Use the launcher to start again."
        except Exception as error:
            self.app.logger.exception("Power Off failed")
            with manager.condition:
                # Never reopen admission after cleanup may have closed a service.
                if not self.cleanup_started:
                    manager.lifecycle_state = "running"
                self.message = str(error)


def register_lifecycle_routes(app, manager):
    lifecycle = Lifecycle(app, manager)
    app.extensions["lifecycle"] = lifecycle
    blueprint = Blueprint("application_lifecycle", __name__, url_prefix="/maintenance/lifecycle")

    @blueprint.get("/health")
    def health():
        return jsonify(ok=True, **lifecycle.health())

    @blueprint.post("/power-off")
    def power_off():
        if not local_request():
            return jsonify(ok=False, message="Use Deckadence on this computer to power off."), 403
        if not hmac.compare_digest(request.headers.get("X-Deckadence-Power-Token", "").encode("utf-8"), lifecycle.token.encode("utf-8")):
            return jsonify(ok=False, message="Reload this page before powering off."), 403
        try:
            lifecycle.request_stop()
        except ValueError as error:
            return jsonify(ok=False, message=str(error)), 409
        except RuntimeError as error:
            return jsonify(ok=False, message=str(error)), 503
        return jsonify(ok=True, state="stopping"), 202

    @app.context_processor
    def power_controls():
        return {"global_power_token": lifecycle.token if local_request() else "",
                "global_power_supported": lifecycle.stop_server is not None,
                "global_power_run_id": lifecycle.run_id}

    @app.after_request
    def prevent_stale_controls(response):
        if request.path.startswith("/maintenance/lifecycle/") or response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    app.register_blueprint(blueprint)
    return lifecycle


class ServerOwner:
    """One idempotent cleanup path for Power Off, updates, and console exit."""
    def __init__(self, app, server, socket_map, callbacks):
        self.app, self.server, self.socket_map = app, server, socket_map
        self.callbacks = callbacks
        self.lock = threading.RLock()
        self.closed = False
        self.errors = []

    def close(self):
        from waitress import wasyncore
        with self.lock:
            if self.closed:
                return
            self.closed = True
            manager = self.app.extensions["lifecycle"].manager
            with manager.condition:
                manager.lifecycle_state = "stopping"
            try:
                for name, callback in self.callbacks:
                    try:
                        callback()
                    except Exception as error:
                        self.errors.append(f"{name}: {error}")
                        self.app.logger.exception("Could not close %s", name)
                self.server.task_dispatcher.shutdown(timeout=10)
            finally:
                wasyncore.close_all(map=self.socket_map)
                with manager.condition:
                    manager.lifecycle_state = "stopped"

    def stop_for_update(self):
        # Preserve the updater's existing handshake and delayed response. This
        # path creates no ordinary shutdown transaction or update receipts.
        def stop():
            time.sleep(0.5)
            self.close()
        threading.Thread(target=stop, name="update-shutdown", daemon=False).start()
