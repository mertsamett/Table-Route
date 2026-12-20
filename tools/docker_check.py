"""Verify the real Compose deployment, including an independent service restart."""
import json
import getpass
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.support import request

BASE = "http://127.0.0.1:8080"


def compose(*args):
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True, text=True)


def wait_healthy():
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            _, result, _ = request(BASE, "/health/ready")
            if result.get("status") == "ok":
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError("The Compose services did not recover.")


def main():
    credentials = {"username": os.environ.get("TR_ADMIN_USER") or input("Admin username: "),
                   "password": os.environ.get("TR_ADMIN_PASSWORD") or getpass.getpass("Admin password: ")}
    code, result, headers = request(BASE, "/api/auth/login", "POST", credentials)
    if code != 200 or result["user"]["role"] != "admin":
        raise SystemExit("An administrator account is required.")
    cookie = headers["Set-Cookie"].split(";")[0]

    rid = result["user"]["restaurant_id"]
    buyer = {"username": "check-"+secrets.token_hex(6), "password": secrets.token_urlsafe(16)}
    code, _, headers = request(BASE, "/api/auth/register", "POST", buyer)
    assert code == 201
    buyer_cookie = headers["Set-Cookie"].split(";")[0]

    def api(path, method="GET", data=None, headers=None):
        actor = buyer_cookie if path == "/api/orders" and method == "POST" else cookie
        return request(BASE, path, method, data, {"Cookie": actor, **(headers or {})})

    checks = []
    wait_healthy()
    checks.append("Four built containers are reachable through the gateway")
    item = next(row for row in api("/api/restaurants/"+rid+"/menu")[1]["items"] if row["available"])
    payload = {"customer": "Docker Demo", "address": "Fictional Campus, Building 10",
               "restaurant_id": rid, "items": [{"menu_item_id": item["id"], "quantity": 1}]}
    key = secrets.token_hex(16)
    compose("stop", "delivery")
    try:
        code, result, _ = api("/api/orders", "POST", payload, {"Idempotency-Key": key})
        assert code == 202, result
        order_id = result["order"]["id"]
        assert result["order"]["status"] == "PENDING"
        assert api("/api/restaurants")[0] == 200
        assert api("/api/kitchen")[0] == 200
        checks.append("Stopping only Delivery leaves Restaurant and Order operational; checkout is durably pending")
    finally:
        compose("start", "delivery")
    wait_healthy()
    code, result, _ = api(f"/api/orders/{order_id}/retry", "POST", {})
    assert code == 200 and result["order"]["id"] == order_id and result["order"]["status"] == "CONFIRMED", result
    code, replay, _ = api("/api/orders", "POST", payload, {"Idempotency-Key": key})
    assert code == 200 and replay["order"]["id"] == order_id
    checks.append("Restart and retry confirm the same order without duplicates")
    for status in ("PREPARING", "READY"):
        assert api(f"/api/kitchen/{order_id}", "PATCH", {"status": status})[0] == 200
    for data in ({"status": "ASSIGNED", "courier": "Jordan"}, {"status": "PICKED_UP"}, {"status": "DELIVERED"}):
        assert api(f"/api/deliveries/{order_id}", "PATCH", data)[0] == 200
    assert api(f"/api/orders/{order_id}")[1]["order"]["stage"] == "DELIVERED"
    checks.append("Full checkout-to-delivery journey succeeds in Linux containers")
    compose("restart", "order")
    wait_healthy()
    assert api(f"/api/orders/{order_id}")[1]["order"]["stage"] == "DELIVERED"
    checks.append("Order container restart preserves its data and composed delivery state")
    api("/api/auth/logout", "POST", {})
    summary = {"executed_at": datetime.now(timezone.utc).isoformat(), "successful": True, "checks": checks}
    (ROOT / "artifacts").mkdir(exist_ok=True)
    (ROOT / "artifacts" / "docker-results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
