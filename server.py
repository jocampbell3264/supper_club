"""
Supper Club API (Flask + SQLite): accounts, groups, invites, and per-group dinners.

Run:  python server.py        ->  http://localhost:5000
Serves index.html at "/" and a JSON API under "/api".
Signed-in browsers send their session token in an "Authorization: Bearer ..." header.
"""
import json
import random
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
MIN_ATTENDEES = 3          # a planned dinner is cancelled if fewer people than this remain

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


def owner_of(group_id):
    return get_db().execute("SELECT owner_id FROM clubs WHERE id = ?", (group_id,)).fetchone()["owner_id"]


def nice_date(iso):
    """'2026-12-19' -> 'Saturday, December 19'"""
    when = datetime.strptime(iso, "%Y-%m-%d")
    return f"{when:%A, %B} {when.day}"


def cancel_planned_dinner(group_id, dinner, text, notify_ids):
    """Delete the planned dinner and leave a notice (that stays until dismissed) for each person."""
    db = get_db()
    for user_id in notify_ids:
        add_notice(user_id, group_id, "cancelled", text)
    db.execute("DELETE FROM ratings WHERE dinner_id = ?", (dinner["id"],))
    db.execute("DELETE FROM dinners WHERE id = ?", (dinner["id"],))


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
        "SELECT c.id, c.name, c.is_public, "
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
                  "FROM clubs WHERE name LIKE ? AND is_public = 1 ORDER BY name LIMIT 20", (like,))]

    users = []
    for r in db.execute("SELECT id, username FROM users WHERE username LIKE ? AND id != ? "
                        "ORDER BY username LIMIT 20", (like, user["id"])):
        their_groups = db.execute(
            "SELECT c.id, c.name FROM clubs c JOIN club_members m ON m.group_id = c.id "
            "WHERE m.user_id = ? AND c.is_public = 1 ORDER BY c.name", (r["id"],)).fetchall()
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
        cur = db.execute("INSERT INTO clubs (name, owner_id, is_public) VALUES (?, ?, ?)",
                         (name, user["id"], 0 if body.get("is_public") is False else 1))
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
    club = get_db().execute("SELECT owner_id, is_public FROM clubs WHERE id = ?", (gid,)).fetchone()
    if not club:
        raise ApiError("Group not found", 404)
    if not club["is_public"] and not is_member(gid, user["id"]):
        raise ApiError("This group is private. You can only join if a member invites you.", 403)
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


@app.post("/api/groups/<int:gid>/owner")
def change_owner(gid):
    user = require_member(gid)
    if owner_of(gid) != user["id"]:
        raise ApiError("Only the group owner can do this", 403)
    new_owner = (request.json or {}).get("user_id")
    if not isinstance(new_owner, int) or new_owner == user["id"]:
        raise ApiError("Choose another member")
    if not is_member(gid, new_owner):
        raise ApiError("That person isn't in this group")
    db = get_db()
    db.execute("UPDATE clubs SET owner_id = ? WHERE id = ?", (new_owner, gid))
    # Join requests that were waiting for the old owner now go to the new one.
    db.execute("UPDATE requests SET to_user_id = ? WHERE group_id = ? AND kind = 'join' "
               "AND status = 'pending' AND to_user_id = ?", (new_owner, gid, user["id"]))
    add_notice(new_owner, gid, "owner", f"{user['username']} made you the owner of this group.")
    db.commit()
    return jsonify(ok=True)


@app.patch("/api/groups/<int:gid>")
def update_group(gid):
    user = require_member(gid)
    if owner_of(gid) != user["id"]:
        raise ApiError("Only the group owner can do this", 403)
    is_public = (request.json or {}).get("is_public")
    if not isinstance(is_public, bool):
        raise ApiError("Choose public or private")
    db = get_db()
    db.execute("UPDATE clubs SET is_public = ? WHERE id = ?", (1 if is_public else 0, gid))
    db.commit()
    return jsonify(ok=True)


