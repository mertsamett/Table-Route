"""Account-scoped preferences, order events, verified reviews and sales summaries."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from flask import jsonify, request
from common.platform import Problem, body, call, database, identifier, now, text_field
from services.order.accounts import current_user

SCHEMA = """
CREATE TABLE IF NOT EXISTS favorites (
 user_id TEXT REFERENCES users(id), target TEXT NOT NULL, PRIMARY KEY(user_id,target));
CREATE TABLE IF NOT EXISTS addresses (
 id INTEGER PRIMARY KEY, user_id TEXT REFERENCES users(id), label TEXT NOT NULL, address TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY, user_id TEXT REFERENCES users(id), order_id TEXT REFERENCES orders(id),
 event TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL, seen INTEGER DEFAULT 0,
 UNIQUE(order_id,event));
CREATE INDEX IF NOT EXISTS account_events ON notifications(user_id,id);
CREATE TABLE IF NOT EXISTS owner_reads (
 user_id TEXT REFERENCES users(id), restaurant_id TEXT, last_id INTEGER NOT NULL,
 PRIMARY KEY(user_id,restaurant_id));
CREATE TABLE IF NOT EXISTS reviews (
 order_id TEXT REFERENCES orders(id), item_id TEXT NOT NULL, rating INTEGER NOT NULL, comment TEXT NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(order_id,item_id));
