"""
Supper Club API (Flask + SQLite): accounts, groups, invites, and per-group dinners.

Run:  python server.py        ->  http://localhost:5000
Serves index.html at "/" and a JSON API under "/api".
Signed-in browsers send their session token in an "Authorization: Bearer ..." header.
"""
import json
import re
import secrets
import sqlite3
import unicodedata
from datetime import date, datetime
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash

from setup_db import DB_PATH, init_db

BASE = Path(__file__).parent
app = Flask(__name__)
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")

# Make sure the tables exist. This runs when a web host imports this file,
# not only when you start it yourself with "python server.py".
init_db()


# ---------- errors, database, CORS ----------

class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


@app.errorhandler(ApiError)
def handle_api_error(err):
    return jsonify(error=err.message), err.status


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop("db", None)
    if conn:
        conn.close()


@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    return response


@app.get("/")
def home():
    return send_from_directory(BASE, "index.html")


# ---------- helpers ----------

def current_user():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    row = get_db().execute(
        "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token = ?", (token,)).fetchone()
    if not row:
        raise ApiError("Please sign in", 401)
    return dict(row)


def clean_name(text):
    """Trim the ends and collapse repeated spaces inside a name."""
    return " ".join((text or "").split())


def name_key(text):
    """
    The form two names are compared in. It ignores upper/lower case (including
    accented letters), extra spaces, and look-alike forms such as full-width letters.
    """
    return unicodedata.normalize("NFKC", clean_name(text)).casefold()


def has_hidden_characters(text):
    """True for control characters and invisible ones (like a zero-width space)."""
    return any(unicodedata.category(ch).startswith("C") for ch in text)


def is_member(group_id, user_id):
    return get_db().execute("SELECT 1 FROM club_members WHERE group_id = ? AND user_id = ?",
                            (group_id, user_id)).fetchone() is not None


def require_member(group_id):
    user = current_user()
    if not get_db().execute("SELECT 1 FROM clubs WHERE id = ?", (group_id,)).fetchone():
        raise ApiError("Group not found", 404)
    if not is_member(group_id, user["id"]):
        raise ApiError("You are not in this group", 403)
    return user


def add_request(kind, group_id, from_id, to_id):
    """Create a pending request unless an identical one is already waiting."""
    db = get_db()
    same = db.execute(
        "SELECT 1 FROM requests WHERE kind = ? AND group_id = ? AND from_user_id = ? "
        "AND to_user_id = ? AND status = 'pending'", (kind, group_id, from_id, to_id)).fetchone()
    if not same:
        db.execute("INSERT INTO requests (kind, group_id, from_user_id, to_user_id) VALUES (?, ?, ?, ?)",
                   (kind, group_id, from_id, to_id))


def invite_user(group_id, from_id, username):
    """Invite a user by name. Returns False if no such user exists."""
    row = get_db().execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if not row:
        return False
    if not is_member(group_id, row["id"]):
        add_request("invite", group_id, from_id, row["id"])
    return True


def add_notice(user_id, group_id, kind, text, ref=None):
    """Add a message that stays until the user dismisses it. Repeat reminders are ignored."""
    get_db().execute(
        "INSERT OR IGNORE INTO notices (user_id, group_id, kind, ref, text) VALUES (?, ?, ?, ?, ?)",
        (user_id, group_id, kind, ref, text))


def ensure_monthly_reminders(user_id):
    """
    Give this user one 'add your availability' reminder per group for the current month.
    This runs when they use the app, so no scheduled job is needed on the host.
    (The server's clock decides when a new month starts.)
    """
    today = date.today()
    month_ref, month_name = today.strftime("%Y-%m"), today.strftime("%B")
    db = get_db()
    missing = db.execute(
        "SELECT c.id, c.name FROM club_members m JOIN clubs c ON c.id = m.group_id "
        "WHERE m.user_id = ? AND NOT EXISTS ("
        "  SELECT 1 FROM notices n WHERE n.user_id = m.user_id AND n.group_id = m.group_id "
        "  AND n.kind = 'reminder' AND n.ref = ?)", (user_id, month_ref)).fetchall()
    for row in missing:
        add_notice(user_id, row["id"], "reminder",
                   f"It’s a new month. Add your availability for {month_name}.", month_ref)
    if missing:
        db.commit()


