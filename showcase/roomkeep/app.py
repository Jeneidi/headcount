"""Roomkeep server: serves the page, seals lists of hashes, checks seals.

Nothing submitted is stored or logged. A seal can be checked later because it
is an HMAC that only the holder of APP_SECRET can produce.
"""

import hashlib
import hmac
import json
import mimetypes
import os
import re
from datetime import datetime, timezone

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.serving import WSGIRequestHandler

MAX_BODY_BYTES = 65_536
MAX_HASHES = 200
SOCKET_TIMEOUT_SECONDS = 30

HEX_64 = re.compile(r"[0-9a-f]{64}")
UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def load_secret():
    secret = os.environ.get("APP_SECRET", "")
    if not secret:
        raise SystemExit("APP_SECRET is not set. Set it to a long random value and start again.")
    # surrogateescape restores the original bytes if the value is not valid UTF-8.
    return secret.encode("utf-8", "surrogateescape")


SECRET_KEY_BYTES = load_secret()

# Do not depend on the host's MIME registry: with nosniff, a wrong type
# would stop the browser from running the script or applying the styles.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

app = Flask(__name__)


class Rejected(Exception):
    """A request refused with a fixed message that never echoes the input."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@app.after_request
def add_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        response.headers[name] = value
    return response


@app.errorhandler(Rejected)
def handle_rejected(error):
    return jsonify(error=error.reason), error.status


@app.errorhandler(400)
def handle_bad_request(_error):
    return jsonify(error="bad request"), 400


@app.errorhandler(413)
def handle_too_large(_error):
    return jsonify(error="body too large"), 413


def read_body():
    """Read the body, never holding more than one byte over the limit."""
    declared = request.content_length
    if declared is not None and declared > MAX_BODY_BYTES:
        raise Rejected(413, "body too large")

    # Chunked bodies declare no length, so count what actually arrives.
    body = bytearray()
    try:
        while len(body) <= MAX_BODY_BYTES:
            chunk = request.stream.read(MAX_BODY_BYTES + 1 - len(body))
            if not chunk:
                break
            body += chunk
    except OSError:
        # Broken chunk framing, a timeout or a dropped connection.
        raise Rejected(400, "could not read body") from None

    if len(body) > MAX_BODY_BYTES:
        raise Rejected(413, "body too large")
    return bytes(body)


def read_json_object():
    body = read_body()
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        # ValueError covers bad UTF-8, bad JSON and absurdly long integers.
        raise Rejected(400, "body must be valid JSON") from None
    if not isinstance(data, dict):
        raise Rejected(400, "body must be a JSON object")
    return data


def is_hex_64(value):
    return isinstance(value, str) and HEX_64.fullmatch(value) is not None


def get_hashes(data):
    hashes = data.get("hashes")
    if not isinstance(hashes, list):
        raise Rejected(400, "hashes must be a list")
    if not 1 <= len(hashes) <= MAX_HASHES:
        raise Rejected(400, f"hashes must hold 1 to {MAX_HASHES} items")
    if not all(is_hex_64(item) for item in hashes):
        raise Rejected(400, "each hash must be 64 lowercase hex characters")
    return hashes


def get_sealed_at(data):
    sealed_at = data.get("sealed_at")
    if not isinstance(sealed_at, str) or UTC_TIME.fullmatch(sealed_at) is None:
        raise Rejected(400, "sealed_at must look like 2026-01-31T09:15:00Z")
    try:
        datetime.strptime(sealed_at, TIME_FORMAT)
    except ValueError:
        raise Rejected(400, "sealed_at is not a real date and time") from None
    return sealed_at


def get_seal(data):
    seal = data.get("seal")
    if not is_hex_64(seal):
        raise Rejected(400, "seal must be 64 lowercase hex characters")
    return seal


def compute_root(hashes):
    return hashlib.sha256("\n".join(hashes).encode("utf-8")).hexdigest()


def compute_seal(sealed_at, root):
    message = f"{sealed_at}\n{root}".encode("utf-8")
    return hmac.new(SECRET_KEY_BYTES, message, hashlib.sha256).hexdigest()


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.post("/api/seal")
def seal_hashes():
    hashes = get_hashes(read_json_object())
    sealed_at = datetime.now(timezone.utc).strftime(TIME_FORMAT)
    root = compute_root(hashes)
    return jsonify(sealed_at=sealed_at, root=root, seal=compute_seal(sealed_at, root))


@app.post("/api/verify")
def verify_seal():
    data = read_json_object()
    hashes = get_hashes(data)
    sealed_at = get_sealed_at(data)
    seal = get_seal(data)
    expected = compute_seal(sealed_at, compute_root(hashes))
    return jsonify(valid=hmac.compare_digest(expected, seal))


class TimeoutRequestHandler(WSGIRequestHandler):
    """Drops connections that stall, so they cannot hold threads forever."""

    timeout = SOCKET_TIMEOUT_SECONDS


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        threaded=True,
        request_handler=TimeoutRequestHandler,
    )
