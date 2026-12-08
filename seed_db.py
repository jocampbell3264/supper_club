"""
Fill the database with demo data: 6 users, 2 groups, past dinners,
availability, and a couple of pending notifications.

Every demo account uses the password:  supper123

Usage:
    python seed_db.py             # add demo data
    python seed_db.py --reset     # wipe the database first, then seed
"""
import json
import random
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from setup_db import DB_PATH, init_db

PASSWORD = "supper123"
USERS = ["josh", "sarah", "mike", "emily", "jake", "alex"]
GROUPS = {   # name: (owner, members)
    "Boise Supper Club": ("josh", ["josh", "sarah", "mike", "emily", "jake", "alex"]),
    "College Friends":   ("sarah", ["sarah", "mike", "jake"]),
}
PAST_DINNERS = [   # (group, date, restaurant, picker, attendees, rating)
    ("Boise Supper Club", "2026-08-15", "Boise Bistro",    "sarah", ["josh", "sarah", "mike", "jake", "alex"], 4.6),
    ("Boise Supper Club", "2026-09-12", "The Local Grill", "mike",  ["josh", "sarah", "mike", "emily"],        4.2),
]


def seed():
    random.seed(273)
    init_db(reset="--reset" in sys.argv)

    with closing(sqlite3.connect(DB_PATH)) as conn:
        for name in USERS:
            conn.execute("INSERT OR IGNORE INTO users (username, password_hash) VALUES (?, ?)",
                         (name, generate_password_hash(PASSWORD)))
        uid = {r[1]: r[0] for r in conn.execute("SELECT id, username FROM users")}

        gid = {}
        for name, (owner, members) in GROUPS.items():
            conn.execute("INSERT OR IGNORE INTO clubs (name, owner_id) VALUES (?, ?)", (name, uid[owner]))
            gid[name] = conn.execute("SELECT id FROM clubs WHERE name = ?", (name,)).fetchone()[0]
            for m in members:
                conn.execute("INSERT OR IGNORE INTO club_members VALUES (?, ?)", (gid[name], uid[m]))

        for group, day, restaurant, picker, attendees, rating in PAST_DINNERS:
            if not conn.execute("SELECT 1 FROM dinners WHERE group_id = ? AND date = ?",
                                (gid[group], day)).fetchone():
                conn.execute(
                    "INSERT INTO dinners (group_id, date, picker_id, restaurant, status, attendees, rating) "
                    "VALUES (?, ?, ?, ?, 'completed', ?, ?)",
                    (gid[group], day, uid[picker], restaurant,
                     json.dumps([uid[a] for a in attendees]), rating))

        # Random availability (about 65% yes) on Thu-Sun for the next 60 days.
        for name, (_, members) in GROUPS.items():
            for offset in range(1, 61):
                d = date.today() + timedelta(days=offset)
                if d.weekday() in (3, 4, 5, 6):
                    for m in members:
                        if random.random() < 0.65:
                            conn.execute("INSERT OR IGNORE INTO availability VALUES (?, ?, ?)",
                                         (gid[name], uid[m], d.isoformat()))

        # Two pending notifications to try out.
        college = gid["College Friends"]
        conn.execute("INSERT INTO requests (kind, group_id, from_user_id, to_user_id) VALUES ('invite', ?, ?, ?)",
                     (college, uid["sarah"], uid["josh"]))   # sarah invites josh
        conn.execute("INSERT INTO requests (kind, group_id, from_user_id, to_user_id) VALUES ('join', ?, ?, ?)",
                     (college, uid["emily"], uid["sarah"]))  # emily asks to join sarah's group
        conn.commit()

    print(f"Seeded {len(USERS)} users and {len(GROUPS)} groups.")
    print(f"Demo usernames: {', '.join(USERS)}   Password for all: {PASSWORD}")


if __name__ == "__main__":
    seed()
