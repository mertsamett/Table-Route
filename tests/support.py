"""Run the real service processes against isolated temporary databases."""
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def request(base, path, method="GET", data=None, headers=None):
    wire = None if data is None else json.dumps(data).encode()
    req = Request(base + path, data=wire, method=method,
                  headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urlopen(req, timeout=20)
    except HTTPError as error:
        response = error
    with response:
        payload = response.read()
        if "application/json" in response.headers.get("Content-Type", ""):
            payload = json.loads(payload)
        return response.status, payload, dict(response.headers)


class Stack:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="table-route-tests-")
        self.directory = Path(self.temp.name)
        self.token = secrets.token_urlsafe(32)
        self.admin = {"username": "test-admin", "password": secrets.token_urlsafe(16)}
        self.cookie = ""
        self.buyer = {"username":"test-buyer","password":secrets.token_urlsafe(16)}
        self.platform = {"username":"test-platform","password":secrets.token_urlsafe(16)}
        self.other_admin = {"username":"test-manager","password":secrets.token_urlsafe(16)}
        self.processes, self.logs, self.ports = {}, {}, {}
        sockets = []
        try:
            for name in ("restaurant", "order", "delivery", "gateway"):
                sock = socket.socket()
                sock.bind(("127.0.0.1", 0))
                sockets.append(sock)
                self.ports[name] = sock.getsockname()[1]
        finally:
            for sock in sockets:
                sock.close()
        self.base = f"http://127.0.0.1:{self.ports['gateway']}"
        self.env = os.environ | {"SERVICE_TOKEN": self.token, "HOST": "127.0.0.1",
                                "HTTP_TIMEOUT": "1.5", "PYTHONUNBUFFERED": "1"}
        for name in ("restaurant", "order", "delivery"):
            self.env[f"{name.upper()}_URL"] = f"127.0.0.1:{self.ports[name]}"

    def start(self, name=None):
        if name is None:
            try:
                from services.order.accounts import AUTH_SCHEMA, insert_user, password_hash
                import sqlite3
                folder = self.directory / "order"
                folder.mkdir(exist_ok=True)
                with closing(sqlite3.connect(folder / "order.sqlite3")) as db, db:
                    db.executescript(AUTH_SCHEMA)
                    insert_user(db, self.admin["username"], password_hash(self.admin["password"]), "admin", "r1")
                    insert_user(db, self.other_admin["username"], password_hash(self.other_admin["password"]), "admin", "r2")
                    insert_user(db, self.platform["username"], password_hash(self.platform["password"]), "platform")
                    insert_user(db, self.buyer["username"], password_hash(self.buyer["password"]), "customer")
                for service in self.ports:
                    self.start(service)
                code, _, headers = request(self.base, "/api/auth/login", "POST", self.admin)
                assert code == 200, code
                self.cookie = headers["Set-Cookie"].split(";")[0]
                code, _, headers = request(self.base, "/api/auth/login", "POST", self.buyer)
                assert code == 200, code
                self.customer_cookie = headers["Set-Cookie"].split(";")[0]
            except Exception:
                self.close()
                raise
            return self
        handle = (self.directory / f"{name}.log").open("a", encoding="utf-8")
        self.logs[name] = handle
        self.processes[name] = subprocess.Popen(
            [sys.executable, str(ROOT / "service.py"), name, "--port", str(self.ports[name])],
            cwd=ROOT, env=self.env | {"DATA_DIR": str(self.directory / name)},
            stdout=handle, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.processes[name].poll() is not None:
                raise RuntimeError((self.directory / f"{name}.log").read_text(encoding="utf-8"))
            try:
                if request(f"http://127.0.0.1:{self.ports[name]}", "/health")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"{name} did not become healthy.")

    def stop(self, name):
        process = self.processes.pop(name, None)
        if process:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        handle = self.logs.pop(name, None)
        if handle:
            handle.close()

    def close(self):
        for name in list(self.processes):
            self.stop(name)
        # On Windows the venv redirector can exit just before the child closes its log.
        for attempt in range(6):
            try:
                self.temp.cleanup()
                break
            except (PermissionError, NotADirectoryError):
                if os.name != "nt" or attempt == 5:
                    raise
                time.sleep(0.1 * (attempt + 1))

    def api(self, path, method="GET", data=None, headers=None):
        cookie = self.customer_cookie if path == "/api/orders" and method == "POST" else self.cookie
        return request(self.base, path, method, data, {"Cookie": cookie, **(headers or {})})

    def direct(self, service, path, method="GET", data=None, authenticated=True):
        headers = {"X-Service-Token": self.token} if authenticated else {}
        return request(f"http://127.0.0.1:{self.ports[service]}", path, method, data, headers)

    def order(self, key=None, **changes):
        payload = {"customer": "Test Customer", "address": "Demo Campus, Building 10",
                   "restaurant_id": "r1", "items": [{"menu_item_id": "m1", "quantity": 2}]}
        payload.update(changes)
        return self.api("/api/orders", "POST", payload,
                        {"Idempotency-Key": key or secrets.token_hex(16)})
