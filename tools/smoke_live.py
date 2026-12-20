"""Read-only checks against a running local or deployed gateway."""
import argparse
import json
from urllib.request import urlopen

parser = argparse.ArgumentParser()
parser.add_argument("url", help="Gateway URL, for example https://your-app.onrender.com")
args = parser.parse_args()
base = args.url.rstrip("/")
for path in ("/health", "/health/ready", "/api/restaurants"):
    with urlopen(base + path, timeout=30) as response:
        data = json.load(response)
        assert response.status == 200
    if path == "/health/ready":
        assert data["status"] == "ok", data
    if path == "/api/restaurants":
        assert isinstance(data["restaurants"], list) and all(r["id"] and r["name"] for r in data["restaurants"]), data
    print("PASS", path)
print("Gateway and all three domain services are reachable.")