def dinner_to_dict(row):
    dinner = dict(row)
    dinner["attendees"] = json.loads(dinner["attendees"])
    return dinner


def planned_dinner(group_id):
    return get_db().execute("SELECT * FROM dinners WHERE group_id = ? AND status = 'planned'",
                            (group_id,)).fetchone()


# ---------- accounts ----------

def start_session(user_id, username):
    token = secrets.token_urlsafe(32)
    db = get_db()
    db.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))
    db.commit()
    return jsonify(token=token, user={"id": user_id, "username": username})


@app.post("/api/signup")
def signup():
    body = request.json or {}
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if not USERNAME_RE.match(username):
        raise ApiError("Username must be 3-20 letters, numbers, or underscores")
    if len(password) < 6:
        raise ApiError("Password must be at least 6 characters")
    db = get_db()
    try:
        cur = db.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                         (username, generate_password_hash(password)))
    except sqlite3.IntegrityError:
        raise ApiError("That username is taken", 409)
    db.commit()
    return start_session(cur.lastrowid, username)


@app.post("/api/login")
def login():
    body = request.json or {}
    row = get_db().execute("SELECT id, username, password_hash FROM users WHERE username = ?",
                           ((body.get("username") or "").strip(),)).fetchone()
    if not row or not check_password_hash(row["password_hash"], body.get("password") or ""):
        raise ApiError("Wrong username or password", 401)
    return start_session(row["id"], row["username"])


@app.post("/api/logout")
def logout():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    db = get_db()
    db.execute("DELETE FROM sessions WHERE token = ?", (token,))
    db.commit()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    user = current_user()
    ensure_monthly_reminders(user["id"])
    db = get_db()
    waiting = db.execute("SELECT COUNT(*) FROM requests WHERE to_user_id = ? AND status = 'pending'",
                         (user["id"],)).fetchone()[0]
    notices = db.execute("SELECT COUNT(*) FROM notices WHERE user_id = ? AND dismissed = 0",
                         (user["id"],)).fetchone()[0]
    return jsonify(user=user, notifications=waiting + notices)


# ---------- home, search, notifications ----------

@app.get("/api/home")
def home_groups():
    user = current_user()
    rows = get_db().execute(
        "SELECT c.id, c.name, "
        " (SELECT COUNT(*) FROM club_members m WHERE m.group_id = c.id) AS members, "
        " (SELECT date FROM dinners d WHERE d.group_id = c.id AND d.status = 'planned') AS next_dinner "
        "FROM clubs c JOIN club_members cm ON cm.group_id = c.id "
        "WHERE cm.user_id = ? ORDER BY c.name", (user["id"],)).fetchall()
    return jsonify(groups=[dict(r) for r in rows])


@app.get("/api/search")
def search():
    user = current_user()
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify(groups=[], users=[])
    db, like = get_db(), f"%{q}%"

    def status(group_id):
        if is_member(group_id, user["id"]):
            return "member"
        waiting = db.execute("SELECT 1 FROM requests WHERE kind = 'join' AND group_id = ? "
                             "AND from_user_id = ? AND status = 'pending'",
                             (group_id, user["id"])).fetchone()
        return "pending" if waiting else "none"

    groups = [{"id": r["id"], "name": r["name"], "members": r["members"], "status": status(r["id"])}
              for r in db.execute(
                  "SELECT id, name, (SELECT COUNT(*) FROM club_members m WHERE m.group_id = clubs.id) AS members "
                  "FROM clubs WHERE name LIKE ? ORDER BY name LIMIT 20", (like,))]

    users = []
    for r in db.execute("SELECT id, username FROM users WHERE username LIKE ? AND id != ? "
                        "ORDER BY username LIMIT 20", (like, user["id"])):
        their_groups = db.execute(
            "SELECT c.id, c.name FROM clubs c JOIN club_members m ON m.group_id = c.id "
            "WHERE m.user_id = ? ORDER BY c.name", (r["id"],)).fetchall()
        users.append({"username": r["username"],
                      "groups": [{"id": gr["id"], "name": gr["name"], "status": status(gr["id"])}
                                 for gr in their_groups]})
    return jsonify(groups=groups, users=users)


