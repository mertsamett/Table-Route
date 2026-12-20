"""Catalogue metadata, photo storage and quantity reservations belong to Restaurant."""
import base64
import binascii
import hashlib
import io
import uuid
from flask import jsonify
from PIL import Image, ImageOps
from common.platform import Problem, body, database, identifier, text_field, restaurant_scope

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS reservations (
 order_id TEXT NOT NULL, item_id TEXT REFERENCES menu(id), quantity INTEGER NOT NULL,
 PRIMARY KEY(order_id, item_id));
"""

EXTRA = [
    ("m10", "r1", "Hot Honey Pepperoni", "Pepperoni, mozzarella, chilli honey", 31000, 1, "pizza"),
    ("m11", "r1", "Spaghetti Bolognese", "Slow-cooked beef ragù, basil, parmesan", 27000, 1, "pasta"),
    ("m12", "r1", "Basil Pesto Linguine", "Basil, pine nuts, shaved parmesan", 25500, 1, "pasta"),
    ("m13", "r1", "Espresso Tiramisù", "Mascarpone, espresso, dark cocoa", 15500, 1, "dessert"),
    ("m14", "r2", "Avocado Toast", "Sourdough, avocado, cherry tomatoes, herbs", 18500, 1, "toast"),
    ("m15", "r2", "Sesame Salmon Poke", "Salmon, rice, edamame, cucumber, avocado", 33000, 1, "bowl"),
    ("m16", "r2", "Açaí & Granola", "Açaí, banana, fresh berries, oat clusters", 20500, 1, "fruit"),
    ("m17", "r2", "Iced Latte", "Double espresso, cold milk, ice", 10500, 1, "drink"),
    ("m18", "r3", "Crispy Chicken", "Buttermilk chicken, red cabbage slaw, spicy mayo", 25500, 1, "burger"),
    ("m19", "r3", "Double Stack", "Two beef patties, melted cheddar, red onion", 35500, 1, "burger"),
    ("m20", "r3", "Onion Rings", "Crisp onion rings, smoky dipping sauce", 12000, 1, "fries"),
    ("m21", "r3", "Fudge Brownie", "Dark chocolate, butter, sea salt", 13000, 1, "dessert"),
    ("m22", "r4", "Charcoal Striploin", "Sliced beef steak, cracked pepper, thyme", 46500, 1, "meat"),
    ("m23", "r4", "Adana Kebab", "Hand-minced lamb, flatbread, grilled tomato", 34500, 1, "meat"),
    ("m24", "r4", "Chicken Şiş", "Paprika-marinated skewers, parsley and sumac", 28500, 1, "chicken"),
    ("m25", "r4", "Grilled Ribs", "Slow-grilled ribs with tomato and fries", 49500, 1, "meat"),
    ("m26", "r4", "Izgara Köfte", "Grilled meatballs, parsley and lemon", 29500, 1, "meat"),
    ("m27", "r4", "Mint Lemon Fizz", "Fresh lemon, mineral water and mint", 7000, 1, "drink"),
    ("m28", "r5", "Classic Beef Döner", "Sliced beef, warm bread, tomato and onion", 21500, 1, "doner"),
    ("m29", "r5", "Chicken Döner Dürüm", "Chicken, crunchy lettuce, garlic yoghurt", 18500, 1, "doner"),
    ("m30", "r5", "Döner & Falafel Plate", "Toasted pita, chicken, falafel and greens", 26000, 1, "doner"),
    ("m31", "r5", "Street Fries", "Golden fries with sumac and sea salt", 8500, 1, "fries"),
    ("m32", "r5", "House Lemonade", "Fresh lemon, lime and mint", 7500, 1, "drink"),
    ("m33", "r5", "Orange Juice", "Freshly squeezed sweet oranges", 9500, 1, "drink"),
    ("m34", "r6", "Buttermilk Chicken", "Crunchy chicken with smoky dipping sauce", 24500, 1, "chicken"),
    ("m35", "r6", "Sticky BBQ Wings", "Six glazed wings with ranch dip", 24000, 1, "chicken"),
    ("m36", "r6", "Crispy Tenders", "Chicken strips, lettuce and honey mustard", 22500, 1, "chicken"),
    ("m37", "r6", "Buffalo Wings", "Hot cayenne glaze and butter", 25500, 1, "chicken"),
    ("m38", "r6", "Crispy Onion Rings", "Sweet onions and garlic dip", 10000, 1, "fries"),
    ("m39", "r6", "Mango Cooler", "Mango, crushed ice, lime", 9000, 1, "drink"),
    ("m40", "r7", "Cappuccino", "Double espresso and silky milk foam", 11000, 1, "coffee"),
    ("m41", "r7", "Double Espresso", "Two shots of house-roasted arabica", 8000, 1, "coffee"),
    ("m42", "r7", "Iced Vanilla Latte", "Espresso, cold milk and vanilla", 13000, 1, "coffee"),
    ("m43", "r7", "Butter Croissant", "Flaky pastry with cultured butter", 9500, 1, "bakery"),
    ("m44", "r7", "Raspberry Cream Cake", "Sponge, raspberries and vanilla cream", 17500, 1, "dessert"),
    ("m45", "r7", "Salted Caramel Sundae", "Vanilla ice cream, caramel and a crisp wafer", 16000, 1, "dessert"),
    ("m46", "r8", "Salmon Roll", "Salmon, cucumber, rice and toasted sesame", 31500, 1, "sushi"),
    ("m47", "r8", "Maki Selection", "A sharing tray of assorted sushi rolls", 54500, 1, "sushi"),
    ("m48", "r8", "Nigiri Set", "Chef’s selection with seasoned sushi rice", 42500, 1, "sushi"),
    ("m49", "r8", "Shoyu Ramen", "Soy broth, noodles, mushrooms, egg and greens", 29500, 1, "ramen"),
    ("m50", "r8", "Spicy Miso Ramen", "Red miso broth, noodles, egg and chilli", 31000, 1, "ramen"),
    ("m51", "r8", "Fruit Iced Tea", "Chilled black tea with seasonal fruit", 9000, 1, "drink"),
]
PHOTOS = ("margherita mushroom lemon bowl garden berry burger fries shake pepperoni bolognese pesto "
          "tiramisu avocado poke acai latte chicken double rings brownie "
          "steak adana shish ribs kofte lemon doner durum pita fries limonata orange crispy wings tenders "
          "buffalo rings mango cappuccino espresso coldbrew croissant cake caramel salmon maki nigiri ramen miso fruittea").split()
OPTIONS = {
    "pizza": {"Chilli flakes": 0, "Extra mozzarella": 3500},
    "pasta": {"Chilli flakes": 0, "Extra parmesan": 2500},
    "dessert": {"Two spoons": 0, "Vanilla ice cream": 4000},
    "bowl": {"Sauce on the side": 0, "Extra avocado": 4500},
    "toast": {"Chilli flakes": 0, "Poached egg": 3500},
    "fruit": {"No granola": 0, "Extra berries": 3500},
    "burger": {"Sauce on the side": 0, "Extra cheddar": 3000, "Pickles": 1000},
    "fries": {"No salt": 0, "Extra dip": 1500},
    "drink": {"No straw": 0, "Large size": 2500},
    "meat": {"No onions": 0, "Extra flatbread": 1800},
    "doner": {"No onions": 0, "Chilli sauce": 0, "Extra meat": 6500},
    "chicken": {"Mild": 0, "Extra dip": 1500},
    "coffee": {"Extra shot": 2500, "Oat milk": 2000},
    "bakery": {"Serve warm": 0, "Strawberry jam": 1500},
    "sushi": {"No wasabi": 0, "Extra soy sauce": 1000},
    "ramen": {"Extra egg": 2500, "Extra noodles": 3500},
    "other": {"Cutlery": 0},
}


def migrate(db):
    db.execute("BEGIN IMMEDIATE")
    for table, additions in {
        "restaurants": {"status": "TEXT NOT NULL DEFAULT 'live'", "cover": "TEXT",
                        "busy_minutes": "INTEGER NOT NULL DEFAULT 0"},
        "menu": {"photo": "TEXT", "stock": "INTEGER", "archived": "INTEGER DEFAULT 0"},
        "tickets": {"note": "TEXT DEFAULT ''"},
    }.items():
        existing = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        for name, kind in additions.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    db.executemany("UPDATE menu SET photo=? WHERE id=? AND photo IS NULL",
                   [(f"/assets/images/{name}.webp", f"m{i}") for i, name in enumerate(PHOTOS, 1)])


def describe(row):
    return dict(row) | {"options": OPTIONS.get(row["category"], OPTIONS["other"]),
                        "available": bool(row["available"] and row["stock"] != 0 and not row["archived"])}


def options_for(item, row):
    choices = item.get("options", [])
    allowed = OPTIONS.get(row["category"], OPTIONS["other"])
    if (not isinstance(choices, list) or any(not isinstance(x, str) or x not in allowed for x in choices)
            or len(set(choices)) != len(choices)):
        raise Problem(400, "invalid_options", "Check your selected extras.")
    return sorted(choices), row["price"] + sum(allowed[c] for c in choices)


def reserve(db, order_id, items):
    for item in items:
        mid, qty = item["menu_item_id"], item["quantity"]
        changed = db.execute("UPDATE menu SET stock=stock-? WHERE id=? AND stock>=?", (qty, mid, qty))
        if changed.rowcount:
            db.execute("INSERT INTO reservations VALUES (?,?,?) ON CONFLICT(order_id,item_id) "
                       "DO UPDATE SET quantity=quantity+excluded.quantity", (order_id, mid, qty))
        elif db.execute("SELECT stock FROM menu WHERE id=?", (mid,)).fetchone()[0] is not None:
            raise Problem(409, "stock_changed", "Stock changed. Review your basket.")


def release(db, order_id):
    for row in db.execute("SELECT * FROM reservations WHERE order_id=?", (order_id,)):
        db.execute("UPDATE menu SET stock=stock+? WHERE id=?", (row["quantity"], row["item_id"]))
    db.execute("DELETE FROM reservations WHERE order_id=?", (order_id,))


def encode_photo(content):
    try:
        if not isinstance(content, str) or len(content) > 400000:
            raise ValueError
        data = base64.b64decode(content, validate=True)
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as photo:
            if photo.width * photo.height > 4000000 or min(photo.size) < 64:
                raise ValueError
            img = ImageOps.exif_transpose(photo).convert("RGB")
            img.thumbnail((960, 960))
            output = io.BytesIO()
            img.save(output, "WEBP", quality=82)
            return output.getvalue()
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise Problem(400, "invalid_photo", "Use a valid food photo at least 64 pixels wide and tall.") from exc


def save_photo(db, content):
    key = hashlib.sha256(content).hexdigest()
    db.execute("INSERT OR IGNORE INTO photos VALUES (?,?)", (key, content))
    return "/api/photos/" + key


def install(app):
    @app.get("/photos/<key>")
    def photo(key):
        with database(app) as db:
            row = db.execute("SELECT content FROM photos WHERE id=?", (identifier(key),)).fetchone()
            if not row:
                raise Problem(404, "photo_missing", "Photo not found.")
            return jsonify(content=base64.b64encode(row[0]).decode())

    @app.get("/catalog")
    def catalog():
        with database(app) as db:
            return jsonify(items=[describe(r) | {"enabled": bool(r["available"])}
                                  for r in db.execute("SELECT * FROM menu WHERE restaurant_id=? ORDER BY rowid", (restaurant_scope(),))],
                           categories=list(OPTIONS))

    @app.post("/catalog")
    def save_product():
        data = body()
        scope = restaurant_scope()
        if data.get("restaurant_id", scope) != scope:
            raise Problem(403, "forbidden", "You can only manage your restaurant.")
        mid = identifier(data["id"]) if "id" in data else "p" + uuid.uuid4().hex
        mode = data.get("action", "save")
        content = encode_photo(data["image"]) if "image" in data else None
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM menu WHERE id=? AND restaurant_id=?", (mid, scope)).fetchone()
            if "id" in data and not current:
                raise Problem(404, "missing_product", "Product not found.")
            if mode in ("archive", "restore") and current:
                db.execute("UPDATE menu SET archived=? WHERE id=?", (mode == "archive", mid))
                return jsonify(id=mid)
            rid = scope
            if (not db.execute("SELECT 1 FROM restaurants WHERE id=?", (rid,)).fetchone()
                    or (current and current["restaurant_id"] != rid)):
                raise Problem(400, "invalid_restaurant", "Select a valid restaurant.")
            category = data.get("category")
            price, stock = data.get("price"), data.get("stock")
            if not isinstance(category, str) or category not in OPTIONS:
                raise Problem(400, "invalid_category", "Select a category.")
            if type(price) is not int or not 1 <= price <= 10000000:
                raise Problem(400, "invalid_price", "Enter a valid positive price.")
            if stock is not None and (type(stock) is not int or not 0 <= stock <= 99999):
                raise Problem(400, "invalid_stock", "Stock must be a whole number between 0 and 99,999.")
            if current and current["stock"] != data.get("previous_stock", current["stock"]):
                raise Problem(409, "stock_changed", "Stock changed. Reopen this item to edit the latest quantity.")
            name = text_field(data.get("name"), "Product name", 2, 64)
            description = text_field(data.get("description"), "Description", 2, 160)
            photo = current["photo"] if current else None
            if content:
                photo = save_photo(db, content)
            if not photo:
                raise Problem(400, "missing_photo", "Choose a photo for this product.")
            db.execute("INSERT INTO menu(id, restaurant_id, name, description, price, available, category, photo, stock) "
                       "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                       "description=excluded.description, price=excluded.price, available=excluded.available, "
                       "category=excluded.category, photo=excluded.photo, stock=excluded.stock",
                       (mid, rid, name, description, price, data.get("available", True) is True, category, photo, stock))
        return jsonify(id=mid)
