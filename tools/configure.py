"""Create a local Docker secret without printing it or overwriting an existing one."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
target = root / ".env"
if target.exists():
    print(".env already exists; left unchanged.")
else:
    with target.open("x", encoding="utf-8") as handle:
        handle.write("SERVICE_TOKEN=" + secrets.token_urlsafe(40) + "\n")
    print("Created local .env. It is excluded from Git and source archives.")