@app.get("/api/notifications")
def notifications():
    user = current_user()
    db = get_db()
    rows = db.execute(
        "SELECT r.id, r.kind, r.group_id, c.name AS group_name, u.username AS from_username "
        "FROM requests r JOIN clubs c ON c.id = r.group_id JOIN users u ON u.id = r.from_user_id "
        "WHERE r.to_user_id = ? AND r.status = 'pending' ORDER BY r.id DESC", (user["id"],)).fetchall()
    notices = db.execute(
        "SELECT n.id, n.kind, n.group_id, c.name AS group_name, n.text, n.created_at "
        "FROM notices n LEFT JOIN clubs c ON c.id = n.group_id "
        "WHERE n.user_id = ? AND n.dismissed = 0 ORDER BY n.id DESC", (user["id"],)).fetchall()
    return jsonify(items=[dict(r) for r in rows], notices=[dict(n) for n in notices])


@app.post("/api/notices/<int:notice_id>/dismiss")
def dismiss_notice(notice_id):
    user = current_user()
    db = get_db()
    done = db.execute("UPDATE notices SET dismissed = 1 WHERE id = ? AND user_id = ?",
                      (notice_id, user["id"]))
    db.commit()
    if done.rowcount == 0:
        raise ApiError("Notice not found", 404)
    return jsonify(ok=True)


@app.post("/api/notices/dismiss_all")
def dismiss_all_notices():
    user = current_user()
    db = get_db()
    db.execute("UPDATE notices SET dismissed = 1 WHERE user_id = ? AND dismissed = 0", (user["id"],))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/notifications/<int:request_id>/respond")
def respond(request_id):
    user = current_user()
    db = get_db()
    row = db.execute("SELECT * FROM requests WHERE id = ? AND to_user_id = ? AND status = 'pending'",
                     (request_id, user["id"])).fetchone()
    if not row:
        raise ApiError("Request not found", 404)
    accept = bool((request.json or {}).get("accept"))
    if accept:
        new_member = user["id"] if row["kind"] == "invite" else row["from_user_id"]
        db.execute("INSERT OR IGNORE INTO club_members VALUES (?, ?)", (row["group_id"], new_member))
    db.execute("UPDATE requests SET status = ? WHERE id = ?",
               ("accepted" if accept else "declined", request_id))
    db.commit()
    return jsonify(ok=True)


# ---------- groups ----------

@app.post("/api/groups")
def create_group():
    user = current_user()
    body = request.json or {}
    name = clean_name(body.get("name"))
    if not 2 <= len(name) <= 40:
        raise ApiError("Group name must be 2-40 characters")
    if has_hidden_characters(name):
        raise ApiError("Group name can't contain hidden or control characters")
    db = get_db()
    # Compare against every existing name in a way that ignores case, spacing, and look-alikes.
    # (The database's own UNIQUE rule below stays as a backstop.)
    if any(name_key(row["name"]) == name_key(name) for row in db.execute("SELECT name FROM clubs")):
        raise ApiError("A group with that name already exists", 409)
    try:
        cur = db.execute("INSERT INTO clubs (name, owner_id) VALUES (?, ?)", (name, user["id"]))
    except sqlite3.IntegrityError:
        raise ApiError("A group with that name already exists", 409)
    group_id = cur.lastrowid
    db.execute("INSERT INTO club_members VALUES (?, ?)", (group_id, user["id"]))
    unknown = [u for u in (body.get("invite") or []) if not invite_user(group_id, user["id"], u)]
    db.commit()
    return jsonify(id=group_id, unknown=unknown)