@app.get("/api/groups/<int:gid>")
def group_detail(gid):
    require_member(gid)
    db = get_db()
    group = dict(db.execute("SELECT id, name, owner_id, is_public FROM clubs WHERE id = ?", (gid,)).fetchone())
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
    # Names for everyone who shows up in messages or history, even if they have since left the group.
    seen = {m["user_id"] for m in messages} | {h["picker_id"] for h in history}
    for h in history:
        seen.update(h["attendees"])
    names = {}
    if seen:
        marks = ",".join("?" * len(seen))
        names = {str(r["id"]): r["username"] for r in db.execute(
            f"SELECT id, username FROM users WHERE id IN ({marks})", tuple(seen))}
    # Messages from other people that this user hasn't opened the Messages tab for yet.
    me = current_user()["id"]
    unread = db.execute(
        "SELECT COUNT(*) FROM messages WHERE group_id = ? AND user_id != ? AND id > "
        "COALESCE((SELECT last_id FROM message_reads WHERE group_id = ? AND user_id = ?), 0)",
        (gid, me, gid, me)).fetchone()[0]
    return jsonify(group=group, members=members, availability=availability,
                   dinner=dinner_to_dict(current) if current else None,
                   ratings=ratings, history=history, messages=messages, unread_messages=unread, names=names)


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


@app.post("/api/groups/<int:gid>/messages/read")
def mark_messages_read(gid):
    """Remember that this user has now seen everything posted so far."""
    user = require_member(gid)
    db = get_db()
    db.execute(
        "INSERT INTO message_reads (group_id, user_id, last_id) "
        "VALUES (?, ?, COALESCE((SELECT MAX(id) FROM messages WHERE group_id = ?), 0)) "
        "ON CONFLICT (group_id, user_id) DO UPDATE SET last_id = excluded.last_id",
        (gid, user["id"], gid))
    db.commit()
    return jsonify(ok=True)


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


# ---------- removing people from a group ----------

def remove_from_group(gid, user_id, username, what_happened):
    """Take someone out of a group and clean up what they leave behind. The caller commits."""
    db = get_db()
    drop_from_dinner(gid, user_id, username, what_happened)
    db.execute("DELETE FROM availability WHERE group_id = ? AND user_id = ?", (gid, user_id))
    db.execute("DELETE FROM message_reads WHERE group_id = ? AND user_id = ?", (gid, user_id))
    db.execute("UPDATE requests SET status = 'declined' WHERE group_id = ? AND status = 'pending' "
               "AND (from_user_id = ? OR to_user_id = ?)", (gid, user_id, user_id))
    db.execute("DELETE FROM club_members WHERE group_id = ? AND user_id = ?", (gid, user_id))


@app.delete("/api/groups/<int:gid>/members/<int:member_id>")
def remove_member(gid, member_id):
    user = require_member(gid)
    if owner_of(gid) != user["id"]:
        raise ApiError("Only the group owner can remove people", 403)
    if member_id == user["id"]:
        raise ApiError("The owner can't be removed. Make someone else the owner first.")
    target = get_db().execute("SELECT username FROM users WHERE id = ?", (member_id,)).fetchone()
    if not target or not is_member(gid, member_id):
        raise ApiError("That person isn't in this group", 404)
    remove_from_group(gid, member_id, target["username"],
                      "was removed from the group, so they are off the dinner planned for {when}")
    add_notice(member_id, gid, "removed", f"{user['username']} removed you from this group.")
    get_db().commit()
    return jsonify(ok=True)


