"""An opt-in TLS listener dedicated to the paired camera. No general app proxy."""
from datetime import datetime, timedelta, timezone
from importlib import import_module
from importlib.machinery import PathFinder
from importlib.util import module_from_spec
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
import ssl
import sys
from threading import Thread

from werkzeug.wrappers import Response

BASE = "/card-catalogue/scanner/phone"
ASSETS = frozenset("/static/scanner/" + file for file in (
    "phone.js", "phone.css", "camera.js", "lens.js", "scanner.css"))
ASSETS |= frozenset(("/static/vendor/fontawesome/css/all.min.css",
                    "/static/vendor/fontawesome/webfonts/fa-solid-900.woff2",
                    "/static/vendor/fontawesome/webfonts/fa-solid-900.ttf",
                    "/static/vendor/fontawesome/webfonts/fa-regular-400.woff2",
                    "/static/vendor/fontawesome/webfonts/fa-regular-400.ttf"))
PATHS = ASSETS | {BASE, *(BASE + "/" + item for item in
                          ("join", "state", "preview", "capture", "search", "action", "leave"))}


def only_phone(app, host):
    def dispatch(environ, start_response):
        path = environ.get("PATH_INFO")
        if (environ.get("HTTP_HOST") != host or path not in PATHS or
                environ.get("wsgi.url_scheme") != "https"):
            return Response(status=404)(environ, start_response)
        return app(environ, start_response)
    return dispatch


def _tls_files(address):
    """Generate a dedicated identity once per PC address. Never save the CA signing key."""
    cert, key = os.getenv("DECKADENCE_PHONE_CERT"), os.getenv("DECKADENCE_PHONE_KEY")
    if cert or key:
        if not cert or not key:
            raise ValueError("Configure both the camera certificate and its private key.")
        return cert, key, None, ""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as enc
    from cryptography.hazmat.primitives.asymmetric import ec

    ip = ip_address(address)
    root = Path(os.getenv("LOCALAPPDATA", Path.home()/".local/share")) / "Deckadence"/"PhoneScanner"/str(ip)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    ca, leaf, secret = root/"camera.cer", root/"server.pem", root/"server.key"
    now = datetime.now(timezone.utc)
    if ca.exists() and leaf.exists() and secret.exists():
        previous = x509.load_der_x509_certificate(ca.read_bytes())
        if previous.not_valid_after_utc > now + timedelta(days=1):
            return str(leaf), str(secret), ca.read_bytes(), previous.fingerprint(hashes.SHA256()).hex(":").upper()

    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, f"Deckadence camera {ip}")])
    signing = ec.generate_private_key(ec.SECP256R1())
    private = ec.generate_private_key(ec.SECP256R1())

    def create(name, public, authority):
        usage = x509.KeyUsage(not authority, False, False, False, False, authority, authority, False, False)
        return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
                .public_key(public).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=180))
                .add_extension(x509.BasicConstraints(ca=authority,path_length=0 if authority else None),True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(public),False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing.public_key()),False)
                .add_extension(usage, True))

    anchor = (create(issuer, signing.public_key(), True)
              .add_extension(x509.NameConstraints([x509.IPAddress(ip_network(address+"/32"))], None), True)
              .sign(signing, hashes.SHA256()))
    identity = (create(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,address)]),private.public_key(),False)
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]),False)
                .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]),False)
                .sign(signing, hashes.SHA256()))
    with os.fdopen(os.open(secret, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb") as out:
        out.write(private.private_bytes(enc.Encoding.PEM,enc.PrivateFormat.PKCS8,enc.NoEncryption()))
    leaf.write_bytes(identity.public_bytes(enc.Encoding.PEM))
    ca.write_bytes(anchor.public_bytes(enc.Encoding.DER))
    return str(leaf), str(secret), ca.read_bytes(), anchor.fingerprint(hashes.SHA256()).hex(":").upper()


def _load_server():
    # The normal Windows launcher may use the base interpreter of this checkout.
    try:
        import_module("cheroot")
    except ModuleNotFoundError:
        from scanner.reader_runtime import _matching_site
        site = _matching_site()
        spec = PathFinder.find_spec("cheroot",[str(site)]) if site else None
        if not spec or not spec.loader:
            raise
        module = module_from_spec(spec)
        sys.modules["cheroot"] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop("cheroot",None)
            raise
    from cheroot import wsgi
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    return wsgi.Server, BuiltinSSLAdapter


class Listener:
    def __init__(self, app, address, port):
        server, adapter = _load_server()
        cert,key,self.anchor,self.fingerprint = _tls_files(address)
        self.host = f"{address}:{port}"
        self.server = server((address,port), only_phone(app,self.host),numthreads=5,
                             timeout=12, shutdown_timeout=3, accepted_queue_size=12)
        self.server.max_request_body_size = 8 * 1024 * 1024
        self.server.max_request_header_size = 16384
        self.server.ssl_adapter = adapter(cert,key)
        self.server.ssl_adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.server.prepare()
        Thread(target=self.server.serve,name="phone-camera",daemon=True).start()

    def close(self):
        self.server.stop()