@app.post("/api/groups/<int:gid>/join")
def request_join(gid):
    user = current_user()
    club = get_db().execute("SELECT owner_id FROM clubs WHERE id = ?", (gid,)).fetchone()
    if not club:
        raise ApiError("Group not found", 404)
    if not is_member(gid, user["id"]):
        add_request("join", gid, user["id"], club["owner_id"])
        get_db().commit()
    return jsonify(ok=True)


@app.post("/api/groups/<int:gid>/invite")
def invite(gid):
    user = require_member(gid)
    username = ((request.json or {}).get("username") or "").strip()
    if not invite_user(gid, user["id"], username):
        raise ApiError("No user with that username", 404)
    get_db().commit()
    return jsonify(ok=True)


@app.get("/api/groups/<int:gid>")
def group_detail(gid):
    require_member(gid)
    db = get_db()
    group = dict(db.execute("SELECT id, name, owner_id FROM clubs WHERE id = ?", (gid,)).fetchone())
    members = [dict(r) for r in db.execute(
        "SELECT u.id, u.username FROM club_members m JOIN users u ON u.id = m.user_id "
        "WHERE m.group_id = ? ORDER BY u.username", (gid,))]
    availability = {}
    for r in db.execute("SELECT user_id, date FROM availability WHERE group_id = ?", (gid,)):
        availability.setdefault(str(r["user_id"]), []).append(r["date"])
    current = planned_dinner(gid)
    ratings = []
    if current:
        ratings = [dict(r) for r in db.execute(
            "SELECT user_id, score FROM ratings WHERE dinner_id = ?", (current["id"],))]
    history = [dinner_to_dict(r) for r in db.execute(
        "SELECT * FROM dinners WHERE group_id = ? AND status = 'completed' ORDER BY date DESC", (gid,))]
    # The 100 most recent group messages, newest first.
    messages = [dict(r) for r in db.execute(
        "SELECT id, user_id, body, created_at FROM messages WHERE group_id = ? "
        "ORDER BY id DESC LIMIT 100", (gid,))]
    return jsonify(group=group, members=members, availability=availability,
                   dinner=dinner_to_dict(current) if current else None,
                   ratings=ratings, history=history, messages=messages)


# ---------- group messages ----------

MESSAGE_MAX = 500


def clean_message(value):
    """Trim a message, allow line breaks, and reject empty, too-long, or control-character text."""
    text = value if isinstance(value, str) else ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if not text:
        raise ApiError("Write something first")
    if len(text) > MESSAGE_MAX:
        raise ApiError(f"Messages can be up to {MESSAGE_MAX} characters")
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\t" for ch in text):
        raise ApiError("That message has characters that can't be sent")
    return text


@app.post("/api/groups/<int:gid>/messages")
def post_message(gid):
    user = require_member(gid)
    body = clean_message((request.json or {}).get("body"))
    db = get_db()
    cur = db.execute("INSERT INTO messages (group_id, user_id, body) VALUES (?, ?, ?)",
                     (gid, user["id"], body))
    db.commit()
    return jsonify(ok=True, id=cur.lastrowid)


@app.delete("/api/groups/<int:gid>/messages/<int:message_id>")
def delete_message(gid, message_id):
    user = require_member(gid)
    db = get_db()
    message = db.execute("SELECT user_id FROM messages WHERE id = ? AND group_id = ?",
                         (message_id, gid)).fetchone()
    if not message:
        raise ApiError("Message not found", 404)
    owner_id = db.execute("SELECT owner_id FROM clubs WHERE id = ?", (gid,)).fetchone()["owner_id"]
    if message["user_id"] != user["id"] and owner_id != user["id"]:
        raise ApiError("You can only delete your own messages", 403)
    db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
    db.commit()
    return jsonify(ok=True)


# ---------- availability and dinners (per group) ----------

