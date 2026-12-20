"""Public listings and private restaurant lifecycle operations."""
from flask import jsonify
from common.platform import Problem, body, database, identifier, text_field
from services.restaurant.catalog import encode_photo, save_photo

# A restaurant can use its own cover or the first available dish photo.
LISTINGS = """SELECT r.*,
 (SELECT count(*) FROM menu WHERE restaurant_id=r.id AND archived=0) AS products,
 (SELECT count(*) FROM menu WHERE restaurant_id=r.id AND archived=0 AND available=1
  AND (stock IS NULL OR stock>0)) AS sellable,
 (SELECT photo FROM menu WHERE restaurant_id=r.id AND archived=0
  ORDER BY (available=1 AND (stock IS NULL OR stock>0)) DESC,rowid LIMIT 1) AS sample
 FROM restaurants r"""


def install(app, fee):
    @app.get("/directory")
    def directory():
        with database(app) as db:
            return jsonify(restaurants=[dict(row) for row in db.execute(LISTINGS+" ORDER BY r.rowid")])

    @app.post("/directory")
    def update_directory():
        data = body()
        action = data.get("action")
        if action not in ("create","edit","publish","archive"):
            raise Problem(400, "action", "Choose a valid listing operation.")
        photo = encode_photo(data["image"]) if "image" in data else None
        with database(app) as db:
            db.execute("BEGIN IMMEDIATE")
            if action == "create":
                rid = "r" + str(db.execute("SELECT coalesce(max(cast(substr(id,2) as integer)),0)+1 FROM restaurants").fetchone()[0])
            else:
                rid = identifier(data.get("id"))
                row = db.execute(LISTINGS+" WHERE r.id=?", (rid,)).fetchone()
                if not row:
                    raise Problem(404, "not_found", "Restaurant not found.")
                if action in ("publish","archive"):
                    if action == "publish" and not row["sellable"]:
                        raise Problem(409, "empty", "The owner must add an available menu item first.")
                    db.execute("UPDATE restaurants SET status=? WHERE id=?",
                               ("live" if action=="publish" else "archived", rid))
                    return jsonify(id=rid)
            name = " ".join(text_field(data.get("name"), "Name", 2, 50).split())
            cuisine = text_field(data.get("cuisine"), "Cuisine", 2, 48)
            description = text_field(data.get("description"), "Description", 2, 180)
            minutes = data.get("delivery_minutes")
            if type(minutes) is not int or not 5 <= minutes <= 120:
                raise Problem(400, "minutes", "Enter a delivery time from 5 to 120 minutes.")
            names = db.execute("SELECT name FROM restaurants WHERE id!=?", (rid,))
            if any(r[0].casefold() == name.casefold() for r in names):
                raise Problem(409, "duplicate_name", "That restaurant name is already in use.")
            cover = save_photo(db, photo) if photo else None
            db.execute("INSERT INTO restaurants(id,name,cuisine,description,delivery_minutes,delivery_fee,status,cover) "
                       "VALUES (?,?,?,?,?,?,'draft',?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                       "cuisine=excluded.cuisine,description=excluded.description,delivery_minutes=excluded.delivery_minutes, "
                       "cover=coalesce(excluded.cover,restaurants.cover)", (rid,name,cuisine,description,minutes,fee,cover))
            return jsonify(id=rid), 201 if action=="create" else 200
