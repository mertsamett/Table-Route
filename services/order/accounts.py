"""Account and session data live with the order service. Only the local CLI creates platform administrators."""
import hashlib
import re
import secrets
import time
import unicodedata

from flask import jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from common.platform import Problem, body, database

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, username TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','admin')), restaurant_id TEXT,
 platform_access INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions (
 digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS auth_attempts (source TEXT NOT NULL, stamp INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS auth_window ON auth_attempts(stamp);
"""
SESSION_TTL = 12 * 60 * 60


def password_hash(value):
    if not isinstance(value, str) or not 3 <= len(value) <= 128 or not value.strip():
        raise Problem(400, "invalid_password", "Use a password with 3 to 128 characters.")
    return generate_password_hash(value, method="scrypt:32768:8:3")


def username(value):
    name = unicodedata.normalize("NFKC", value.strip()) if isinstance(value, str) else ""
    if not re.fullmatch(r"[\w.-]{3,32}", name) or not any(c.isalnum() for c in name):
        raise Problem(400, "invalid_username", "Use 3–32 letters, numbers, dots, hyphens or underscores.")
    return name


def migrate_accounts(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    if "platform_access" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN platform_access INTEGER NOT NULL DEFAULT 0")
    if "enabled" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
    if "restaurant_id" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN restaurant_id TEXT")
        # Only the original local administrator has a known default assignment.
        db.execute("UPDATE users SET restaurant_id='r1' WHERE role='admin' AND name_key='admin'")


def insert_user(db, name, hashed, role, restaurant_id=None):
    if role == "admin" and not re.fullmatch(r"r[1-9][0-9]{0,12}", restaurant_id or ""):
        raise Problem(400, "invalid_assignment", "Select a restaurant for the administrator.")
    if role != "admin":
        restaurant_id = None
    user = {"id": secrets.token_hex(16), "username": name, "role": role, "restaurant_id": restaurant_id}
    # Keep the original two-value SQLite CHECK and store the privileged grant separately.
    cursor = db.execute("INSERT OR IGNORE INTO users "
                        "(id,username,name_key,password_hash,role,restaurant_id,platform_access) VALUES (?,?,?,?,?,?,?)",
                        (user["id"], name, name.casefold(), hashed, "admin" if role == "platform" else role,
                         restaurant_id, role == "platform"))
    if not cursor.rowcount:
        raise Problem(409, "username_taken", "That username is taken. Try a different one.")
    return user


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session_key():
    return digest(request.headers.get("X-Session", ""))


def identity(row):
    user = {key: row[key] for key in ("id", "username", "role", "restaurant_id")}
    if row["role"] == "admin" and row["platform_access"] and row["restaurant_id"] is None:
        user["role"] = "platform"
    elif row["role"] == "admin" and not row["restaurant_id"]:
        raise Problem(403, "unassigned", "An owner needs a restaurant assignment.")
    return user


def current_user(app):
    with database(app) as db:
        row = db.execute("SELECT u.id, u.username, u.role, u.restaurant_id, u.platform_access FROM sessions s JOIN users u ON u.id=s.user_id "
                         "WHERE u.enabled=1 AND s.digest=? AND s.expires>?", (session_key(), time.time())).fetchone()
    if not row:
        raise Problem(401, "login_required", "Please sign in to continue.")
    return identity(row)


def start_session(db, user):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?", (now, session_key()))
    db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), user["id"], now + SESSION_TTL))
    return jsonify(user=user, token=token, max_age=SESSION_TTL)


def install_auth(app):
    dummy = password_hash(secrets.token_hex(16))

    def limit():
        source = digest(request.headers.get("X-Client-IP", "local"))
        now = int(time.time())
        with database(app) as db:
            db.execute("DELETE FROM auth_attempts WHERE stamp<=?", (now - 300,))
            attempts = db.execute("SELECT count(*) FROM auth_attempts WHERE source=?", (source,)).fetchone()[0]
            if attempts >= 20:
                raise Problem(429, "rate_limited", "Too many attempts. Try again in five minutes.")
            db.execute("INSERT INTO auth_attempts VALUES (?,?)", (source, now))

    @app.get("/auth/me")
    def me():
        return jsonify(user=current_user(app))

    @app.post("/auth/register")
    def register():
        limit()
        data = body()
        if any(key in data for key in ("role", "is_admin", "restaurant_id", "platform_access", "enabled")):
            raise Problem(403, "forbidden", "Account permissions cannot be selected.")
        name = username(data.get("username"))
        hashed = password_hash(data.get("password"))
        with database(app) as db:
            user = insert_user(db, name, hashed, "customer")
            return start_session(db, user), 201

    @app.post("/auth/login")
    def login():
        limit()
        data = body()
        name = username(data.get("username"))
        password = data.get("password")
        with database(app) as db:
            row = db.execute("SELECT * FROM users WHERE name_key=?", (name.casefold(),)).fetchone()
            if (not isinstance(password, str) or len(password) > 128 or
                    not check_password_hash(row["password_hash"] if row else dummy, password) or not row or not row["enabled"]):
                raise Problem(401, "invalid_credentials", "Incorrect username or password.")
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM users WHERE id=? AND password_hash=? AND enabled=1",
                              (row["id"], row["password_hash"])).fetchone():
                raise Problem(401, "credentials_changed", "Please sign in again.")
            return start_session(db, identity(row))

    @app.post("/auth/password")
    def change_password():
        user = current_user(app)
        limit()
        data = body()
        current = data.get("current")
        with database(app) as db:
            row = db.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
            if not isinstance(current, str) or not check_password_hash(row[0], current):
                raise Problem(400, "invalid_password", "Your current password is incorrect.")
            if current == data.get("password"):
                raise Problem(400, "unchanged_password", "Choose a different password.")
            updated = db.execute("UPDATE users SET password_hash=? WHERE id=? AND password_hash=?",
                                 (password_hash(data.get("password")), user["id"], row[0]))
            if not updated.rowcount:
                raise Problem(409, "credentials_changed", "Please sign in again.")
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            return start_session(db, user)

    @app.post("/auth/logout")
    def logout():
        with database(app) as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (session_key(),))
        return jsonify(user=None)


if __name__ == "__main__":
    import argparse
    import getpass
    import os
    import sqlite3
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Create an administrator in the Order database")
    parser.add_argument("username")
    access = parser.add_mutually_exclusive_group(required=True)
    access.add_argument("--restaurant", help="Owner restaurant ID, for example r1")
    access.add_argument("--platform", action="store_true", help="Create a platform administrator")
    parser.add_argument("--directory", type=Path, default=Path(os.environ.get("DATA_DIR", "runtime/order")))
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    try:
        admin = username(args.username)
        password = getpass.getpass("New admin password (3–128 characters): ")
        if password != getpass.getpass("Repeat password: "):
            raise SystemExit("Passwords did not match.")
        with sqlite3.connect(args.directory / "order.sqlite3") as conn:
            conn.executescript(AUTH_SCHEMA)
            migrate_accounts(conn)
            insert_user(conn, admin, password_hash(password), "platform" if args.platform else "admin", args.restaurant)
    except Problem as error:
        raise SystemExit(error.message) from error
    print("Administrator created.")