@app.post("/api/groups/<int:gid>/leave")
def leave_group(gid):
    user = require_member(gid)
    if owner_of(gid) == user["id"]:
        raise ApiError("You're the owner. Make someone else the owner before you leave.")
    remove_from_group(gid, user["id"], user["username"],
                      "left the group, so they are off the dinner planned for {when}")
    get_db().commit()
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
    user = require_member(gid)
    if planned_dinner(gid):
        raise ApiError("A dinner is already planned", 409)
    body = request.json or {}
    db = get_db()

    try:
        day = datetime.strptime(str(body.get("date")), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ApiError("That isn't a valid date")
    attendees = body.get("attendees")
    picker_id = body.get("picker_id")
    if (not isinstance(attendees, list) or not all(isinstance(a, int) for a in attendees)
            or len(set(attendees)) != len(attendees)):
        raise ApiError("Attendees must be a list of members")
    if len(attendees) < MIN_ATTENDEES:
        raise ApiError(f"A dinner needs at least {MIN_ATTENDEES} people")
    if not all(is_member(gid, a) for a in attendees) or picker_id not in attendees:
        raise ApiError("The attendees and the picker must be group members")

    # Only the owner plans the dinner, unless the owner can't make that date.
    owner_id = owner_of(gid)
    if user["id"] != owner_id:
        owner_free = db.execute("SELECT 1 FROM availability WHERE group_id = ? AND user_id = ? AND date = ?",
                                (gid, owner_id, day)).fetchone()
        if owner_free:
            raise ApiError("Only the group owner can plan this dinner, because they are available that day", 403)

    db.execute("INSERT INTO dinners (group_id, date, picker_id, attendees) VALUES (?, ?, ?, ?)",
               (gid, day, picker_id, json.dumps(attendees)))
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


def drop_from_dinner(gid, user_id, username, what_happened):
    """
    Take a person off the planned dinner (if they are on it). The dinner is only cancelled when fewer
    than MIN_ATTENDEES people are left; if the restaurant picker goes, the pick passes to someone else.
    "what_happened" finishes the sentence "<name> ...", e.g. "removed themselves from the dinner planned for {when}".
    The caller commits. Returns {"cancelled": bool, "new_picker": username or None}.
    """
    db = get_db()
    current = planned_dinner(gid)
    result = {"cancelled": False, "new_picker": None}
    if not current:
        return result
    db.execute("DELETE FROM ratings WHERE dinner_id = ? AND user_id = ?", (current["id"], user_id))
    attendees = json.loads(current["attendees"])
    if user_id not in attendees:
        return result
    remaining = [a for a in attendees if a != user_id]
    text = f"{username} {what_happened.format(when=nice_date(current['date']))}"

    if len(remaining) < MIN_ATTENDEES:
        everyone_else = [r["user_id"] for r in db.execute(
            "SELECT user_id FROM club_members WHERE group_id = ? AND user_id != ?", (gid, user_id))]
        cancel_planned_dinner(
            gid, current, f"{text}. Fewer than {MIN_ATTENDEES} people were left, so the dinner was cancelled.",
            everyone_else)
        result["cancelled"] = True
        return result

    new_picker = None
    if current["picker_id"] == user_id:
        # Not one of the last two pickers if possible, the same rule used when the dinner was planned.
        recent = [r["picker_id"] for r in db.execute(
            "SELECT picker_id FROM dinners WHERE group_id = ? AND status = 'completed' "
            "ORDER BY date DESC LIMIT 2", (gid,))]
        eligible = ([a for a in remaining if a not in recent]
                    or [a for a in remaining if a not in recent[:1]] or remaining)
        new_picker = random.choice(eligible)
        db.execute("UPDATE dinners SET attendees = ?, picker_id = ?, restaurant = '', city = '' WHERE id = ?",
                   (json.dumps(remaining), new_picker, current["id"]))
        add_notice(new_picker, gid, "picker", f"{text}, so you are now the restaurant picker.")
        result["new_picker"] = db.execute("SELECT username FROM users WHERE id = ?",
                                          (new_picker,)).fetchone()["username"]
    else:
        db.execute("UPDATE dinners SET attendees = ? WHERE id = ?", (json.dumps(remaining), current["id"]))
    for other in remaining:
        if other != new_picker:
            add_notice(other, gid, "left", f"{text}.")
    return result


@app.post("/api/groups/<int:gid>/dinner/leave")
def leave_dinner(gid):
    """Take yourself off the planned dinner."""
    user = require_member(gid)
    current = planned_dinner(gid)
    if not current:
        raise ApiError("No planned dinner", 404)
    if user["id"] not in json.loads(current["attendees"]):
        raise ApiError("You aren't on this dinner")
    result = drop_from_dinner(gid, user["id"], user["username"],
                              "removed themselves from the dinner planned for {when}")
    get_db().commit()
    return jsonify(ok=True, **result)


@app.post("/api/groups/<int:gid>/dinner/join")
def join_dinner(gid):
    """Put yourself (back) on the planned dinner."""
    user = require_member(gid)
    current = planned_dinner(gid)
    if not current:
        raise ApiError("No planned dinner", 404)
    attendees = json.loads(current["attendees"])
    if user["id"] not in attendees:
        attendees.append(user["id"])
        db = get_db()
        db.execute("UPDATE dinners SET attendees = ? WHERE id = ?", (json.dumps(attendees), current["id"]))
        db.commit()
    return jsonify(ok=True)


if __name__ == "__main__":
    # Only used when you run it yourself. A web host runs the "app" object directly.
    # debug=False keeps the developer console off, so it is safe on a network.
    app.run(host="0.0.0.0", port=5000, debug=False)
