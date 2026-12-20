"""Black-box HTTP tests, including process failures and concurrent retries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import base64
import json
from pathlib import Path
import secrets
import sqlite3
import time
import unittest
from tests.support import Stack, ROOT


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack().start()

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def create_order(self, **changes):
        status, result, _ = self.stack.order(**changes)
        self.assertEqual(status, 201, result)
        self.assertEqual(result["order"]["status"], "CONFIRMED")
        return result["order"]

    def test_01_catalogue_and_restaurant_isolation(self):
        status, result, _ = self.stack.api("/api/restaurants", headers={"Cookie": ""})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["restaurants"]), 8)
        for restaurant in result["restaurants"]:
            self.assertEqual(restaurant["delivery_fee"], 2500)
            status, menu, _ = self.stack.api(f"/api/restaurants/{restaurant['id']}/menu", headers={"Cookie": ""})
            self.assertEqual(status, 200)
            self.assertEqual(menu["restaurant"]["delivery_fee"], 2500)
            self.assertEqual(len(menu["items"]), 7 if restaurant["id"] <= "r3" else 6)
            self.assertTrue(all(item["restaurant_id"] == restaurant["id"] for item in menu["items"]))

    def test_02_checkout_uses_authoritative_integer_prices(self):
        order = self.create_order(total=1, items=[{"menu_item_id": "m1", "quantity": 2, "price": 1}])
        self.assertEqual(order["quote"]["subtotal"], 49000)
        self.assertEqual(order["quote"]["delivery_fee"], 2500)
        self.assertEqual(order["quote"]["total"], 51500)
        self.assertEqual(order["quote"]["currency"], "TRY")

    def test_03_complete_workflow(self):
        order_id = self.create_order()["id"]
        for status in ("PREPARING", "READY"):
            code, data, _ = self.stack.api(f"/api/kitchen/{order_id}", "PATCH", {"status": status})
            self.assertEqual(code, 200, data)
        for payload in ({"status": "ASSIGNED", "courier": "Deniz"},
                        {"status": "PICKED_UP"}, {"status": "DELIVERED"}):
            code, data, _ = self.stack.api(f"/api/deliveries/{order_id}", "PATCH", payload)
            self.assertEqual(code, 200, data)
        _, result, _ = self.stack.api(f"/api/orders/{order_id}")
        self.assertEqual(result["order"]["stage"], "DELIVERED")
        self.assertEqual(result["order"]["delivery"]["courier"], "Deniz")
        self.assertEqual(result["warnings"], [])

    def test_04_early_pickup_is_rejected(self):
        order_id = self.create_order()["id"]
        self.stack.api(f"/api/deliveries/{order_id}", "PATCH", {"status": "ASSIGNED", "courier": "Alex"})
        code, error, _ = self.stack.api(f"/api/deliveries/{order_id}", "PATCH", {"status": "PICKED_UP"})
        self.assertEqual(code, 409)
        self.assertEqual(error["error"]["code"], "food_not_ready")
        _, delivery, _ = self.stack.direct("delivery", f"/deliveries/{order_id}")
        self.assertEqual(delivery["status"], "ASSIGNED")

    def test_05_no_skipped_kitchen_transition(self):
        order_id = self.create_order()["id"]
        code, result, _ = self.stack.api(f"/api/kitchen/{order_id}", "PATCH", {"status": "READY"})
        self.assertEqual(code, 409, result)
        _, ticket, _ = self.stack.direct("restaurant", f"/tickets/{order_id}")
        self.assertEqual(ticket["status"], "ACCEPTED")

    def test_06_no_skipped_delivery_transition(self):
        order_id = self.create_order()["id"]
        code, _, _ = self.stack.api(f"/api/deliveries/{order_id}", "PATCH", {"status": "DELIVERED"})
        self.assertEqual(code, 409)

    def test_07_empty_cart(self):
        code, error, _ = self.stack.order(items=[])
        self.assertEqual(code, 400)
        self.assertEqual(error["error"]["code"], "invalid_items")

    def test_08_invalid_quantities(self):
        for quantity in (0, -1, 21, 1.5, True, "2", None):
            with self.subTest(quantity=quantity):
                code, error, _ = self.stack.order(items=[{"menu_item_id": "m1", "quantity": quantity}])
                self.assertEqual(code, 400, error)

    def test_09_explicit_restaurant_scope(self):
        code, result, _ = self.stack.order(items=[{"menu_item_id": "m4", "quantity": 1}])
        self.assertEqual(code, 400)
        self.assertEqual(result["error"]["code"], "item_unavailable")

    def test_mixed_order_blocked(self):
        payload = {"customer": "Casey", "address": "10 Park Avenue",
                   "items": [{"menu_item_id": mid, "quantity": 1} for mid in ("m7", "m4")]}
        headers = {"Idempotency-Key": secrets.token_hex(16)}
        code, data, _ = self.stack.api("/api/orders", "POST", payload, headers)
        self.assertEqual((code, data["error"]["code"]), (400, "mixed_restaurants"))
        self.assertEqual(self.stack.direct("restaurant", "/tickets", "POST", payload | {"order_id":"mixed"})[0], 400)
        self.assertEqual(self.stack.direct("delivery", "/deliveries", "POST",
                         payload | {"order_id":"mixed", "restaurant_ids":["r2","r3"]})[0], 400)
        self.assertEqual(self.stack.api("/api/orders", "POST", payload, headers | {"Cookie":self.stack.cookie})[0], 403)

    def test_10_duplicate_items(self):
        code, _, _ = self.stack.order(items=[{"menu_item_id": "m1", "quantity": 1}] * 2)
        self.assertEqual(code, 400)

    def test_11_invalid_checkout_fields(self):
        for changes in ({"customer": " "}, {"address": "short"}, {"restaurant_id": []}, {"items": [None]},
                        {"items": None}, {"customer": "x" * 61}, {"address": "x" * 201}):
            with self.subTest(changes=changes):
                code, data, _ = self.stack.order(**changes)
                self.assertIn(code, (400, 404), data)

    def test_12_idempotent_checkout(self):
        key = secrets.token_hex(16)
        code, first, _ = self.stack.order(key=key)
        self.assertEqual(code, 201)
        code, second, _ = self.stack.order(key=key)
        self.assertEqual(code, 200)
        self.assertEqual(first["order"]["id"], second["order"]["id"])
        order_id = first["order"]["id"]
        for path, collection in (("/api/kitchen", "tickets"), ("/api/deliveries", "deliveries")):
            _, data, _ = self.stack.api(path)
            self.assertEqual(sum(row["order_id"] == order_id for row in data[collection]), 1)

    def test_13_conflicting_idempotency_key(self):
        key = secrets.token_hex(16)
        self.stack.order(key=key)
        code, error, _ = self.stack.order(key=key, address="Another demo address")
        self.assertEqual(code, 409)
        self.assertEqual(error["error"]["code"], "idempotency_conflict")

    def test_14_concurrent_checkout_is_not_duplicated(self):
        key = secrets.token_hex(16)
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(lambda _: self.stack.order(key=key), range(6)))
        self.assertTrue(all(code in (200, 201) for code, _, _ in responses), responses)
        ids = {result["order"]["id"] for _, result, _ in responses}
        self.assertEqual(len(ids), 1)
        order_id = ids.pop()
        for service, table in (("order", "orders"), ("restaurant", "tickets"), ("delivery", "deliveries")):
            with closing(sqlite3.connect(self.stack.directory / service / f"{service}.sqlite3")) as db, db:
                field = "id" if service == "order" else "order_id"
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE {field}=?", (order_id,)).fetchone()[0], 1)

    def test_15_service_authentication_and_private_routes(self):
        for service, path in (("restaurant", "/restaurants"), ("order", "/orders"), ("delivery", "/deliveries")):
            code, _, _ = self.stack.direct(service, path, authenticated=False)
            self.assertEqual(code, 401)
        for path in ("/api/quote", "/api/tickets", "/api/delivery/deliveries"):
            self.assertEqual(self.stack.api(path)[0], 404)

    def test_16_unknown_resource_and_json_errors(self):
        for path in ("/api/restaurants/missing/menu", "/api/orders/missing"):
            code, body, _ = self.stack.api(path)
            self.assertEqual(code, 404)
            self.assertIn("error", body)
        self.assertEqual(self.stack.api("/api/orders", "POST", [1, 2, 3])[0], 400)

    def test_17_request_id_propagates_across_services(self):
        request_id = "integration-trace-" + secrets.token_hex(4)
        payload = {"customer": "Trace Demo", "address": "Fictional Campus 10", "restaurant_id": "r2",
                   "items": [{"menu_item_id": "m4", "quantity": 1}]}
        code, _, headers = self.stack.api("/api/orders", "POST", payload,
                                        {"Idempotency-Key": secrets.token_hex(16), "X-Request-ID": request_id})
        self.assertEqual(code, 201)
        self.assertEqual({k.lower(): v for k, v in headers.items()}.get("x-request-id"), request_id)
        time.sleep(0.1)
        for service in self.stack.ports:
            self.assertIn(request_id, (self.stack.directory / f"{service}.log").read_text(encoding="utf-8"))

    def test_18_four_processes_three_owned_databases(self):
        self.assertEqual(len({p.pid for p in self.stack.processes.values()}), 4)
        expected = {"restaurant": {"restaurants", "menu", "tickets", "ticket_groups", "cancellations", "photos", "reservations"},
                    "order": {"orders", "users", "sessions", "auth_attempts", "reviews", "favorites", "addresses", "notifications", "owner_reads"},
                    "delivery": {"deliveries", "delivery_routes", "cancellations"}}
        for service, names in expected.items():
            with closing(sqlite3.connect(self.stack.directory / service / f"{service}.sqlite3")) as db, db:
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertEqual(tables, names)
        self.assertFalse((self.stack.directory / "gateway" / "gateway.sqlite3").exists())

    def test_19_malformed_statuses_and_couriers(self):
        order_id = self.create_order()["id"]
        for status in (None, [], {}, 123, "UNKNOWN"):
            for path in (f"/api/kitchen/{order_id}", f"/api/deliveries/{order_id}"):
                with self.subTest(status=status, path=path):
                    self.assertEqual(self.stack.api(path, "PATCH", {"status": status})[0], 400)
        for courier in ([], {}, None, "Unknown"):
            self.assertEqual(self.stack.api(f"/api/deliveries/{order_id}", "PATCH",
                                           {"status": "ASSIGNED", "courier": courier})[0], 400)

    def test_20_duplicate_transitions_are_safe(self):
        order_id = self.create_order()["id"]
        for _ in range(2):
            self.assertEqual(self.stack.api(f"/api/kitchen/{order_id}", "PATCH", {"status": "PREPARING"})[0], 200)
            self.assertEqual(self.stack.api(f"/api/deliveries/{order_id}", "PATCH",
                                           {"status": "ASSIGNED", "courier": "Alex"})[0], 200)
        code, _, _ = self.stack.api(f"/api/deliveries/{order_id}", "PATCH", {"status": "ASSIGNED", "courier": "Deniz"})
        self.assertEqual(code, 409)

    def test_21_static_assets_and_security_headers(self):
        code, html, headers = self.stack.api("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Table & Route", html)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        web = ROOT / "services/gateway/web"
        for asset in web.iterdir():
            if asset.suffix in {".css", ".js", ".svg"}:
                self.assertEqual(self.stack.api("/assets/" + asset.name)[0], 200, asset.name)
        for item in self.stack.api("/api/restaurants/r1/menu")[1]["items"]:
            self.assertEqual(self.stack.api(item["photo"])[0], 200, item["name"])
        for asset, mime in (("images/oven-small.webp", "image/webp"), ("fonts/dm-sans.ttf", "font/ttf")):
            code, _, media = self.stack.api("/assets/" + asset)
            self.assertEqual(code, 200)
            self.assertEqual(media["Content-Type"], mime)
            self.assertIn("public", media["Cache-Control"])
        self.assertEqual(self.stack.api("/api/orders")[2]["Cache-Control"], "no-store")
        self.assertNotIn(self.stack.token.encode(), html)

    def test_22_delivery_failure_isolated_and_recovered(self):
        key = secrets.token_hex(16)
        payload = {"customer": "Casey", "address": "10 Park Avenue",
                   "items": [{"menu_item_id": mid, "quantity": 1} for mid in ("m1", "m2", "m3")]}
        headers = {"Idempotency-Key": key}
        self.stack.stop("delivery")
        try:
            code, pending, _ = self.stack.api("/api/orders", "POST", payload, headers)
            self.assertEqual(code, 202, pending)
            order_id = pending["order"]["id"]
            self.assertEqual(pending["order"]["status"], "PENDING")
            self.assertTrue(pending["warnings"])
            self.assertEqual(self.stack.api("/api/restaurants")[0], 200)
            self.assertEqual(self.stack.api("/api/kitchen")[0], 200)
            _, health, _ = self.stack.api("/api/system")
            self.assertEqual(next(s for s in health["services"] if s["name"] == "delivery")["status"], "unavailable")
            _, detail, _ = self.stack.api("/api/orders/" + order_id)
            self.assertEqual(detail["order"]["stage"], "PENDING")
            self.assertIsNone(detail["order"]["delivery"])
        finally:
            self.stack.start("delivery")
        code, retried, _ = self.stack.api(f"/api/orders/{order_id}/retry", "POST", {})
        self.assertEqual(code, 200, retried)
        self.assertEqual(retried["order"]["id"], order_id)
        self.assertEqual(retried["order"]["status"], "CONFIRMED")
        code, replay, _ = self.stack.api("/api/orders", "POST", payload, headers)
        self.assertEqual(code, 200)
        self.assertEqual(replay["order"]["id"], order_id)
        self.assertEqual(replay["order"]["quote"]["total"], 62000)
        _, board, _ = self.stack.api("/api/kitchen")
        _, routes, _ = self.stack.api("/api/deliveries")
        self.assertEqual(sum(t["order_id"].startswith(order_id) for t in board["tickets"]), 1)
        self.assertEqual(sum(d["order_id"] == order_id for d in routes["deliveries"]), 1)

    def test_23_restaurant_failure_before_checkout_creates_no_order(self):
        _, before, _ = self.stack.api("/api/orders")
        self.stack.stop("restaurant")
        try:
            code, _, _ = self.stack.order()
            self.assertEqual(code, 503)
            self.assertEqual(self.stack.api("/api/deliveries")[0], 200)
            _, after, _ = self.stack.api("/api/orders")
            self.assertEqual(len(before["orders"]), len(after["orders"]))
        finally:
            self.stack.start("restaurant")

    def test_24_restart_preserves_orders(self):
        order_id = self.create_order()["id"]
        self.stack.stop("order")
        self.assertEqual(self.stack.api("/api/restaurants", headers={"Cookie": ""})[0], 200)
        self.stack.start("order")
        code, detail, _ = self.stack.api("/api/orders/" + order_id)
        self.assertEqual(code, 200)
        self.assertEqual(detail["order"]["id"], order_id)
        self.assertEqual(detail["order"]["stage"], "ACCEPTED")


    def register(self):
        data = {"username": "casey-" + secrets.token_hex(5), "password": secrets.token_urlsafe(16)}
        code, result, headers = self.stack.api("/api/auth/register", "POST", data, {"Cookie": ""})
        self.assertEqual(code, 201, result)
        self.assertEqual(result["user"]["role"], "customer")
        self.assertNotIn("token", result)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", headers["Set-Cookie"])
        return data, {"Cookie": headers["Set-Cookie"].split(";")[0]}

    def test_25_roles_session_and_origin(self):
        _, customer = self.register()
        for path in ("/api/system", "/api/deliveries", "/api/kitchen", "/api/admin/catalog", "/api/admin/dashboard"):
            self.assertEqual(self.stack.api(path, headers={"Cookie": ""})[0], 401)
            self.assertEqual(self.stack.api(path, headers=customer)[0], 403)
            self.assertEqual(self.stack.api(path)[0], 200)
        for path in ("/api/kitchen/abc", "/api/deliveries/abc"):
            self.assertEqual(self.stack.api(path, "PATCH", {}, customer)[0], 403)
        self.assertEqual(self.stack.api("/api/orders", headers={"Cookie": ""})[0], 401)
        self.assertEqual(self.stack.api("/api/orders", "POST", {}, {"Cookie": ""})[0], 401)
        self.assertEqual(self.stack.api("/api/auth/register", "POST", {"role": "admin"}, customer)[0], 403)
        self.assertEqual(self.stack.api("/api/auth/logout", "POST", {}, customer | {"Origin": "https://example.org"})[0], 403)
        self.assertNotIn(b'view-kitchen', self.stack.api("/", headers=customer)[1])
        self.assertIn(b'view-kitchen', self.stack.api("/")[1])
        self.assertEqual(self.stack.api("/assets/index.html", headers=customer)[0], 404)
        self.assertEqual(self.stack.api("/api/auth/logout", "POST", {}, customer)[0], 200)
        self.assertEqual(self.stack.api("/api/orders", headers=customer)[0], 401)

    def test_26_ownership_and_cancellation(self):
        _, first = self.register()
        _, second = self.register()
        payload = {"customer": "Casey", "address": "10 Park Avenue", "owner_id": "someone",
                   "items": [{"menu_item_id": item, "quantity": 1} for item in ("m1", "m2")]}
        key = {"Idempotency-Key": secrets.token_hex(16)}
        code, created, _ = self.stack.api("/api/orders", "POST", payload, first | key)
        self.assertEqual(code, 201)
        oid = created["order"]["id"]
        path = "/api/orders/" + oid
        self.assertEqual(self.stack.api("/api/orders", headers=second)[1]["orders"], [])
        for suffix in ("", "/retry", "/cancel"):
            self.assertEqual(self.stack.api(path + suffix, "POST" if suffix else "GET",
                                            {} if suffix else None, second)[0], 404)
        _, other, _ = self.stack.api("/api/orders", "POST", payload, second | key)
        self.assertNotEqual(other["order"]["id"], oid)
        route = "/api/deliveries/" + oid
        self.stack.api(route, "PATCH", {"status": "ASSIGNED", "courier": "Deniz"})
        for suffix in ("/cancel", "/cancel", "/retry"):
            code, result, _ = self.stack.api(path + suffix, "POST", {}, first)
            self.assertEqual(code, 200, result)
            self.assertEqual(result["order"]["status"], "CANCELLED")
        self.assertEqual(self.stack.api(path, headers=first)[1]["order"]["stage"], "CANCELLED")
        self.assertEqual(self.stack.api(route, "PATCH", {"status": "PICKED_UP"})[0], 409)
        self.assertEqual(self.stack.api("/api/kitchen/" + oid, "PATCH", {"status": "PREPARING"})[0], 409)
        for board, collection in (("/api/deliveries", "deliveries"), ("/api/kitchen", "tickets")):
            self.assertFalse(any(row["order_id"].startswith(oid) for row in self.stack.api(board)[1][collection]))

    def test_27_cannot_cancel_after_one_kitchen_starts(self):
        _, customer = self.register()
        data = {"customer": "Anna", "address": "Park Road 8",
                "items": [{"menu_item_id": item, "quantity": 1} for item in ("m1", "m3")]}
        _, created, _ = self.stack.api("/api/orders", "POST", data, customer | {"Idempotency-Key": secrets.token_hex(16)})
        oid = created["order"]["id"]
        self.assertEqual(self.stack.api("/api/kitchen/" + oid, "PATCH", {"status": "PREPARING"})[0], 200)
        self.assertEqual(self.stack.api("/api/orders/" + oid + "/cancel", "POST", {}, customer)[0], 409)
        self.assertEqual(self.stack.api("/api/orders/" + oid, headers=customer)[1]["order"]["stage"], "PREPARING")

    def test_28_cancel_recovers_from_delivery_outage(self):
        oid = self.create_order()["id"]
        self.stack.stop("delivery")
        try:
            self.assertEqual(self.stack.api(f"/api/orders/{oid}/cancel", "POST", {})[0], 202)
            self.assertEqual(self.stack.api(f"/api/orders/{oid}")[1]["order"]["stage"], "CANCELLING")
        finally:
            self.stack.start("delivery")
        self.assertEqual(self.stack.api(f"/api/orders/{oid}/retry", "POST", {})[1]["order"]["status"], "CANCELLED")

    def test_29_registration_and_expiry(self):
        data, customer = self.register()
        self.assertEqual(self.stack.api("/api/auth/register", "POST", data | {"username": data["username"].upper()}, customer)[0], 409)
        self.assertEqual(self.stack.api("/api/auth/register", "POST", data | {"password": "ab"}, customer)[0], 400)
        self.assertEqual(self.stack.api("/api/auth/password", "POST", {"current": data["password"], "password": "ab"}, customer)[0], 400)
        self.assertEqual(self.stack.api("/api/auth/login", "POST", data | {"password": "wrong"}, customer)[0], 401)
        with closing(sqlite3.connect(self.stack.directory / "order/order.sqlite3")) as db, db:
            uid, hashed = db.execute("SELECT id,password_hash FROM users WHERE username=?", (data["username"],)).fetchone()
            self.assertNotIn(data["password"], hashed)
            db.execute("UPDATE sessions SET expires=0 WHERE user_id=?", (uid,))
        self.assertEqual(self.stack.api("/api/orders", headers=customer)[0], 401)

    def test_30_private_profile_and_reviews(self):
        _, owner = self.register()
        _, other = self.register()
        api = self.stack.api
        self.assertEqual(api("/api/admin/catalog", "POST", {}, owner)[0], 403)
        address = {"action": "address", "label": "Office", "address": "42 Maple Street"}
        result = api("/api/profile", "POST", address, owner)[1]
        aid = result["addresses"][0]["id"]
        self.assertEqual(api("/api/profile", "POST", address | {"id": aid}, other)[0], 404)
        fav = {"action": "favorite", "target": "m1", "active": True}
        for _ in range(2):
            self.assertEqual(api("/api/profile", "POST", fav, owner)[1]["favorites"], ["m1"])
        payload = {"customer": "Casey", "address": address["address"], "kitchen_note": "No forks",
                   "delivery_note": "Blue door", "items": [{"menu_item_id": "m1", "quantity": 1,
                                                            "options": ["Extra mozzarella"]}]}
        headers = owner | {"Idempotency-Key": secrets.token_hex(16)}
        order = api("/api/orders", "POST", payload, headers)[1]["order"]
        oid = order["id"]
        self.assertEqual(order["quote"]["total"], 30500)
        review = {"order_id": oid, "item_id": "m1", "rating": 4, "comment": "Good"}
        self.assertEqual(api("/api/reviews", "POST", review, owner)[0], 409)
        for status in ("PREPARING", "READY"):
            self.assertEqual(api("/api/kitchen/" + oid, "PATCH", {"status": status})[0], 200)
        for status in ("ASSIGNED", "PICKED_UP", "DELIVERED"):
            payload = {"status": status, "courier": "Deniz"} if status == "ASSIGNED" else {"status": status}
            self.assertEqual(api("/api/deliveries/" + oid, "PATCH", payload)[0], 200)
        self.assertEqual(api("/api/reviews", "POST", review, other)[0], 404)
        self.assertEqual(api("/api/reviews", "POST", review | {"item_id": "m4"}, owner)[0], 404)
        for expected in (201, 409):
            self.assertEqual(api("/api/reviews", "POST", review, owner)[0], expected)
        self.assertEqual(api("/api/reviews")[1]["ratings"]["m1"]["count"], 1)
        events = api("/api/profile", headers=owner)[1]["events"]
        self.assertEqual(events[0]["message"], "Delivered")
        read = api("/api/profile", "POST", {"action": "read", "id": events[0]["id"]}, owner)[1]
        self.assertTrue(all(event["seen"] for event in read["events"]))
        self.assertEqual(api("/api/profile", headers=other)[1], {"addresses": [], "favorites": [], "events": []})

    def test_31_stock_reservation_and_archive(self):
        api = self.stack.api
        path = "/api/admin/catalog"
        data = {"restaurant_id": "r1", "name": "Test cake", "description": "Chocolate",
                "price": 5000, "stock": 1, "category": "dessert"}
        self.assertEqual(api(path, "POST", data | {"image": "invalid"})[0], 400)
        photo = (ROOT / "services/gateway/web/images/brownie.webp").read_bytes()
        mid = api(path, "POST", data | {"image": base64.b64encode(photo).decode()})[1]["id"]

        def product():
            return next(item for item in api(path)[1]["items"] if item["id"] == mid)

        self.assertEqual(api(product()["photo"])[2]["Content-Type"], "image/webp")
        item = {"menu_item_id": mid, "quantity": 1}
        self.assertEqual(self.stack.order(items=[item | {"expected_price": 1}])[0], 409)
        self.assertEqual(self.stack.order(items=[item | {"options": ["Extra cheddar"]}])[0], 400)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.stack.order(items=[item]), range(2)))
        self.assertEqual(sorted(result[0] for result in results), [201, 409])
        self.assertEqual(product()["stock"], 0)
        self.assertEqual(api(path, "POST", data | {"id": mid, "previous_stock": 1})[0], 409)
        oid = next(r[1]["order"]["id"] for r in results if r[0] == 201)
        for _ in range(2):
            self.assertEqual(api(f"/api/orders/{oid}/cancel", "POST", {})[0], 200)
            self.assertEqual(product()["stock"], 1)
        for action in ("archive", "restore"):
            self.assertEqual(api(path, "POST", {"action": action, "id": mid})[0], 200)
            menu = api("/api/restaurants/r1/menu")[1]["items"]
            self.assertEqual(any(row["id"] == mid for row in menu), action == "restore")
        self.assertEqual(len(api("/api/admin/dashboard")[1]["days"]), 30)


    def test_32_restaurant_admin_boundary(self):
        api = self.stack.api
        code, user, headers = api("/api/auth/login", "POST", self.stack.other_admin, {"Cookie":""})
        self.assertEqual(code, 200)
        self.assertEqual(user["user"]["restaurant_id"], "r2")
        other = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        spoof = {"X-Managed-Restaurant": "r2"}
        def dashboard():
            return api("/api/admin/dashboard", headers=spoof)[1]
        self.assertEqual(api("/api/profile")[0], 403)
        before = dashboard()
        order = self.create_order(restaurant_id="r2", items=[{"menu_item_id":"m4", "quantity":1}])
        oid = order["id"]
        self.assertEqual(before, dashboard())
        for path, field in [("/api/orders","orders"), ("/api/deliveries","deliveries"), ("/api/kitchen","tickets")]:
            key = "id" if field == "orders" else "order_id"
            self.assertNotIn(oid, [row[key] for row in api(path, headers=spoof)[1][field]])
            self.assertIn(oid, [row[key] for row in api(path, headers=other)[1][field]])
        for suffix in ("", "/cancel", "/retry"):
            self.assertEqual(api("/api/orders/"+oid+suffix, "POST" if suffix else "GET", {}, spoof)[0], 404)
        self.assertEqual(api("/api/kitchen/"+oid, "PATCH", {"status":"PREPARING"}, spoof)[0], 404)
        self.assertEqual(api("/api/deliveries/"+oid, "PATCH", {"status":"ASSIGNED","courier":"Deniz"}, spoof)[0], 404)
        self.assertEqual(api("/api/orders/"+oid, headers=other)[1]["order"]["stage"], "ACCEPTED")
        self.assertEqual(api("/api/kitchen/"+oid, "PATCH", {"status":"PREPARING"}, other)[0], 200)
        for path, key in [("/api/admin/catalog", "items"), ("/api/restaurants", "restaurants")]:
            rows = api(path, headers=spoof)[1][key]
            self.assertEqual({r.get("restaurant_id", r["id"]) for r in rows}, {"r1"})
        self.assertEqual(api("/api/restaurants/r2/menu", headers=spoof)[0], 404)
        for action in ("archive","restore","save"):
            self.assertEqual(api("/api/admin/catalog", "POST", {"action":action, "id":"m4"}, spoof)[0], 404)
        self.assertEqual(api("/api/admin/catalog", "POST", {"restaurant_id":"r2"}, spoof)[0], 403)
        self.assertEqual(api("/api/auth/register", "POST", {"restaurant_id":"r1"})[0], 403)


    def test_33_legacy_order_kept_for_buyer(self):
        order = self.create_order()
        oid = order["id"]
        quote = order["quote"] | {"restaurant_id": None, "restaurant_ids": ["r1", "r2"]}
        root = self.stack.directory
        with closing(sqlite3.connect(root / "order/order.sqlite3")) as db, db:
            db.execute("UPDATE orders SET quote=? WHERE id=?", (json.dumps(quote), oid))
        with closing(sqlite3.connect(root / "delivery/delivery.sqlite3")) as db, db:
            db.execute("INSERT INTO delivery_routes VALUES (?,?)", (oid, json.dumps(["r1","r2"])))
        with closing(sqlite3.connect(root / "restaurant/restaurant.sqlite3")) as db, db:
            db.execute("UPDATE tickets SET order_id=? WHERE order_id=?", (oid+"-r1", oid))
            db.execute("INSERT INTO ticket_groups VALUES (?,?)", (oid, oid+"-r1"))
        api = self.stack.api
        self.assertEqual(api("/api/orders/"+oid, headers={"Cookie":self.stack.customer_cookie})[0], 200)
        self.assertEqual(api("/api/orders/"+oid)[0], 404)
        self.assertEqual(api("/api/kitchen/"+oid+"-r1", "PATCH", {"status":"PREPARING"})[0], 404)
        self.assertEqual(api("/api/deliveries/"+oid, "PATCH", {"status":"ASSIGNED","courier":"Deniz"})[0], 404)
        self.assertNotIn(oid, [row["order_id"] for row in api("/api/deliveries")[1]["deliveries"]])
        self.assertNotIn(oid+"-r1", [row["order_id"] for row in api("/api/kitchen")[1]["tickets"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
