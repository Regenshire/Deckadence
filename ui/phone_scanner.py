"""Short lived paired camera sessions. Only the local catalogue owns the batch."""
from base64 import b64encode
from collections import OrderedDict, deque
from hmac import compare_digest
from ipaddress import ip_address, ip_network
import re
import secrets
from threading import Lock, RLock, Thread, Timer
from time import monotonic, sleep

from flask import Blueprint, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from ui import catalogue_scanner as reader
from ui.lifecycle import local_request
from ui.mobile_tls import BASE, Listener

MAX_PHOTO = 8 * 1024 * 1024
PRIVATE = tuple(map(ip_network, ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")))
PIN_LIFE = 600
IDLE = 120


def on_network(address):
    try:
        return any(ip_address(address) in network for network in PRIVATE)
    except ValueError:
        return False


def data_url(data, mime="jpeg"):
    return f"data:image/{mime};base64,"+b64encode(data).decode("ascii")


def token():
    return secrets.token_urlsafe(32)


def authenticated(secret):
    value = request.headers.get("X-Scan-Key","")
    return bool(secret and value.isascii() and compare_digest(value,secret))


class Link:
    def __init__(self, origin, listener):
        self.owner = token()
        self.origin = origin
        self.listener = listener
        self.pin = f"{secrets.randbelow(100000000):08d}"
        self.attempts = 0
        self.peer = self.address = ""
        self.started = self.host_seen = self.phone_seen = monotonic()
        self.pending = deque()
        self.receipts = OrderedDict()
        self.busy = Lock()
        self.latest = {}
        self.last_printing = None
        self.last_search = 0
        self.selections = {}
        self.left = False
        self.seq = self.version = 0
        self.preview = None
        self.preview_time = self.last_attempt = 0

    def expired(self):
        now = monotonic()
        return (now-self.host_seen > IDLE or now-self.started > 6*3600 or
                (now-self.phone_seen > IDLE if self.peer else now-self.started > PIN_LIFE))

    def enqueue(self, item):
        self.seq += 1
        self.pending.append(dict(item, seq=self.seq))
        return self.seq


class Hub:
    def __init__(self):
        self.lock = RLock()
        self.link = None
        self.cleanup_version = 0
        self.retiring = None

    def finish_close(self, listener):
        with self.lock:
            if listener is not None and self.retiring is listener:
                self.retiring = None
                listener.close()

    def clear(self, *, notify=False):
        # All session data becomes inaccessible immediately. Give a paired
        # HTTPS phone a chance to see 410 and stop its camera before unbinding.
        self.finish_close(self.retiring)
        old, self.link = self.link, None
        if old:
            old.pending.clear()
            old.preview = None
            old.latest.clear()
            old.selections.clear()
            old.receipts.clear()
            if old.listener and notify and old.peer:
                self.retiring = old.listener
                timer = Timer(3, self.finish_close, args=(old.listener,))
                timer.daemon = True
                timer.start()
            elif old.listener:
                old.listener.close()

    def sweep(self, link):
        while True:
            sleep(5)
            with self.lock:
                if self.link is not link:
                    return
                if link.expired():
                    self.clear()
                    return

    def current(self, owner=False):
        link = self.link
        if not link or link.expired():
            abort(410)
        if owner:
            if not local_request() or not authenticated(link.owner):
                abort(403)
            link.host_seen = monotonic()
        else:
            if (request.host_url.rstrip("/") != link.origin or request.remote_addr != link.address
                    or not authenticated(link.peer)):
                abort(403)
            link.phone_seen = monotonic()
        return link


def register_phone(app, services):
    bp = Blueprint("phone_scanner", __name__, url_prefix=BASE)
    hub = app.extensions["phone_scanner"] = Hub()

    @bp.before_request
    def private_network():
        if not local_request() and not on_network(request.remote_addr):
            abort(403)
        if request.method == "POST":
            if (request.origin != request.host_url.rstrip("/") or
                    request.headers.get("Sec-Fetch-Site","same-origin") != "same-origin"):
                abort(403)
            request.max_content_length = {"phone_scanner.capture":MAX_PHOTO,
                                          "phone_scanner.poll":48000,
                                          "phone_scanner.preview":160000}.get(request.endpoint,8192)
            if request.endpoint not in ("phone_scanner.capture","phone_scanner.preview"):
                if not isinstance(request.get_json(silent=True),dict):
                    abort(400)

    @bp.after_request
    def private(response):
        response.headers.update({"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
            "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
            "Cross-Origin-Resource-Policy":"same-origin","Permissions-Policy":"camera=(self), microphone=()",
            "Content-Security-Policy":"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                "img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'"})
        return response

    @bp.errorhandler(HTTPException)
    def error(exc):
        return jsonify(message={403:"Check the pairing code and connection.",
            409:"Scanner busy. Wait for the desktop.",410:"Pairing ended. Reconnect on the desktop.",
            413:"Image too large. Try a lower resolution.",429:"Waiting for the desktop to catch up."}
            .get(exc.code,"Could not process this camera request.")), exc.code

    @bp.get("")
    def phone():
        with hub.lock:
            link = hub.link
            upgrade = (link.origin+BASE if link and link.listener and not link.expired()
                       and not request.is_secure else "")
        return render_template("scanner_phone.html", live_url=upgrade)

    @bp.post("/open")
    def open_camera():
        if not local_request():
            abort(403)
        body = request.get_json(silent=True) or {}
        address = services["get_preferred_local_ip"]()
        if not on_network(address):
            return jsonify(message="Connect this computer to your private Wi-Fi or Ethernet network."), 409
        http = f"http://{address}:{request.environ['SERVER_PORT']}"
        qr = services["build_qr_code_png_bytes"].__wrapped__ if hasattr(
            services["build_qr_code_png_bytes"],"__wrapped__") else services["build_qr_code_png_bytes"]
        with hub.lock:
            if hub.link:
                if not hub.link.expired() and not authenticated(hub.link.owner):
                    return jsonify(message="Another catalogue tab is pairing a phone. Disconnect it first."),409
                if hub.link.pending or hub.link.busy.locked():
                    if not hub.link.expired():
                        abort(409)
                hub.clear()
            hub.finish_close(hub.retiring)
            listener = None
            if body.get("live") is True:
                try:
                    listener = Listener(app,address,int(request.environ["SERVER_PORT"])+1)
                except (OSError,ImportError,ValueError,RuntimeError):
                    app.logger.exception("Could not start the phone HTTPS listener")
                    return jsonify(message="Live camera could not start. Check TLS dependencies and port availability, or use photos."),503
            origin = "https://"+listener.host if listener else http
            link = hub.link = Link(origin,listener)
            Thread(target=hub.sweep,args=(link,),daemon=True,name="camera-expiry").start()
            trust = http+BASE+"/camera.cer"
            return jsonify(key=link.owner,code=link.pin,url=origin+BASE,live=bool(listener),
                qr=data_url(qr(origin+BASE+"#"+link.pin),"png"),
                trust=dict(url=trust,qr=data_url(qr(trust),"png"),fingerprint=listener.fingerprint)
                if listener and listener.anchor else None)

    @bp.get("/camera.cer")
    def trust():
        with hub.lock:
            link = hub.link
            if not link or link.expired() or not link.listener or not link.listener.anchor:
                abort(404)
            return Response(link.listener.anchor,mimetype="application/x-x509-ca-cert",
                            headers={"Content-Disposition":"attachment; filename=Deckadence-camera.cer"})

    @bp.post("/join")
    def join():
        with hub.lock:
            link = hub.link
            if not link or link.expired():
                abort(410)
            if link.peer or link.left:
                abort(409)
            if request.host_url.rstrip("/") != link.origin or not on_network(request.remote_addr):
                abort(403)
            code = str((request.get_json(silent=True) or {}).get("code",""))
            if link.attempts >= 8:
                return jsonify(message="Too many attempts. Request a new code on the computer."),429
            if not code.isascii() or not compare_digest(link.pin,code):
                link.attempts += 1
                abort(403)
            link.pin = ""
            link.address = request.remote_addr
            link.peer, link.phone_seen = token(), monotonic()
            return jsonify(key=link.peer,live=bool(link.listener))

    @bp.post("/poll")
    def poll():
        with hub.lock:
            link = hub.current(owner=True)
            body = request.get_json()
            ack = body.get("ack")
            if link.pending and ack == link.pending[0]["seq"]:
                link.pending.popleft()
            latest = body.get("latest",{})
            if not isinstance(latest,dict):
                abort(400)
            if link.latest.get("seq") != latest.get("seq"):
                link.selections.clear()
            link.latest = latest
            event = None
            if link.pending:
                event = {k:v for k,v in link.pending[0].items() if k!="jpeg"}
            preview = None
            if link.preview and monotonic()-link.preview_time < 4:
                if body.get("version") != link.version:
                    preview = data_url(link.preview)
            else:
                link.preview = None
            return jsonify(linked=bool(link.peer),left=link.left,event=event,version=link.version,preview=preview,
                streaming=bool(link.preview),busy=link.busy.locked(),active=monotonic()-link.phone_seen<6)

    @bp.post("/image")
    def image():
        with hub.lock:
            link = hub.current(owner=True)
            if not link.pending or request.get_json().get("seq")!=link.pending[0]["seq"]:
                abort(409)
            return Response(link.pending[0]["jpeg"],mimetype="image/jpeg")

    @bp.post("/state")
    def state():
        with hub.lock:
            link = hub.current()
            return jsonify(latest=link.latest,live=bool(link.listener),waiting=bool(link.pending),
                           online=monotonic()-link.host_seen<8)

    @bp.post("/preview")
    def preview():
        with hub.lock:
            link = hub.current()
            if not link.listener or not request.is_secure:
                abort(403)
            if monotonic()-link.preview_time < .18:
                abort(429)
        if request.mimetype!="image/jpeg":
            abort(415)
        raw = request.get_data()
        if not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
            abort(400)
        with hub.lock:
            if hub.current() is not link:
                abort(410)
            link.preview = raw
            link.version += 1
            link.preview_time = monotonic()
        return "",204

    @bp.post("/capture")
    def capture():
        nonce = request.headers.get("X-Capture-ID","")
        if not re.fullmatch(r"[a-f0-9]{32}",nonce):
            abort(400)
        with hub.lock:
            link = hub.current()
            if nonce in link.receipts:
                return jsonify(link.receipts[nonce])
            if link.latest.get("paused",True) or monotonic()-link.host_seen > 10:
                abort(409)
            if (len(link.pending)>=6 or monotonic()-link.last_attempt<.22 or
                    sum(len(i.get("jpeg",b"")) for i in link.pending)>24*1024**2):
                abort(429)
            if not link.busy.acquire(False):
                abort(409)
            link.last_attempt = monotonic()
        try:
            photo = reader.decode()
            automatic = request.headers.get("X-Auto")=="1"
            # Retain just the validated JPEG until desktop acknowledgement.
            # Both cameras use the same native pocket crops and local reader.
            if request.headers.get("X-Binder")=="1":
                with hub.lock:
                    if hub.current() is not link:
                        abort(410)
                    if nonce in link.receipts:
                        return jsonify(link.receipts[nonce])
                    if link.latest.get("reading") or link.pending:
                        abort(409)
                    seq = link.enqueue(dict(kind="page", auto=automatic, jpeg=request.get_data()))
                    link.last_printing = None
                    receipt = dict(seq=seq, page=True)
                    link.receipts[nonce] = receipt
                    if len(link.receipts)>128:
                        link.receipts.popitem(last=False)
                    return jsonify(receipt)
            try:
                result = reader.classify(photo,compare_art=False)
            except ImportError:
                if automatic:
                    abort(503)
                result = dict(status="unavailable",cards=[])
            card = (result["cards"][0] if result["cards"] and result["status"]
                    not in ("unknown","unresolved","unavailable") else {})
            retry_printing = automatic and result.get("evidence") == "title_only"
            name = "" if retry_printing else card.get("name", "")
            printing = card.get("printingId") or card.get("uid")
            with hub.lock:
                if hub.current() is not link:
                    abort(410)
                duplicate = (automatic and printing and request.headers.get("X-Held") == "1"
                             and link.last_printing == printing)
                seq = None
                if not automatic or (name and not duplicate):
                    seq = link.enqueue(dict(kind="card",jpeg=request.get_data(),result=result))
                if name:
                    link.last_printing = printing
                receipt = dict(seq=seq,name=name,duplicate=bool(duplicate),unavailable=result["status"]=="unavailable")
                if retry_printing:
                    receipt["retryPrinting"] = True
                if result.get("evidence") == "empty":
                    receipt["empty"] = True
                link.receipts[nonce] = receipt
                if len(link.receipts)>128:
                    link.receipts.popitem(last=False)
                return jsonify(receipt)
        finally:
            link.busy.release()

    @bp.post("/search")
    def search():
        with hub.lock:
            link = hub.current()
            body = request.get_json()
            query = body.get("q")
            if not isinstance(query,str) or len(query.strip())<2 or len(query)>100:
                abort(400)
            if not body.get("seq") or body["seq"]!=link.latest.get("seq"):
                abort(409)
            if monotonic()-link.last_search<.18:
                abort(429)
            link.last_search = monotonic()
        cards = reader.search_cards(query).get_json()
        with hub.lock:
            if hub.current() is not link or body["seq"]!=link.latest.get("seq"):
                abort(409)
            link.selections = {card["uid"]:card for card in cards}
            return jsonify([{k:c[k] for k in ("uid","name","code","no","set")} for c in cards])

    @bp.post("/action")
    def action():
        with hub.lock:
            link = hub.current()
            body = request.get_json()
            seq = body.get("seq")
            if (link.pending or link.busy.locked() or link.latest.get("paused", True)
                    or link.latest.get("reading")):
                abort(409)
            kind,finish = body.get("kind"),body.get("finish")
            if kind=="mode":
                binder = body.get("binder")
                if type(binder) is not bool:
                    abort(400)
                link.enqueue(dict(kind=kind, binder=binder))
                return "",204
            if kind=="unique" and type(body.get("one")) is bool:
                link.enqueue(dict(kind=kind, one=body["one"]))
                return "",204
            if not seq or seq!=link.latest.get("seq"):
                abort(409)
            slot = body.get("slot")
            if link.latest.get("page") and kind!="undo":
                if type(slot) is not int or not any(
                        p["slot"]==slot for p in link.latest["page"]["pockets"]):
                    abort(409)
                if kind=="include" and type(body.get("include")) is bool:
                    link.enqueue(dict(kind=kind,target=seq,slot=slot,include=body["include"]))
                    return "",204
            if kind=="replace":
                uid = body.get("uid")
                if not isinstance(uid,str) or uid not in link.selections:
                    abort(400)
                item = dict(kind=kind,target=seq,card=link.selections[uid])
                if link.latest.get("page"):
                    item["slot"] = slot
                link.enqueue(item)
                if "slot" not in item:
                    link.last_printing = item["card"].get("printingId") or uid
                link.selections.clear()
            elif kind=="undo" or (kind=="finish" and finish in ("Regular","Foil","Etched")):
                item = dict(kind=kind,target=seq,finish=finish)
                if link.latest.get("page"):
                    item["slot"] = slot
                link.enqueue(item)
                if kind == "undo":
                    link.last_printing = None
            else:
                abort(400)
        return "",204

    @bp.post("/leave")
    def leave():
        with hub.lock:
            link = hub.current()
            link.peer = ""
            link.left = True
            link.preview = None
            link.started = monotonic()-PIN_LIFE+20
            link.pin = token()
        return "",204

    @bp.post("/close")
    def close():
        with hub.lock:
            hub.current(owner=True)
            hub.clear(notify=True)
        return "",204

    app.register_blueprint(bp)
