"""Delivery owns courier assignment and delivery state."""
import json
from flask import jsonify
from common.platform import Problem, body, call, create_base, database, identifier, init_db, now, text_field, restaurant_scope

SCHEMA = """
CREATE TABLE IF NOT EXISTS cancellations (order_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS deliveries (
 order_id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL, address TEXT NOT NULL,
 courier TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS delivery_routes (
 order_id TEXT PRIMARY KEY REFERENCES deliveries(order_id), restaurant_ids TEXT NOT NULL);
"""
ROUTES = "SELECT d.*, r.restaurant_ids FROM deliveries d LEFT JOIN delivery_routes r USING(order_id)"
COURIERS = {"Alex", "Deniz", "Jordan"}


def create_app():
    app = create_base("delivery")
    init_db(app, "delivery", SCHEMA)
    with database(app) as db:
        if "note" not in {r["name"] for r in db.execute("PRAGMA table_info(deliveries)")}:
            db.execute("ALTER TABLE deliveries ADD COLUMN note TEXT DEFAULT ''")

    def unpack(row):
        result = dict(row)
        stops = result.get("restaurant_ids")
        result["restaurant_ids"] = json.loads(stops) if stops else [result["restaurant_id"]]
        return result

    @app.post("/progress")
    def progress():
        ids = body().get("ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise Problem(400, "invalid_batch", "Expected up to 100 orders.")
        placeholders = ",".join("?" for _ in ids)
        with database(app) as db:
            rows = db.execute(f"SELECT order_id,status FROM deliveries WHERE order_id IN ({placeholders})",
                              [identifier(oid) for oid in ids])
            return jsonify(statuses=dict(rows))

    def find(order_id):
        with database(app) as db:
            row = db.execute(ROUTES + " WHERE d.order_id=?", (order_id,)).fetchone()
            if not row:
                raise Problem(404, "delivery_not_found", "Delivery not found.")
            return unpack(row)

    @app.get("/outstanding/<restaurant_id>")
    def outstanding(restaurant_id):
        with database(app) as db:
            count = db.execute("SELECT count(*) FROM deliveries d WHERE restaurant_id=? "
                               "AND status NOT IN ('CANCELLED','DELIVERED') "
                               "AND NOT EXISTS (SELECT 1 FROM delivery_routes r WHERE r.order_id=d.order_id)",
                               (identifier(restaurant_id),)).fetchone()[0]
            return jsonify(count=count)

    @app.get("/deliveries")
    def deliveries():
        with database(app) as db:
            rows = db.execute(ROUTES + " WHERE d.status!='CANCELLED' AND d.restaurant_id=? "
                              "AND r.order_id IS NULL ORDER BY d.created_at DESC, d.rowid DESC LIMIT 50",
                              (restaurant_scope(),))
            return jsonify(deliveries=[unpack(row) for row in rows], couriers=sorted(COURIERS))

    @app.get("/deliveries/<order_id>")
    def delivery(order_id):
        return jsonify(find(order_id))

    @app.post("/deliveries")
    def create_delivery():
        data = body()
        order_id = identifier(data.get("order_id"))
        ids = data.get("restaurant_ids", [data.get("restaurant_id")])
        if not isinstance(ids, list) or len(ids) != 1:
            raise Problem(400, "invalid_route", "Choose one restaurant.")
        ids = [identifier(rid) for rid in ids]
        address = text_field(data.get("address"), "Delivery address", 8, 200)
        timestamp = now()
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM cancellations WHERE order_id=?", (order_id,)).fetchone():
                raise Problem(409, "cancelled", "This order was cancelled.")
            existing = db.execute(ROUTES + " WHERE d.order_id=?", (order_id,)).fetchone()
            if existing:
                if unpack(existing)["restaurant_ids"] != ids or existing["address"] != address:
                    raise Problem(409, "delivery_conflict", "This order already has different delivery details.")
                return jsonify(unpack(existing)), 200
            db.execute("INSERT OR IGNORE INTO deliveries VALUES (?,?,?,NULL,?,?,?,?)",
                       (order_id, ids[0], address, "WAITING", timestamp, timestamp, data.get("note", "")))
        return jsonify(find(order_id)), 201

    @app.post("/deliveries/<order_id>/cancel")
    def cancel_delivery(order_id):
        identifier(order_id)
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM deliveries WHERE order_id=?", (order_id,)).fetchone()
            if row and row["status"] in {"PICKED_UP", "DELIVERED"}:
                raise Problem(409, "already_collected", "The courier already collected this order.")
            db.execute("INSERT OR IGNORE INTO cancellations VALUES (?)", (order_id,))
            db.execute("UPDATE deliveries SET status='CANCELLED',updated_at=? WHERE order_id=?", (now(), order_id))
        return jsonify(status="CANCELLED")

    @app.patch("/deliveries/<order_id>")
    def advance_delivery(order_id):
        data = body()
        target = data.get("status")
        current = find(order_id)
        if current["restaurant_ids"] != [restaurant_scope()]:
            raise Problem(404, "delivery_not_found", "Delivery not found.")
        if not isinstance(target, str) or target not in {"ASSIGNED", "PICKED_UP", "DELIVERED"}:
            raise Problem(400, "invalid_status", "Choose assigned, picked up, or delivered.")
        courier = data.get("courier", current["courier"])
        if target == "ASSIGNED" and (not isinstance(courier, str) or courier not in COURIERS):
            raise Problem(400, "invalid_courier", "Choose an available courier.")
        # HTTP boundary: the delivery service cannot read the restaurant database.
        if target == "PICKED_UP" and current["status"] != "PICKED_UP":
            ticket, _ = call("restaurant", "GET", f"/tickets/{identifier(order_id)}")
            if ticket["status"] != "READY":
                raise Problem(409, "food_not_ready", "The restaurant must mark the order ready before pickup.")
        transitions = {"WAITING": "ASSIGNED", "ASSIGNED": "PICKED_UP", "PICKED_UP": "DELIVERED"}
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            current = unpack(db.execute(ROUTES + " WHERE d.order_id=?", (order_id,)).fetchone())
            if target == current["status"]:
                if target == "ASSIGNED" and courier != current["courier"]:
                    raise Problem(409, "courier_conflict", "A courier is already assigned.")
                return jsonify(current)
            if transitions.get(current["status"]) != target:
                raise Problem(409, "invalid_transition", "Follow the delivery sequence: assign, pick up, deliver.")
            db.execute("UPDATE deliveries SET status=?, courier=?, updated_at=? WHERE order_id=?",
                       (target, courier if target == "ASSIGNED" else current["courier"], now(), order_id))
        return jsonify(find(order_id))

    return app
