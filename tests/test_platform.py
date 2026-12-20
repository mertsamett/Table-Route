"""Real HTTP coverage of a platform administrator, restaurant owners and customers."""
import base64
import secrets
import unittest

from tests.support import ROOT, Stack


class PlatformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack().start()

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def setUp(self):
        self.api = self.stack.api
        self.platform = self.login(self.stack.platform)

    def login(self, credentials):
        code, _, headers = self.stack.api("/api/auth/login","POST",credentials,{"Cookie":""})
        self.assertEqual(code, 200)
        return {"Cookie":headers["Set-Cookie"].split(";")[0]}

    def act(self, action, expected=200, **fields):
        status, data, _ = self.api("/api/platform", "POST", {"action":action, **fields}, self.platform)
        self.assertEqual(status, expected, data)
        return data

    def test_boundaries(self):
        for headers, status in [({"Cookie":""},401), ({"Cookie":self.stack.customer_cookie},403),
                                ({"Cookie":self.stack.cookie},403)]:
            for method in ("GET","POST"):
                self.assertEqual(self.api("/api/platform", method, {"action":"archive","id":"r1"}, headers)[0], status)
        self.assertEqual(self.api("/api/auth/register", "POST", {"platform_access":True})[0],403)
        self.assertEqual(self.api("/api/orders",headers=self.platform)[0],403)
        self.assertEqual(self.api("/api/admin/catalog",headers=self.platform)[0],403)
        self.assertEqual(self.api("/api/platform",headers=self.platform)[0],200)
        self.assertNotIn(b'platform.js', self.api("/")[1])
        self.assertIn(b'platform.js', self.api("/",headers=self.platform)[1])
        self.act("disable",404,id="r1",owner_id=self.api("/api/auth/me",headers=self.platform)[1]["user"]["id"])

    def test_busy_estimate_snapshot(self):
        path = "/api/admin/busy"
        customer = {"Cookie":self.stack.customer_cookie}
        for headers in [customer, self.platform]:
            self.assertEqual(self.api(path,"PATCH",{"minutes":15},headers)[0],403)
        for invalid in [True, "5", -5, 121, 2.5]:
            self.assertEqual(self.api(path,"PATCH",{"minutes":invalid})[0],400)
        base = self.api("/api/restaurants")[1]["restaurants"][0]["delivery_minutes"]
        busy = self.api(path,"PATCH",{"minutes":17,"restaurant_id":"r2"})[1]["restaurant"]
        try:
            self.assertEqual((busy["id"],busy["delivery_minutes"]),("r1",base+17))
            self.assertEqual(self.stack.order(expected_minutes=base)[0],409)
            key = secrets.token_hex(16)
            order = self.stack.order(key,expected_minutes=base+17)[1]["order"]
        finally:
            self.assertEqual(self.api(path,"PATCH",{"minutes":0})[1]["restaurant"]["delivery_minutes"],base)
        retry = self.stack.order(key,expected_minutes=base+17)[1]["order"]
        self.assertEqual(retry["id"],order["id"])
        self.assertEqual(retry["quote"]["delivery_minutes"],base+17)
        self.assertEqual(retry["quote"]["busy_minutes"],17)

    def test_owner_inbox_and_anonymous_history(self):
        inbox = "/api/admin/notifications"
        other = self.login(self.stack.other_admin)
        customer = {"Cookie":self.stack.customer_cookie}
        for headers in [customer, self.platform]:
            self.assertEqual(self.api(inbox,headers=headers)[0],403)
        order = self.stack.order()[1]["order"]
        event = self.api(inbox)[1]["events"][0]
        self.assertEqual(event["order_id"],order["id"])
        self.assertFalse(event["seen"])
        self.assertEqual(self.api(inbox,"POST",{"id":event["id"]},other)[0],404)
        self.assertNotIn(order["id"],[n["order_id"] for n in self.api(inbox,headers=other)[1]["events"]])
        self.assertTrue(self.api(inbox,"POST",{"id":event["id"]})[1]["events"][0]["seen"])
        self.assertFalse(self.api("/api/profile",headers=customer)[1]["events"][0]["seen"])
        history = self.api("/api/platform",headers=self.platform)[1]["history"]
        self.assertEqual(set(history[0]),{"ref","restaurant","created_at","total","status","progress"})
        self.assertEqual(history[0]["ref"],order["id"][:8].upper())
        self.assertEqual(history[0]["progress"],"WAITING")

    def test_checkout_recovery_is_private(self):
        key = secrets.token_hex(16)
        order = self.stack.order(key)[1]["order"]
        headers = {"Idempotency-Key":key, "Cookie":self.stack.customer_cookie}
        history = self.api("/api/orders", headers=headers)[1]
        self.assertEqual(history["recovered_order"],order["id"])
        self.assertNotIn(key,str(history))
        self.assertNotIn("recovered_order",self.api("/api/orders",headers={"Idempotency-Key":key})[1])
        headers["Idempotency-Key"] = secrets.token_hex(16)
        self.assertIsNone(self.api("/api/orders",headers=headers)[1]["recovered_order"])

    def test_lifecycle(self):
        photo = base64.b64encode((ROOT/"services/gateway/web/images/brownie.webp").read_bytes()).decode()
        data = dict(name="New Kitchen", cuisine="Desserts", description="Freshly baked", delivery_minutes=20)
        self.act("create",400,**(data | {"delivery_minutes":0}))
        rid = self.act("create",201,**data,image=photo)["id"]
        self.act("create",409,**data)
        self.act("edit",id=rid,**(data | {"name":"New Bakery"}))
        menu = f"/api/restaurants/{rid}/menu"
        guest = {"Cookie":""}
        self.assertEqual(self.api(menu,headers=guest)[0],404)
        self.act("publish",409,id=rid)
        credentials = {"username":"bakery.owner","password":secrets.token_hex(12)}
        uid = self.act("add_owner",201,id=rid,**credentials)["owner_id"]
        self.act("add_owner",409,id=rid,**credentials)
        owner = self.login(credentials)
        self.assertEqual(self.api("/api/restaurants",headers=owner)[1]["restaurants"][0]["status"],"draft")
        self.act("publish",409,id=rid)
        mid = self.api("/api/admin/catalog","POST",dict(name="Cookie",description="Chocolate",
                       image=photo,price=8200,category="dessert"),owner)[1]["id"]
        cart = dict(restaurant_id=rid,items=[{"menu_item_id":mid,"quantity":1}])
        self.assertEqual(self.stack.order(**cart)[0],400)
        self.act("publish",id=rid)
        row = self.api(menu,headers=guest)[1]["restaurant"]
        self.assertEqual(row["name"],"New Bakery")
        self.assertEqual(self.api(row["cover"])[2]["Content-Type"],"image/webp")
        self.act("disable",409,id=rid,owner_id=uid)
        order = self.stack.order(**cart)[1]["order"]
        oid = order["id"]
        self.act("archive",id=rid)
        self.assertEqual(self.api(menu,headers=guest)[0],404)
        self.assertEqual(self.stack.order(**cart)[0],400)
        self.act("disable",409,id=rid,owner_id=uid)
        self.assertEqual(self.api("/api/orders/"+oid,headers=owner)[0],200)
        self.assertEqual(self.api("/api/orders/"+oid+"/cancel","POST",{},owner)[0],200)
        self.act("disable",id=rid,owner_id=uid)
        self.assertEqual(self.api("/api/admin/catalog",headers=owner)[0],401)
        self.assertEqual(self.api("/api/auth/login","POST",credentials,guest)[0],401)
        self.act("enable",id=rid,owner_id=uid)
        self.act("publish",id=rid)
        owner = self.login(credentials)
        self.act("reset",id=rid,owner_id=uid,password=secrets.token_hex(14))
        self.assertEqual(self.api("/api/admin/catalog",headers=owner)[0],401)
        self.assertEqual(self.api("/api/auth/login","POST",credentials,guest)[0],401)
        self.assertEqual(self.api("/api/orders/"+oid,headers={"Cookie":self.stack.customer_cookie})[1]["order"]["status"],"CANCELLED")
        self.stack.stop("restaurant")
        self.stack.start("restaurant")
        self.assertEqual(self.api(menu,headers=guest)[1]["restaurant"]["name"],"New Bakery")
