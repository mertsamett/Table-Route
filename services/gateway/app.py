"""Same-origin web UI and a fixed API routing boundary; no domain database."""
from pathlib import Path
import base64
import os
import re
import time
from urllib.parse import urlsplit
from flask import g, jsonify, render_template, request, send_from_directory
from common.platform import Problem, body, call, create_base, identifier

WEB = Path(__file__).parent / "web"
# Windows MIME registrations for these assets vary between installations.
MEDIA_TYPES = {".webp": "image/webp", ".ttf": "font/ttf"}


def create_app():
    app = create_base("gateway", private=False)

    cookie = "tr_session"
    app.template_folder = str(WEB)

    def auth_headers():
        token = request.cookies.get(cookie, "")
        return {"X-Session": token if re.fullmatch(r"[a-zA-Z0-9_-]{43}", token) else ""}

    def account(optional=False):
        if not auth_headers()["X-Session"]:
            return None
        try:
            result, _ = call("order", "GET", "/auth/me", extra_headers=auth_headers())
            return result["user"]
        except Problem as error:
            # Public catalogue pages must stay available while Order is down.
            if error.status == 401 or (optional and error.status == 503):
                return None
            raise

    @app.before_request
    def protect():
        if request.method in ("POST", "PATCH", "PUT", "DELETE"):
            origin = request.headers.get("Origin")
            if (origin and urlsplit(origin).netloc.lower() != request.host.lower()) or request.headers.get("Sec-Fetch-Site") == "cross-site":
                raise Problem(403, "invalid_origin", "Use the original website to continue.")
            if not request.is_json:
                raise Problem(415, "json_required", "Send JSON data.")
        if request.endpoint in {"kitchen", "ticket", "deliveries", "delivery", "system", "catalog", "dashboard", "busy", "notices"}:
            user = account()
            if not user:
                raise Problem(401, "login_required", "Please sign in to continue.")
            if user["role"] != "admin" or not user.get("restaurant_id"):
                raise Problem(403, "forbidden", "Administrator access is required.")

            g.restaurant = user["restaurant_id"]

    @app.get("/api/auth/me")
    def me():
        return jsonify(user=account())

    @app.post("/api/auth/<action>")
    def authenticate(action):
        if action not in {"register", "login", "logout", "password"}:
            raise Problem(404, "not_found", "Unknown account action.")
        headers = auth_headers() | {"X-Client-IP": request.remote_addr or "unknown"}
        result, status = call("order", "POST", "/auth/" + action, body(), headers, timeout=12)
        response = jsonify(user=result["user"])
        if action == "logout":
            response.delete_cookie(cookie, path="/")
        else:
            secure = request.is_secure or os.environ.get("COOKIE_SECURE") == "1" or bool(os.environ.get("RENDER"))
            response.set_cookie(cookie, result["token"], max_age=result["max_age"], path="/",
                                secure=secure, httponly=True, samesite="Lax")
        return response, status

    @app.get("/")
    def index():
        try:
            user = account()
        except Problem:
            user = None
        if user and user["role"] == "platform":
            return render_template("platform.html", user=user)
        return render_template("index.html", user=user, admin=bool(user and user["role"] == "admin"))

    @app.get("/assets/<path:name>")
    def asset(name):
        if Path(name).suffix.lower() not in {".js", ".css", ".svg", ".webp", ".ttf"}:
            raise Problem(404, "not_found", "Asset not found.")
        return send_from_directory(WEB, name, mimetype=MEDIA_TYPES.get(Path(name).suffix))

    def forward(service, method, path):
        headers = auth_headers() if service == "order" else {}
        if service != "order" and getattr(g, "restaurant", None):
            headers["X-Managed-Restaurant"] = g.restaurant
        if request.headers.get("Idempotency-Key"):
            headers["Idempotency-Key"] = request.headers["Idempotency-Key"]
        result, status = call(service, method, path, body() if method in {"POST", "PATCH"} else None, headers, timeout=15)
        if request.endpoint in {"ticket", "delivery"}:
            # Status changes are already committed. Notification failure cannot undo a handoff.
            try:
                event = {key: result.get(key) for key in ("order_id", "status", "restaurant_id")}
                call("order", "POST", "/events", event)
            except Problem:
                app.logger.warning("Could not record order event")
        return jsonify(result), status

    @app.patch("/api/admin/busy")
    def busy():
        return forward("restaurant", "PATCH", "/busy")

    @app.route("/api/admin/notifications", methods=["GET", "POST"])
    def notices():
        return forward("order", request.method, "/owner-notifications")

    @app.route("/api/profile", methods=["GET", "POST"])
    def profile():
        return forward("order", request.method, "/profile")

    @app.route("/api/reviews", methods=["GET", "POST"])
    def reviews():
        return forward("order", request.method, "/reviews")

    @app.get("/api/reviews/<item_id>")
    def comments(item_id):
        return forward("order", "GET", f"/reviews/{identifier(item_id)}")

    @app.route("/api/admin/catalog", methods=["GET", "POST"])
    def catalog():
        return forward("restaurant", request.method, "/catalog")

    @app.route("/api/platform", methods=["GET", "POST"])
    def platform():
        return forward("order", request.method, "/platform")

    @app.get("/api/admin/dashboard")
    def dashboard():
        return forward("order", "GET", "/dashboard")

    @app.get("/api/photos/<key>")
    def photo(key):
        result, _ = call("restaurant", "GET", f"/photos/{identifier(key)}")
        return app.response_class(base64.b64decode(result["content"]), mimetype="image/webp")

    @app.get("/api/restaurants")
    def restaurants():
        user = account(optional=True)
        if user and user["role"] == "admin":
            g.restaurant = user["restaurant_id"]
        return forward("restaurant", "GET", "/restaurants")

    @app.get("/api/restaurants/<restaurant_id>/menu")
    def menu(restaurant_id):
        user = account(optional=True)
        if user and user["role"] == "admin" and restaurant_id != user["restaurant_id"]:
            raise Problem(404, "not_found", "Menu not found.")
        return forward("restaurant", "GET", f"/restaurants/{identifier(restaurant_id)}/menu")

    @app.route("/api/orders", methods=["GET", "POST"])
    def orders():
        return forward("order", request.method, "/orders")

    @app.get("/api/orders/<order_id>")
    def detail(order_id):
        return forward("order", "GET", f"/orders/{identifier(order_id)}")

    @app.post("/api/orders/<order_id>/retry")
    def retry(order_id):
        return forward("order", "POST", f"/orders/{identifier(order_id)}/retry")

    @app.post("/api/orders/<order_id>/cancel")
    def cancel(order_id):
        return forward("order", "POST", f"/orders/{identifier(order_id)}/cancel")

    @app.get("/api/kitchen")
    def kitchen():
        return forward("restaurant", "GET", "/tickets")

    @app.patch("/api/kitchen/<order_id>")
    def ticket(order_id):
        return forward("restaurant", "PATCH", f"/tickets/{identifier(order_id)}")

    @app.get("/api/deliveries")
    def deliveries():
        return forward("delivery", "GET", "/deliveries")

    @app.patch("/api/deliveries/<order_id>")
    def delivery(order_id):
        return forward("delivery", "PATCH", f"/deliveries/{identifier(order_id)}")

    @app.get("/health/ready")
    def ready():
        for service in ("restaurant", "order", "delivery"):
            try:
                call(service, "GET", "/health", timeout=1.5)
            except Problem:
                return jsonify(status="unavailable"), 503
        return jsonify(status="ok")

    @app.get("/api/system")
    def system():
        # These calls stay in the request thread because call() propagates Flask's request ID.
        result = []
        for service in ("restaurant", "order", "delivery"):
            start = time.monotonic()
            try:
                data, _ = call(service, "GET", "/health", timeout=1.5)
                result.append({"name": service, "status": data["status"],
                               "latency_ms": round((time.monotonic() - start) * 1000)})
            except Problem:
                result.append({"name": service, "status": "unavailable", "latency_ms": None})
        return jsonify(services=result, gateway="ok")

    return app
