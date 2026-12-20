"""Restaurant owns its catalogue, authoritative prices, and kitchen tickets."""
import json
from services.restaurant import catalog, directory
from flask import jsonify, request
from common.platform import Problem, body, create_base, database, identifier, init_db, now, restaurant_scope

SCHEMA = """
CREATE TABLE IF NOT EXISTS cancellations (order_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS restaurants (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, cuisine TEXT NOT NULL,
 description TEXT NOT NULL, delivery_minutes INTEGER NOT NULL, delivery_fee INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS menu (
 id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
 name TEXT NOT NULL, description TEXT NOT NULL, price INTEGER NOT NULL CHECK(price > 0),
 available INTEGER NOT NULL DEFAULT 1, category TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (
 order_id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
 items TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ticket_groups (
 parent_id TEXT NOT NULL, ticket_id TEXT PRIMARY KEY REFERENCES tickets(order_id));
CREATE INDEX IF NOT EXISTS tickets_by_parent ON ticket_groups(parent_id);
"""
DELIVERY_FEE = 2500
RESTAURANTS = [
    ("r1", "Ember & Dough", "Pizza & Italian", "Slow dough. A hot oven. Something worth waiting for.", 25, DELIVERY_FEE),
    ("r2", "The Green Table", "Bowls & Salads", "Colourful bowls, fresh ingredients, a lighter kind of lunch.", 20, DELIVERY_FEE),
    ("r3", "Bun Theory", "Burgers & Sides", "Good buns, crisp edges, and all the right extras.", 30, DELIVERY_FEE),
    ("r4", "Köz Ocakbaşı", "Turkish grill & meat", "Charcoal-grilled kebabs and steaks with traditional sides.", 30, DELIVERY_FEE),
    ("r5", "Döner Sokak", "Döner & wraps", "Spit-roasted meats, warm flatbread and house sauces.", 15, DELIVERY_FEE),
    ("r6", "Golden Roost", "Fried chicken & wings", "Crunchy chicken, sticky wings and bright citrus drinks.", 20, DELIVERY_FEE),
    ("r7", "Moka Atelier", "Coffee & bakery", "Fresh espresso, iced coffee and pastries from the bakery.", 15, DELIVERY_FEE),
    ("r8", "Nori House", "Sushi & ramen", "Hand-rolled sushi, nigiri and bowls of warming ramen.", 35, DELIVERY_FEE),
]
MENU = [
    ("m1", "r1", "Classic Margherita", "Tomato, mozzarella, fresh basil", 24500, 1, "pizza"),
    ("m2", "r1", "Smoky Mushroom", "Roasted mushrooms, smoked cheese, thyme", 28500, 1, "pizza"),
    ("m3", "r1", "Lemon Fizz", "Lemon, sparkling water, mint", 6500, 1, "drink"),
    ("m4", "r2", "Harvest Bowl", "Roasted vegetables, quinoa, tahini dressing", 22500, 1, "bowl"),
    ("m5", "r2", "Garden Crunch", "Seasonal greens, avocado, toasted seeds", 19500, 1, "bowl"),
    ("m6", "r2", "Berry Cooler", "Mixed berries, hibiscus, sparkling water", 7500, 1, "drink"),
    ("m7", "r3", "The House Burger", "Beef patty, cheddar, pickles, house sauce", 26500, 1, "burger"),
    ("m8", "r3", "Golden Fries", "Crispy potatoes, sea salt, herb dip", 9500, 1, "fries"),
    ("m9", "r3", "Vanilla Shake", "Vanilla ice cream, milk", 11000, 1, "drink"),
]