"""
SINGLE_RESTAURANT = ("json_extract(quote, '$.restaurant_id')=? "
                     "AND coalesce(json_array_length(quote, '$.restaurant_ids'),1)=1")
ZONE = timezone(timedelta(hours=3))


def notify(db, oid, event, message):
    db.execute("INSERT OR IGNORE INTO notifications(user_id,order_id,event,message,created_at) "
               "SELECT owner_id,id,?,?,? FROM orders WHERE id=? AND owner_id IS NOT NULL",
               (event, message, now(), oid))


def add_progress(app, orders):
    """Read delivery state in one batch, without sharing addresses or customer details."""
    ids = [o["id"] for o in orders if o["status"] == "CONFIRMED"]
    statuses = {}
    if ids:
        # A recorded delivery is final. Avoid a network dependency for completed history.
        placeholders = ",".join("?" for _ in ids)
        with database(app) as db:
            statuses = dict(db.execute(f"SELECT order_id,event FROM notifications "
                                       f"WHERE event='DELIVERED' AND order_id IN ({placeholders})", ids))
        ids = [oid for oid in ids if oid not in statuses]
    if ids:
        try:
            result, _ = call("delivery", "POST", "/progress", {"ids": ids}, timeout=0.8)
            statuses.update(result["statuses"])
        except Problem:
            pass  # History remains readable during a delivery outage.
    for order in orders:
        status = order["status"]
        if status == "CONFIRMED":
            status = statuses.get(order["id"], "UNKNOWN")
        order["progress"] = status


def install(app):
    @app.route("/owner-notifications", methods=["GET", "POST"])
    def owner_notifications():
        user = current_user(app)
        if user["role"] != "admin" or not user.get("restaurant_id"):
            raise Problem(403, "forbidden", "Restaurant access required.")
        scope = (user["id"], user["restaurant_id"])
        with database(app) as db:
            if request.method == "POST":
                event_id = int_limit(body().get("id"))
                if not db.execute(f"SELECT 1 FROM notifications n JOIN orders o ON o.id=n.order_id "
                                  f"WHERE n.id=? AND {SINGLE_RESTAURANT}", (event_id, scope[1])).fetchone():
                    raise Problem(404, "event_not_found", "Update not found.")
                db.execute("INSERT INTO owner_reads VALUES (?,?,?) ON CONFLICT(user_id,restaurant_id) "
                           "DO UPDATE SET last_id=max(last_id,excluded.last_id)", (*scope, event_id))
            rows = db.execute(
                "SELECT n.id,n.order_id,n.created_at,CASE WHEN n.event='confirmed' THEN 'New order' "
                "ELSE n.message END AS message,n.id<=coalesce(r.last_id,0) AS seen "
                "FROM notifications n JOIN orders o ON o.id=n.order_id "
                "LEFT JOIN owner_reads r ON r.user_id=? AND r.restaurant_id=? "
                f"WHERE {SINGLE_RESTAURANT} AND n.event IN ('confirmed','cancel','DELIVERED') "
                "ORDER BY n.id DESC LIMIT 50", (*scope, scope[1]))
            return jsonify(events=[dict(row) for row in rows])

    def customer_id():
        user = current_user(app)
        if user["role"] != "customer":
            raise Problem(403, "customer_required", "A customer account is required.")
        return user["id"]

    @app.get("/profile")
    def profile():
        params = (customer_id(),)
        with database(app) as db:
            return jsonify(
                favorites=[r[0] for r in db.execute("SELECT target FROM favorites WHERE user_id=?", params)],
                addresses=[dict(r) for r in db.execute("SELECT id,label,address FROM addresses WHERE user_id=? ORDER BY id DESC", params)],
                events=[dict(r) for r in db.execute("SELECT id,order_id,message,created_at,seen FROM notifications "
                                                    "WHERE user_id=? ORDER BY id DESC LIMIT 50", params)])

    @app.post("/profile")
    def preferences():
        uid = customer_id()
        data = body()
        action = data.get("action")
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            if action == "favorite":
                target = identifier(data.get("target"))
                if data.get("active") is True:
                    db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (uid, target))
                else:
                    db.execute("DELETE FROM favorites WHERE user_id=? AND target=?", (uid, target))
            elif action == "read":
                db.execute("UPDATE notifications SET seen=1 WHERE user_id=? AND id<=?", (uid, int_limit(data.get("id"))))
            elif action == "remove":
                db.execute("DELETE FROM addresses WHERE user_id=? AND id=?", (uid, int_limit(data.get("id"))))
            elif action == "address":
                label = text_field(data.get("label"), "Address label", 1, 30)
                address = text_field(data.get("address"), "Address", 8, 200)
                if "id" in data:
                    changed = db.execute("UPDATE addresses SET label=?,address=? WHERE user_id=? AND id=?",
                                         (label, address, uid, int_limit(data["id"])))
                    if not changed.rowcount:
                        raise Problem(404, "address_missing", "Address not found.")
                else:
                    if db.execute("SELECT COUNT(*) FROM addresses WHERE user_id=?", (uid,)).fetchone()[0] >= 20:
                        raise Problem(400, "address_limit", "You can save up to 20 addresses.")
                    db.execute("INSERT INTO addresses(user_id,label,address) VALUES (?,?,?)", (uid, label, address))
            else:
                raise Problem(400, "unknown_action", "Unknown account action.")
        return profile()

    @app.post("/events")
    def event():
        data = body()
        oid = identifier(data["order_id"]).split("-")[0]
        messages = {"PREPARING": "Preparation started", "READY": "Ready for pickup",
                    "ASSIGNED": "Courier assigned", "PICKED_UP": "On the way", "DELIVERED": "Delivered"}
        stage = data["status"]
        rid = data.get("restaurant_id", "") if stage in ("PREPARING", "READY") else ""
        message = messages[stage]
        with database(app) as db:
            row = db.execute("SELECT quote FROM orders WHERE id=?", (oid,)).fetchone()
            if row:
                quote = json.loads(row[0])
                if rid:
                    names = quote["restaurant_name"].split(" + ")
                    ids = quote.get("restaurant_ids", [quote["restaurant_id"]])
                    message = names[ids.index(rid)] + " · " + message
                notify(db, oid, stage + rid, message)
        return jsonify(ok=True)

    @app.post("/reviews")
    def review():
        uid = customer_id()
        data = body()
        oid, mid = identifier(data.get("order_id")), identifier(data.get("item_id"))
        rating = data.get("rating")
        if type(rating) is not int or not 1 <= rating <= 5:
            raise Problem(400, "invalid_rating", "Choose one to five stars.")
        comment = text_field(data.get("comment", ""), "Review", 0, 500)
        with database(app) as db:
            row = db.execute("SELECT quote FROM orders WHERE id=? AND owner_id=? AND status='CONFIRMED'", (oid, uid)).fetchone()
            if not row or mid not in [i["menu_item_id"] for i in json.loads(row[0])["items"]]:
                raise Problem(404, "item_missing", "No matching purchase found.")
            delivery, _ = call("delivery", "GET", f"/deliveries/{oid}")
            if delivery["status"] != "DELIVERED":
                raise Problem(409, "not_delivered", "You can review this dish after delivery.")
            saved = db.execute("INSERT OR IGNORE INTO reviews VALUES (?,?,?,?,?)", (oid, mid, rating, comment, now()))
            if not saved.rowcount:
                raise Problem(409, "already_reviewed", "You have already reviewed this dish for this order.")
        return jsonify(ok=True), 201

    @app.get("/reviews")
    def ratings():
        with database(app) as db:
            stats = db.execute("SELECT item_id, count(*) AS count, round(avg(rating),1) AS average FROM reviews GROUP BY item_id")
            return jsonify(ratings={r["item_id"]: dict(r) for r in stats})

    @app.get("/reviews/<item_id>")
    def comments(item_id):
        with database(app) as db:
            rows = db.execute("SELECT rating,comment,created_at FROM reviews WHERE item_id=? ORDER BY rowid DESC LIMIT 50",
                              (identifier(item_id),))
            return jsonify(reviews=[dict(r) for r in rows])

    @app.get("/dashboard")
    def dashboard():
        user = current_user(app)
        if user["role"] != "admin":
            raise Problem(403, "forbidden", "Administrator access is required.")
        today = datetime.now(ZONE).date()
        days = [today - timedelta(days=i) for i in reversed(range(30))]
        buckets = {day: {"date": day.isoformat(), "orders": 0, "total": 0, "cancelled": 0, "pending": 0,
                         "dishes": Counter()} for day in days}
        start = datetime.combine(days[0], datetime.min.time(), ZONE).astimezone(timezone.utc).isoformat()
        with database(app) as db:
            for row in db.execute(f"SELECT created_at, status, quote FROM orders WHERE created_at>=? AND {SINGLE_RESTAURANT}",
                                  (start, user["restaurant_id"])):
                bucket = buckets[datetime.fromisoformat(row["created_at"]).astimezone(ZONE).date()]
                if row["status"] == "CONFIRMED":
                    quote = json.loads(row["quote"])
                    bucket["orders"] += 1
                    bucket["total"] += quote["total"]
                    for item in quote["items"]:
                        bucket["dishes"][item["name"]] += item["quantity"]
                elif row["status"] in ("CANCELLED", "PENDING"):
                    bucket[row["status"].lower()] += 1
        return jsonify(days=list(buckets.values()))


def int_limit(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise Problem(400, "invalid_id", "Invalid ID.")
    return value
