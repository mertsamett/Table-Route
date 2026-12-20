"""HTTP boundaries, request correlation, validation, and local database plumbing."""
import hmac
import json
import logging
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException


class Problem(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_base(name, private=True):
    app = Flask(name)
    app.config.update(MAX_CONTENT_LENGTH=32_768)
    token = os.environ.get("SERVICE_TOKEN", "")
    if len(token) < 24:
        raise RuntimeError("SERVICE_TOKEN must contain at least 24 characters. Use run_local.py.")

    @app.before_request
    def before():
        if (name, request.path) in {("gateway", "/api/admin/catalog"), ("restaurant", "/catalog"),
                                     ("gateway", "/api/platform"), ("order", "/platform"), ("restaurant", "/directory")}:
            request.max_content_length = 450000
        supplied = request.headers.get("X-Request-ID", "")
        g.request_id = supplied if re.fullmatch(r"[A-Za-z0-9-]{1,64}", supplied) else uuid.uuid4().hex
        g.started = time.monotonic()
        if private and request.path != "/health":
            if not hmac.compare_digest(request.headers.get("X-Service-Token", ""), token):
                raise Problem(401, "unauthorized", "A valid service credential is required.")

    @app.after_request
    def after(response):
        response.headers["X-Request-ID"] = g.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Only public gateway files can be reused. API responses may contain orders.
        response.headers["Cache-Control"] = (
            "public, max-age=86400" if response.status_code in (200, 304) and (
                request.endpoint == "photo" or
                request.endpoint == "asset" and request.path.endswith((".webp", ".ttf", ".svg"))
            ) else "no-store"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        logging.getLogger(name).info(json.dumps({
            "service": name, "request_id": g.request_id, "method": request.method,
            "path": request.path, "status": response.status_code,
            "duration_ms": round((time.monotonic() - g.started) * 1000, 1),
        }))
        return response

    @app.errorhandler(Problem)
    def problem(error):
        return jsonify(error={"code": error.code, "message": error.message}, request_id=g.request_id), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return problem(Problem(error.code, "http_error", error.description))

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.exception("Unexpected error; request_id=%s", g.request_id)
        return problem(Problem(500, "internal_error", "An unexpected error occurred. Please retry."))

    @app.get("/health")
    def health():
        if "DB_PATH" in app.config:
            with database(app) as db:
                db.execute("SELECT 1").fetchone()
        return jsonify(service=name, status="ok", time=now())

    return app


def init_db(app, service, schema):
    directory = Path(os.environ.get("DATA_DIR", f"runtime/{service}"))
    directory.mkdir(parents=True, exist_ok=True)
    app.config["DB_PATH"] = str(directory / f"{service}.sqlite3")
    with database(app) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(schema)


@contextmanager
def database(app):
    connection = sqlite3.connect(app.config["DB_PATH"], timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def body():
    value = request.get_json()
    if not isinstance(value, dict):
        raise Problem(400, "invalid_body", "The JSON body must be an object.")
    return value


def text_field(value, label, minimum=1, maximum=120):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise Problem(400, "invalid_input", f"{label} must be {minimum}-{maximum} characters.")
    return value.strip()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise Problem(400, "invalid_id", "Invalid identifier.")
    return value


def restaurant_scope():
    """Only the authenticated gateway sets this header on private management requests."""
    scope = request.headers.get("X-Managed-Restaurant")
    if not scope:
        raise Problem(403, "restaurant_required", "Restaurant access is required.")
    return identifier(scope)


def call(service, method, path, payload=None, extra_headers=None, timeout=None):
    """Bounded synchronous JSON call; never accesses another service's database."""
    defaults = {"restaurant": 5101, "order": 5102, "delivery": 5103}
    base = os.environ.get(f"{service.upper()}_URL", f"http://127.0.0.1:{defaults[service]}").rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    headers = {"X-Service-Token": os.environ["SERVICE_TOKEN"], "X-Request-ID": g.request_id}
    headers.update(extra_headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = Request(base + path, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=timeout or float(os.environ.get("HTTP_TIMEOUT", "3"))) as response:
            return json.load(response), response.status
    except HTTPError as error:
        try:
            detail = json.load(error)["error"]
            code, message = detail["code"], detail["message"]
        except (ValueError, KeyError, TypeError):
            code, message = "upstream_error", f"{service.title()} service rejected the request."
        raise Problem(error.code, code, message) from error
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise Problem(503, "service_unavailable", f"{service.title()} service is unavailable. Please retry.") from error
