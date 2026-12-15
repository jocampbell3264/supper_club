"""
Create the Supper Club SQLite database (safe to run more than once).

Usage:
    python setup_db.py            # create tables if they don't exist
    python setup_db.py --reset    # delete the database and start empty

If an older (Part 2) database is found, it is backed up as supper_club_old.db
and a fresh one is created.
"""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

DB_PATH = Path(__file__).with_name("supper_club.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL
);

-- One row per signed-in browser.
CREATE TABLE IF NOT EXISTS sessions (
    token   TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS clubs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    is_public INTEGER NOT NULL DEFAULT 1          -- 0 = private: invite only, hidden from search
);

CREATE TABLE IF NOT EXISTS club_members (
    group_id INTEGER NOT NULL REFERENCES clubs(id),
    user_id  INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (group_id, user_id)
);

-- Notifications. kind 'invite': from a member to the invited user.
-- kind 'join': from a user asking to join, to the group owner.
CREATE TABLE IF NOT EXISTS requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,                 -- 'invite' or 'join'
    group_id     INTEGER NOT NULL REFERENCES clubs(id),
    from_user_id INTEGER NOT NULL REFERENCES users(id),
    to_user_id   INTEGER NOT NULL REFERENCES users(id),
    status       TEXT NOT NULL DEFAULT 'pending' -- 'pending', 'accepted', 'declined'
);

-- A row means "this user is available on this date for this group".
CREATE TABLE IF NOT EXISTS availability (
    group_id INTEGER NOT NULL REFERENCES clubs(id),
    user_id  INTEGER NOT NULL REFERENCES users(id),
    date     TEXT NOT NULL,                     -- YYYY-MM-DD
    PRIMARY KEY (group_id, user_id, date)
);

-- status is 'planned' (upcoming) or 'completed' (history).
CREATE TABLE IF NOT EXISTS dinners (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id   INTEGER NOT NULL REFERENCES clubs(id),
    date       TEXT NOT NULL,
    picker_id  INTEGER NOT NULL REFERENCES users(id),
    restaurant TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'planned',
    attendees  TEXT NOT NULL DEFAULT '[]',      -- JSON list of user ids
    rating     REAL,
    city       TEXT NOT NULL DEFAULT ''         -- set by the restaurant picker, visible to the group
);

-- Group messages: visible to every member of the group.
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id   INTEGER NOT NULL REFERENCES clubs(id),
    user_id    INTEGER NOT NULL REFERENCES users(id),
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_messages_group ON messages (group_id, id);

-- The newest message each person has seen in each group (drives the pink ping on the Messages tab).
CREATE TABLE IF NOT EXISTS message_reads (
    group_id INTEGER NOT NULL REFERENCES clubs(id),
    user_id  INTEGER NOT NULL REFERENCES users(id),
    last_id  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, user_id)
);

-- Notices: plain messages that stay until the user dismisses them.
-- kind 'reminder': monthly "add your availability" (ref is the month, like 2026-12).
-- kind 'cancelled': a planned dinner was cancelled.
CREATE TABLE IF NOT EXISTS notices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    group_id   INTEGER REFERENCES clubs(id),
    kind       TEXT NOT NULL,
    ref        TEXT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    dismissed  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (user_id, group_id, kind, ref)       -- one reminder per person, group, and month
);

CREATE TABLE IF NOT EXISTS ratings (
    dinner_id INTEGER NOT NULL REFERENCES dinners(id),
    user_id   INTEGER NOT NULL REFERENCES users(id),
    score     INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5),
    PRIMARY KEY (dinner_id, user_id)
);
"""


def init_db(reset=False):
    if reset and DB_PATH.exists():
        DB_PATH.unlink()

    if DB_PATH.exists():
        with closing(sqlite3.connect(DB_PATH)) as conn:
            is_old = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'members'").fetchone()
        if is_old:
            DB_PATH.replace(DB_PATH.with_name("supper_club_old.db"))
            print("Old database backed up as supper_club_old.db")

    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.executescript(SCHEMA)
        # Upgrade a database created by an earlier version of the app (keeps all its data).
        dinner_columns = [row[1] for row in conn.execute("PRAGMA table_info(dinners)")]
        if "city" not in dinner_columns:
            conn.execute("ALTER TABLE dinners ADD COLUMN city TEXT NOT NULL DEFAULT ''")
        club_columns = [row[1] for row in conn.execute("PRAGMA table_info(clubs)")]
        if "is_public" not in club_columns:
            # Groups that already exist stay public, the way they have always behaved.
            conn.execute("ALTER TABLE clubs ADD COLUMN is_public INTEGER NOT NULL DEFAULT 1")
        conn.commit()


if __name__ == "__main__":
    init_db(reset="--reset" in sys.argv)
    print(f"Database ready: {DB_PATH}")