def create_app():
    app = create_base("restaurant")
    init_db(app, "restaurant", SCHEMA + catalog.SCHEMA)
    catalog.install(app)
    directory.install(app, DELIVERY_FEE)
    with database(app) as db:
        db.executemany("INSERT OR IGNORE INTO restaurants(id,name,cuisine,description,delivery_minutes,delivery_fee) VALUES (?,?,?,?,?,?)", RESTAURANTS)
        db.executemany("INSERT OR IGNORE INTO menu(id,restaurant_id,name,description,price,available,category) "
                       "VALUES (?,?,?,?,?,?,?)", MENU + catalog.EXTRA)
    with database(app) as db:
        catalog.migrate(db)

    def quote(data, db):
        restaurant_id = identifier(data["restaurant_id"]) if "restaurant_id" in data else None
        items = data.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 20:
            raise Problem(400, "invalid_items", "Choose between 1 and 20 menu items.")
        result, seen, counts = [], set(), {}
        restaurants = dict(db.execute("SELECT id, name FROM restaurants WHERE status='live'"))
        if restaurant_id and restaurant_id not in restaurants:
            raise Problem(400, "item_unavailable", "This restaurant is not accepting orders.")
        for item in items:
            if not isinstance(item, dict):
                raise Problem(400, "invalid_items", "Each item must be an object.")
            item_id, quantity = identifier(item.get("menu_item_id")), item.get("quantity")
            if type(quantity) is not int or not 1 <= quantity <= 20:
                raise Problem(400, "invalid_quantity", "Quantity must be an integer from 1 to 20.")
            row = db.execute("SELECT * FROM menu WHERE id=?", (item_id,)).fetchone()
            if not row or row["restaurant_id"] not in restaurants or not row["available"] or row["archived"] or (restaurant_id and row["restaurant_id"] != restaurant_id):
                raise Problem(400, "item_unavailable", "An item is unavailable or belongs to another restaurant.")
            options, unit = catalog.options_for(item, row)
            key = (item_id, tuple(options))
            if key in seen:
                raise Problem(400, "duplicate_item", "Combine identical dishes into one quantity.")
            seen.add(key)
            counts[item_id] = counts.get(item_id, 0) + quantity
            if counts[item_id] > 20 or (row["stock"] is not None and counts[item_id] > row["stock"]):
                raise Problem(409, "stock_changed", f"Not enough {row['name']} available. Update your basket.")
            if "expected_price" in item and item["expected_price"] != unit:
                raise Problem(409, "price_changed", "A price has changed. Refresh your basket to continue.")
            result.append({"restaurant_id": row["restaurant_id"], "menu_item_id": item_id,
                            "name": row["name"], "quantity": quantity,
                           "unit_price": unit, "line_total": unit * quantity, "photo": row["photo"], "options": options})
        subtotal = sum(item["line_total"] for item in result)
        selected = {item["restaurant_id"] for item in result}
        if len(selected) != 1:
            raise Problem(400, "mixed_restaurants", "Choose dishes from one restaurant per order.")
        ids = list(selected)
        timing = listing(db.execute("SELECT * FROM restaurants WHERE id=?", (ids[0],)).fetchone())
        if "expected_minutes" in data and data["expected_minutes"] != timing["delivery_minutes"]:
            raise Problem(409, "estimate_changed", "Delivery time changed. Review the new estimate before ordering.")
        return {"delivery_minutes": timing["delivery_minutes"], "busy_minutes": timing["busy_minutes"],
                "restaurant_id": ids[0], "restaurant_ids": ids,
                "restaurant_name": restaurants[ids[0]], "items": result,
                "subtotal": subtotal, "delivery_fee": DELIVERY_FEE,
                "total": subtotal + DELIVERY_FEE, "currency": "TRY"}

    def listing(row):
        # Older catalogues stored per-kitchen fees. The rate now applies to the whole order.
        return dict(row) | {"delivery_fee": DELIVERY_FEE, "base_minutes": row["delivery_minutes"],
                            "delivery_minutes": row["delivery_minutes"] + row["busy_minutes"]}

    @app.patch("/busy")
    def busy():
        rid = restaurant_scope()
        minutes = body().get("minutes")
        if type(minutes) is not int or not 0 <= minutes <= 120:
            raise Problem(400, "invalid_minutes", "Use a whole number from 0 to 120 minutes.")
        with database(app) as db:
            db.execute("UPDATE restaurants SET busy_minutes=? WHERE id=?", (minutes, rid))
            row = db.execute("SELECT * FROM restaurants WHERE id=?", (rid,)).fetchone()
            if not row:
                raise Problem(404, "restaurant_not_found", "Restaurant not found.")
            return jsonify(restaurant=listing(row))

    @app.get("/restaurants")
    def restaurants():
        with database(app) as db:
            if request.headers.get("X-Managed-Restaurant"):
                rows = db.execute(directory.LISTINGS+" WHERE r.id=?", (restaurant_scope(),))
            else:
                rows = db.execute(directory.LISTINGS+" WHERE r.status='live' ORDER BY r.rowid")
            return jsonify(restaurants=[{k:v for k,v in listing(row).items() if k not in ("products","sellable")}
                                        for row in rows])

    @app.get("/restaurants/<restaurant_id>/menu")
    def menu(restaurant_id):
        with database(app) as db:
            restaurant = db.execute("SELECT * FROM restaurants WHERE id=? AND status='live'", (restaurant_id,)).fetchone()
            if not restaurant:
                raise Problem(404, "restaurant_not_found", "Restaurant not found.")
            return jsonify(restaurant=listing(restaurant), items=[catalog.describe(row) for row in db.execute(
                "SELECT * FROM menu WHERE restaurant_id=? AND archived=0 ORDER BY rowid", (restaurant_id,))])

    @app.post("/quote")
    def price_quote():
        with database(app) as db:
            return jsonify(quote(body(), db))

    def ticket_dict(row):
        return dict(row) | {"items": json.loads(row["items"])}

    @app.get("/tickets")
    def tickets():
        with database(app) as db:
            rows = db.execute("SELECT * FROM tickets WHERE status!='CANCELLED' AND restaurant_id=? "
                              "AND order_id NOT IN (SELECT ticket_id FROM ticket_groups) "
                              "ORDER BY created_at DESC, rowid DESC LIMIT 50", (restaurant_scope(),))
            return jsonify(tickets=[ticket_dict(row) for row in rows])

    def lookup(db, order_id):
        row = db.execute("SELECT * FROM tickets WHERE order_id=?", (order_id,)).fetchone()
        if row:
            return ticket_dict(row)
        tickets = [ticket_dict(row) for row in db.execute(
            "SELECT t.* FROM tickets t JOIN ticket_groups g ON g.ticket_id=t.order_id "
            "WHERE g.parent_id=? ORDER BY t.restaurant_id", (order_id,))]
        if not tickets:
            return None
        statuses = {ticket["status"] for ticket in tickets}
        status = statuses.pop() if len(statuses) == 1 else "PREPARING"
        return {"order_id": order_id, "tickets": tickets, "status": status}

    @app.get("/tickets/<order_id>")
    def get_ticket(order_id):
        with database(app) as db:
            result = lookup(db, order_id)
            if not result:
                raise Problem(404, "ticket_not_found", "Kitchen ticket not found.")
            return jsonify(result)

    @app.post("/tickets")
    def create_ticket():
        data = body()
        order_id = identifier(data.get("order_id"))
        timestamp = now()
        with database(app) as db:
            # A retry must see either the complete set of tickets or none.
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM cancellations WHERE order_id=?", (order_id,)).fetchone():
                raise Problem(409, "cancelled", "This order was cancelled.")
            existing = lookup(db, order_id)
            if existing:
                return jsonify(existing), 200
            priced = quote(data, db)
            catalog.reserve(db, order_id, priced["items"])
            db.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?,?)", (
                order_id, priced["restaurant_id"], json.dumps(priced["items"]), "ACCEPTED",
                timestamp, timestamp, data.get("note", "")))
            return jsonify(lookup(db, order_id)), 201

    @app.post("/tickets/<order_id>/cancel")
    def cancel_tickets(order_id):
        identifier(order_id)
        with database(app) as db:
            # Use the same lock as preparation. Every kitchen must still be eligible.
            db.execute("BEGIN IMMEDIATE")
            ticket = lookup(db, order_id)
            if ticket and ticket["status"] not in {"ACCEPTED", "CANCELLED"}:
                raise Problem(409, "already_preparing", "Preparation has started. This order can no longer be cancelled.")
            db.execute("INSERT OR IGNORE INTO cancellations VALUES (?)", (order_id,))
            catalog.release(db, order_id)
            db.execute("UPDATE tickets SET status='CANCELLED',updated_at=? WHERE order_id=? OR "
                       "order_id IN (SELECT ticket_id FROM ticket_groups WHERE parent_id=?)",
                       (now(), order_id, order_id))
        return jsonify(status="CANCELLED")

    @app.patch("/tickets/<order_id>")
    def advance_ticket(order_id):
        status = body().get("status")
        if not isinstance(status, str) or status not in {"ACCEPTED", "PREPARING", "READY"}:
            raise Problem(400, "invalid_status", "Choose accepted, preparing, or ready.")
        transitions = {"ACCEPTED": "PREPARING", "PREPARING": "READY"}
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tickets WHERE order_id=? AND restaurant_id=? "
                             "AND order_id NOT IN (SELECT ticket_id FROM ticket_groups)",
                             (order_id, restaurant_scope())).fetchone()
            if not row:
                raise Problem(404, "ticket_not_found", "Kitchen ticket not found.")
            if status != row["status"] and transitions.get(row["status"]) != status:
                raise Problem(409, "invalid_transition", "Follow the kitchen sequence: accepted, preparing, ready.")
            db.execute("UPDATE tickets SET status=?, updated_at=? WHERE order_id=?", (status, now(), order_id))
        return get_ticket(order_id)

    return app
