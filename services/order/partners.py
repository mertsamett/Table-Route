"""Platform operations. Restaurant owns listings, Order owns access grants."""
from flask import jsonify, request
from common.platform import Problem, body, call, database, identifier
from services.order.accounts import current_user, insert_user, password_hash, username
from services.order.customer import SINGLE_RESTAURANT, add_progress


def owners(db):
    return [dict(r) for r in db.execute(
        "SELECT id,username,restaurant_id,enabled FROM users WHERE role='admin' "
        "AND platform_access=0 AND restaurant_id IS NOT NULL ORDER BY name_key")]


def install(app):
    @app.route("/platform", methods=["GET", "POST"])
    def platform():
        if current_user(app)["role"] != "platform":
            raise Problem(403, "forbidden", "Platform administrator access is required.")
        if request.method == "GET":
            result, _ = call("restaurant", "GET", "/directory")
            with database(app) as db:
                result["owners"] = owners(db)
                counts = dict(db.execute(
                    "SELECT json_extract(quote,'$.restaurant_id'), count(*) FROM orders "
                    "WHERE status='CONFIRMED' AND coalesce(json_array_length(quote,'$.restaurant_ids'),1)=1 "
                    "GROUP BY 1"))
                history = [dict(row) for row in db.execute(
                    "SELECT id,created_at,status,json_extract(quote,'$.restaurant_name') AS restaurant, "
                    "json_extract(quote,'$.total') AS total FROM orders WHERE status!='REJECTED' "
                    "ORDER BY created_at DESC,rowid DESC LIMIT 100")]
            add_progress(app, history)
            for order in history:
                order["ref"] = order.pop("id")[:8].upper()
            result["history"] = history
            for shop in result["restaurants"]:
                shop["orders"] = counts.get(shop["id"], 0)
            return jsonify(result)

        data = body()
        action = data.get("action")
        if action in ("create", "edit"):
            # Do not forward account credentials to the catalogue.
            payload = {k: data[k] for k in ("action","id","name","cuisine","description","delivery_minutes","image") if k in data}
            result, status = call("restaurant", "POST", "/directory", payload, timeout=10)
            return jsonify(result), status
        if action not in ("publish","archive","add_owner","disable","enable","reset"):
            raise Problem(400, "action", "Choose a valid operation.")
        rid = identifier(data.get("id"))
        hashed = password_hash(data.get("password")) if action in ("add_owner","reset") else None
        with database(app) as db:
            # Serialize listing transitions with changes to the last owner's access.
            db.execute("BEGIN IMMEDIATE")
            directory, _ = call("restaurant", "GET", "/directory")
            shop = next((r for r in directory["restaurants"] if r["id"] == rid), None)
            if not shop:
                raise Problem(404, "not_found", "Restaurant not found.")
            staff = [u for u in owners(db) if u["restaurant_id"] == rid]
            active = sum(u["enabled"] for u in staff)
            if action in ("archive","publish"):
                if action == "publish" and not active:
                    raise Problem(409, "no_owner", "Assign an active owner before publishing.")
                if action == "archive" and db.execute(
                        f"SELECT 1 FROM orders WHERE status='PENDING' AND {SINGLE_RESTAURANT} LIMIT 1", (rid,)).fetchone():
                    raise Problem(409, "pending", "Resolve pending orders before archiving.")
                result, _ = call("restaurant", "POST", "/directory", {"id":rid,"action":action})
                return jsonify(result)
            if action == "add_owner":
                user = insert_user(db, username(data.get("username")), hashed, "admin", rid)
                return jsonify(id=rid, owner_id=user["id"]), 201
            uid = identifier(data.get("owner_id"))
            member = next((u for u in staff if u["id"] == uid), None)
            if not member:
                raise Problem(404, "not_found", "Owner not found for this restaurant.")
            if action == "disable" and member["enabled"] and active == 1:
                if shop["status"] == "live":
                    raise Problem(409, "last_owner", "Add another owner or archive the restaurant first.")
                delivery, _ = call("delivery", "GET", "/outstanding/" + rid)
                if delivery["count"] or db.execute(
                        f"SELECT 1 FROM orders WHERE status='PENDING' AND {SINGLE_RESTAURANT} LIMIT 1", (rid,)).fetchone():
                    raise Problem(409, "outstanding", "Keep an owner until open deliveries are complete.")
            if action == "reset":
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed, uid))
            else:
                db.execute("UPDATE users SET enabled=? WHERE id=?", (action=="enable", uid))
            if action != "enable":
                db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            return jsonify(id=rid, owner_id=uid)
