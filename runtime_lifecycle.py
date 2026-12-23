"""Lightweight launch coordination, before importing the application or its data."""
import argparse
import atexit
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser


APPLICATION_ID = "deckadence"
HEALTH_PATH = "/maintenance/lifecycle/health"


def installation_id(root):
    return hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode()).hexdigest()


def probe(url, timeout=0.5):
    try:
        request = Request(url + HEALTH_PATH, headers={"Cache-Control": "no-cache"})
        with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
            value = json.loads(response.read(8192))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def port_in_use(port):
    with socket.socket() as connection:
        connection.settimeout(0.5)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def open_browser(url):
    try:
        if webbrowser.open(url):
            return
    except Exception:
        pass
    print(f"Open {url} in your browser to use Deckadence.", flush=True)


class InstallationLock:
    """OS-owned lock; a crashed process releases it without deleting any data."""
    def __init__(self, root):
        self.path = Path(root) / ".deckadence-runtime.lock"
        self.file = None

    def acquire(self):
        handle = self.path.open("a+b")
        try:
            if not self.path.stat().st_size:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.file = handle
        return True

    def close(self):
        if self.file is not None:
            handle, self.file = self.file, None
            handle.close()


class Launch:
    def __init__(self, root, port, browser=True):
        self.root, self.port, self.browser = Path(root), port, browser
        self.url = f"http://127.0.0.1:{port}"
        self.installation = installation_id(root)
        self.lock = InstallationLock(root)

    def reuse(self, health):
        if health and health.get("application") == APPLICATION_ID:
            if health.get("installation") != self.installation:
                raise RuntimeError(f"Another Deckadence installation is using port {self.port}. Close it or choose another port.")
            if health.get("state") == "running":
                print(f"Deckadence is already running at {self.url}", flush=True)
                if self.browser:
                    open_browser(self.url)
                return True
        return False

    def acquire(self, timeout=60, candidate=False):
        deadline = time.monotonic() + timeout
        while True:
            health = probe(self.url)
            if not candidate and self.reuse(health):
                return False
            if self.lock.acquire():
                # Recheck after locking, before migrations or other startup writes.
                if port_in_use(self.port):
                    self.lock.close()
                    if not candidate and self.reuse(probe(self.url)):
                        return False
                    raise RuntimeError(f"Port {self.port} is already in use. Close that application or launch Deckadence with --port <number>.")
                atexit.register(self.lock.close)
                return True
            if time.monotonic() >= deadline:
                raise RuntimeError("This Deckadence installation is still starting or stopping, or is running on another port. Wait and try again.")
            time.sleep(0.2)

    def open_when_ready(self, run_id, *, timeout=60):
        if not self.browser:
            return
        def wait():
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                health = probe(self.url)
                if (health and health.get("application") == APPLICATION_ID
                        and health.get("installation") == self.installation
                        and health.get("run_id") == run_id and health.get("state") == "running"):
                    open_browser(self.url)
                    return
                time.sleep(0.1)
            print(f"Deckadence has not confirmed readiness. Check the console, then open {self.url}.", flush=True)
        threading.Thread(target=wait, name="startup-browser", daemon=True).start()


def prepare_launch():
    # update_system.guard_startup() must run before this function.
    from paths import RUNTIME_BASE_DIR
    from settings import APP_SERVER_PORT, APP_VERSION
    from update_system import resolve_server_port
    parser = argparse.ArgumentParser(description="Start Deckadence and open its browser interface.")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--version", action="version", version=APP_VERSION)
    parser.add_argument("--check-scanner", action="store_true", help="Verify the bundled scanner offline and exit.")
    args = parser.parse_args()
    if args.check_scanner:
        from scanner.check import check_scanner
        check_scanner()
        raise SystemExit(0)
    if args.port is not None:
        if not 1 <= args.port <= 65535:
            parser.error("Choose a port from 1 to 65535.")
        os.environ["DECKADENCE_SERVER_PORT"] = str(args.port)
    candidate = bool(os.environ.get("DECKADENCE_UPDATE_TOKEN"))
    browser = not (args.no_browser or candidate or os.environ.get("DECKADENCE_NO_BROWSER", "").lower() in {"1", "true", "yes", "on"})
    launch = Launch(RUNTIME_BASE_DIR, resolve_server_port(RUNTIME_BASE_DIR, APP_SERVER_PORT), browser)
    debug = (not getattr(sys, "frozen", False)
             and os.environ.get("DECKADENCE_FLASK_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}
             and os.environ.get("DECKADENCE_USE_WAITRESS", "").strip().lower() not in {"1", "true", "yes", "on"})
    # The explicit debug reloader owns two processes. Its console owns shutdown.
    if debug:
        launch.browser = False
        return launch
    try:
        if not launch.acquire(candidate=candidate):
            raise SystemExit(0)
    except (OSError, RuntimeError) as error:
        raise SystemExit(f"Deckadence could not start: {error}") from None
    print(f"Starting Deckadence {APP_VERSION}. Preparing your library…", flush=True)
    return launch