@app.put("/api/groups/<int:gid>/availability")
def set_availability(gid):
    user = require_member(gid)
    body = request.json
    db = get_db()
    if body["available"]:
        db.execute("INSERT OR IGNORE INTO availability VALUES (?, ?, ?)", (gid, user["id"], body["date"]))
    else:
        db.execute("DELETE FROM availability WHERE group_id = ? AND user_id = ? AND date = ?",
                   (gid, user["id"], body["date"]))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/groups/<int:gid>/dinner")
def create_dinner(gid):
    require_member(gid)
    if planned_dinner(gid):
        raise ApiError("A dinner is already planned", 409)
    body = request.json
    db = get_db()
    db.execute("INSERT INTO dinners (group_id, date, picker_id, attendees) VALUES (?, ?, ?, ?)",
               (gid, body["date"], body["picker_id"], json.dumps(body["attendees"])))
    db.commit()
    return jsonify(ok=True)


@app.patch("/api/groups/<int:gid>/dinner")
def update_restaurant(gid):
    user = require_member(gid)
    current = planned_dinner(gid)
    if not current:
        raise ApiError("No planned dinner", 404)
    if current["picker_id"] != user["id"]:
        raise ApiError("Only the restaurant picker can change these", 403)

    body = request.json or {}
    changes = {}
    for field, label, limit in (("restaurant", "Restaurant", 80), ("city", "City", 60)):
        if field in body:
            value = clean_name(body[field])
            if len(value) > limit:
                raise ApiError(f"{label} must be {limit} characters or fewer")
            if has_hidden_characters(value):
                raise ApiError(f"{label} can't contain hidden or control characters")
            changes[field] = value
    if changes:
        db = get_db()
        db.execute("UPDATE dinners SET restaurant = ?, city = ? WHERE id = ?",
                   (changes.get("restaurant", current["restaurant"]),
                    changes.get("city", current["city"]), current["id"]))
        db.commit()
    return jsonify(ok=True)


@app.post("/api/groups/<int:gid>/dinner/rating")
def rate_dinner(gid):
    user = require_member(gid)
    current = planned_dinner(gid)
    score = (request.json or {}).get("score")
    if not current:
        raise ApiError("No planned dinner", 404)
    if not isinstance(score, int) or not 1 <= score <= 5:
        raise ApiError("Rating must be 1 to 5")
    db = get_db()
    db.execute("INSERT OR REPLACE INTO ratings VALUES (?, ?, ?)", (current["id"], user["id"], score))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/groups/<int:gid>/dinner/close")
def close_dinner(gid):
    require_member(gid)
    current = planned_dinner(gid)
    if not current:
        raise ApiError("No planned dinner", 404)
    db = get_db()
    average = db.execute("SELECT AVG(score) FROM ratings WHERE dinner_id = ?", (current["id"],)).fetchone()[0]
    db.execute("UPDATE dinners SET status = 'completed', rating = ?, "
               "restaurant = COALESCE(NULLIF(restaurant, ''), 'Unknown') WHERE id = ?",
               (round(average, 1) if average else None, current["id"]))
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/groups/<int:gid>/dinner")
def cancel_dinner(gid):
    user = require_member(gid)
    current = planned_dinner(gid)
    if current:
        db = get_db()
        # Tell everyone else in the group. The notice stays until they dismiss it.
        when = datetime.strptime(current["date"], "%Y-%m-%d")
        text = f"{user['username']} cancelled the dinner planned for {when:%A, %B} {when.day}."
        for row in db.execute("SELECT user_id FROM club_members WHERE group_id = ? AND user_id != ?",
                              (gid, user["id"])).fetchall():
            add_notice(row["user_id"], gid, "cancelled", text)
        db.execute("DELETE FROM ratings WHERE dinner_id = ?", (current["id"],))
        db.execute("DELETE FROM dinners WHERE id = ?", (current["id"],))
        db.commit()
    return jsonify(ok=True)


if __name__ == "__main__":
    # Only used when you run it yourself. A web host runs the "app" object directly.
    # debug=False keeps the developer console off, so it is safe on a network.
    app.run(host="0.0.0.0", port=5000, debug=False)
