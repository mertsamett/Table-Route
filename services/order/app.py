"""Order owns checkout snapshots and a retryable provisioning workflow."""
import hashlib
import json
import uuid
from services.order import customer as profiles, partners
from services.order.accounts import AUTH_SCHEMA, current_user, install_auth, migrate_accounts
from flask import jsonify, request
from common.platform import Problem, body, call, create_base, database, identifier, init_db, now, text_field

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
 id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, payload_hash TEXT NOT NULL,
 customer TEXT NOT NULL, address TEXT NOT NULL, quote TEXT NOT NULL,
 status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def create_app():
    app = create_base("order")
    init_db(app, "order", SCHEMA + AUTH_SCHEMA + profiles.SCHEMA)
    profiles.install(app)
    install_auth(app)
    partners.install(app)
    # No safe way to infer an owner for purchases made before registration.
    with database(app) as db:
        db.execute("BEGIN IMMEDIATE")
        migrate_accounts(db)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
        if "owner_id" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN owner_id TEXT REFERENCES users(id)")
        if "cancel_requested" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS customer_orders ON orders(owner_id, created_at)")

    def unpack(row):
        result = dict(row)
        result["quote"] = json.loads(result["quote"])
        result.pop("payload_hash")
        result.pop("idempotency_key")
        result.pop("owner_id")
        return result

    def visibility(user):
        if user["role"] == "admin":
            return profiles.SINGLE_RESTAURANT, user["restaurant_id"]
        if user["role"] != "customer":
            raise Problem(403, "forbidden", "Individual orders are private to customers and restaurant owners.")
        return "owner_id=?", user["id"]

    def find(order_id, user):
        condition, scope = visibility(user)
        with database(app) as db:
            row = db.execute(f"SELECT * FROM orders WHERE id=? AND {condition}", (order_id, scope)).fetchone()
            if not row:
                raise Problem(404, "order_not_found", "Order not found.")
            return unpack(row)

    def finish_cancel(order, user):
        oid = order["id"]
        if order["status"] == "CANCELLED":
            return order, []
        # Record intent first. A retry after a partial outage resumes cancellation, never checkout.
        with database(app) as db:
            db.execute("UPDATE orders SET cancel_requested=1 WHERE id=? AND status!='CANCELLED'", (oid,))
        try:
            call("restaurant", "POST", f"/tickets/{oid}/cancel", {})
            call("delivery", "POST", f"/deliveries/{oid}/cancel", {})
        except Problem as error:
            if error.code == "already_preparing":
                with database(app) as db:
                    db.execute("UPDATE orders SET cancel_requested=0 WHERE id=?", (oid,))
                raise
            return find(oid, user), [error.message]
        with database(app) as db:
            profiles.notify(db, oid, "cancel", "Order cancelled")
            db.execute("UPDATE orders SET status='CANCELLED',cancel_requested=0,updated_at=? WHERE id=?",
                       (now(), oid))
        return find(oid, user), []

    @app.post("/orders/<order_id>/cancel")
    def cancel(order_id):
        user = current_user(app)
        order, warnings = finish_cancel(find(identifier(order_id), user), user)
        return jsonify(order=order, warnings=warnings), 202 if warnings else 200

    def provision(order, user):
        """Persist first, then repeat idempotent remote writes until both acknowledge."""
        if order["status"] == "REJECTED":
            raise Problem(409, "stock_changed", "Menu changed. Update your basket before trying again.")
        if order["cancel_requested"]:
            return finish_cancel(order, user)
        if order["status"] in {"CONFIRMED", "CANCELLED"}:
            return order, []
        warnings = []
        quote = order["quote"]
        ids = quote.get("restaurant_ids") or [quote["restaurant_id"]]
        if len(ids) != 1:
            raise Problem(409, "legacy_order", "Cancel this pending order and place separate orders by restaurant.")
        try:
            call("restaurant", "POST", "/tickets", {
                "order_id": order["id"],
                "restaurant_id": ids[0],
                "note": quote.get("kitchen_note", ""),
                "items": [{"menu_item_id": item["menu_item_id"], "quantity": item["quantity"],
                           "options": item.get("options", []), "expected_price": item["unit_price"]}
                          for item in quote["items"]],
            })
            call("delivery", "POST", "/deliveries", {
                "order_id": order["id"], "restaurant_ids": ids,
                "address": order["address"], "note": quote.get("delivery_note", ""),
            })
        except Problem as error:
            if error.code in {"stock_changed", "item_unavailable", "price_changed", "invalid_options"}:
                with database(app) as db:
                    db.execute("UPDATE orders SET status='REJECTED' WHERE id=? AND status='PENDING'", (order["id"],))
                raise Problem(409, error.code, error.message) from error
            warnings.append(error.message)
        else:
            with database(app) as db:
                profiles.notify(db, order["id"], "confirmed", "Order confirmed")
                db.execute("UPDATE orders SET status='CONFIRMED', updated_at=? WHERE id=? AND status='PENDING' AND cancel_requested=0", (now(), order["id"]))
        return find(order["id"], user), warnings

    @app.post("/orders")
    def create_order():
        user = current_user(app)
        data = body()
        if user["role"] != "customer":
            raise Problem(403, "customer_required", "Sign in as a customer to place an order.")
        key = text_field(request.headers.get("Idempotency-Key"), "Idempotency-Key", 8, 80)
        key = user["id"] + ":" + key
        customer = text_field(data.get("customer"), "Name", 2, 60)
        address = text_field(data.get("address"), "Delivery address", 8, 200)
        restaurant_id = identifier(data["restaurant_id"]) if "restaurant_id" in data else None
        items = data.get("items")
        # A canonical request prevents reuse of one key for a different purchase.
        normalized = {"customer": customer, "address": address, "restaurant_id": restaurant_id, "items": items}
        notes = {field: text_field(data[field], "Order note", 0, 200)
                 for field in ("kitchen_note", "delivery_note") if field in data}
        if "expected_minutes" in data:
            normalized["expected_minutes"] = data["expected_minutes"]
        normalized.update(notes)
        digest = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
        with database(app) as db:
            existing = db.execute("SELECT * FROM orders WHERE idempotency_key=?", (key,)).fetchone()
        created = False
        if not existing:
            # All monetary amounts come from Restaurant; client-supplied prices are ignored.
            selection = {"items": items}
            if "expected_minutes" in normalized:
                selection["expected_minutes"] = normalized["expected_minutes"]
            if restaurant_id:
                selection["restaurant_id"] = restaurant_id
            quote, _ = call("restaurant", "POST", "/quote", selection)
            quote.update(notes)
            timestamp = now()
            with database(app) as db:
                cursor = db.execute("INSERT OR IGNORE INTO orders "
                                    "(id,idempotency_key,payload_hash,customer,address,quote,status,created_at,updated_at,owner_id) "
                                    "VALUES (?,?,?,?,?,?,?,?,?,?)", (
                    uuid.uuid4().hex, key, digest, customer, address, json.dumps(quote),
                    "PENDING", timestamp, timestamp, user["id"]))
                created = cursor.rowcount == 1
                existing = db.execute("SELECT * FROM orders WHERE idempotency_key=?", (key,)).fetchone()
        if existing["payload_hash"] != digest:
            raise Problem(409, "idempotency_conflict", "This checkout key belongs to a different order. Start a new checkout.")
        order, warnings = provision(unpack(existing), user)
        code = 202 if warnings else (201 if created else 200)
        return jsonify(order=order, warnings=warnings), code

    @app.post("/orders/<order_id>/retry")
    def retry(order_id):
        user = current_user(app)
        order, warnings = provision(find(identifier(order_id), user), user)
        return jsonify(order=order, warnings=warnings), 202 if warnings else 200

    @app.get("/orders")
    def orders():
        user = current_user(app)
        condition, scope = visibility(user)
        key = request.headers.get("Idempotency-Key") if user["role"] == "customer" else None
        recovered = None
        with database(app) as db:
            rows = db.execute(f"SELECT * FROM orders WHERE status!='REJECTED' AND {condition} "
                              "ORDER BY created_at DESC, rowid DESC LIMIT 50", (scope,))
            result = []
            for row in rows:
                if key and row["idempotency_key"] == user["id"] + ":" + key:
                    recovered = row["id"]
                result.append(unpack(row))
        profiles.add_progress(app, result)
        if key:
            return jsonify(orders=result, recovered_order=recovered)
        return jsonify(orders=result)

    @app.get("/orders/<order_id>")
    def order_detail(order_id):
        user = current_user(app)
        order = find(identifier(order_id), user)
        if order["status"] == "CANCELLED":
            return jsonify(order=order | {"stage": "CANCELLED", "delivery": None, "kitchen": None}, warnings=[])
        warnings = []
        for service, path, field in [
            ("restaurant", f"/tickets/{order_id}", "kitchen"),
            ("delivery", f"/deliveries/{order_id}", "delivery"),
        ]:
            try:
                order[field], _ = call(service, "GET", path)
            except Problem as error:
                order[field] = None
                warnings.append(error.message)
        kitchen = order["kitchen"]["status"] if order["kitchen"] else None
        delivery = order["delivery"]["status"] if order["delivery"] else None
        if order["cancel_requested"] or kitchen == "CANCELLED":
            stage = "CANCELLING"
        elif delivery == "DELIVERED":
            stage = "DELIVERED"
        elif delivery == "PICKED_UP":
            stage = "ON_THE_WAY"
        elif order["status"] == "PENDING":
            stage = "PENDING"
        elif not kitchen or not delivery:
            stage = "STATUS_UNAVAILABLE"
        else:
            stage = {"ACCEPTED": "ACCEPTED", "PREPARING": "PREPARING", "READY": "READY"}[kitchen]
        if stage == "DELIVERED":
            with database(app) as db:
                order["can_review"] = bool(db.execute("SELECT 1 FROM orders WHERE id=? AND owner_id=?",
                                                      (order_id, user["id"])).fetchone())
                order["reviewed"] = [r[0] for r in db.execute("SELECT item_id FROM reviews WHERE order_id=?", (order_id,))]
        order["stage"] = stage
        return jsonify(order=order, warnings=warnings)

    return app
