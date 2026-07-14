"""
SQLite storage for leads, the message log, and scheduled follow-up steps.

Uses the stdlib sqlite3 (no extra dependency). One file, data.db, in the
project directory (override with FOLLOWUP_DB). All state the follow-up engine
needs lives here, so it survives restarts.
"""

import os
import sqlite3
import time
import threading

DB_PATH = os.environ.get("FOLLOWUP_DB", os.path.join(os.path.dirname(__file__), "data.db"))

# sqlite3 connections aren't safe to share across threads by default; the
# background poller runs in its own thread, so we guard access with a lock and
# open short-lived connections per call.
_lock = threading.Lock()


def _conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with _lock, _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                phone      TEXT NOT NULL,
                email      TEXT,
                notes      TEXT,
                source     TEXT DEFAULT 'manual',
                status     TEXT DEFAULT 'new',
                created_at REAL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id     INTEGER NOT NULL,
                channel     TEXT,
                direction   TEXT DEFAULT 'out',
                body        TEXT,
                status      TEXT,
                provider_sid TEXT,
                error       TEXT,
                created_at  REAL
            );
            CREATE TABLE IF NOT EXISTS sequence_steps (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id    INTEGER NOT NULL,
                seq_type   TEXT,
                channel    TEXT,
                due_at     REAL,
                status     TEXT DEFAULT 'pending',
                attempts   INTEGER DEFAULT 0,
                created_at REAL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
            """
        )


# --------------------------------------------------------------------------- #
# Settings (key-value) — used for the live-editable agent script/context
# --------------------------------------------------------------------------- #
def get_setting(key, default=None):
    with _lock, _conn() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key, value):
    with _lock, _conn() as c:
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


# --------------------------------------------------------------------------- #
# Leads
# --------------------------------------------------------------------------- #
def create_lead(name, phone, email=None, notes=None, source="manual"):
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO leads (name, phone, email, notes, source, status, created_at) "
            "VALUES (?,?,?,?,?, 'new', ?)",
            (name, phone, email, notes, source, time.time()),
        )
        return cur.lastrowid


def get_lead(lead_id):
    with _lock, _conn() as c:
        row = c.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
        return dict(row) if row else None


def list_leads():
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM leads ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def set_lead_status(lead_id, status):
    with _lock, _conn() as c:
        c.execute("UPDATE leads SET status=? WHERE id=?", (status, lead_id))


def delete_lead(lead_id):
    """Remove a lead and its associated messages/sequence steps."""
    with _lock, _conn() as c:
        c.execute("DELETE FROM messages WHERE lead_id=?", (lead_id,))
        c.execute("DELETE FROM sequence_steps WHERE lead_id=?", (lead_id,))
        c.execute("DELETE FROM leads WHERE id=?", (lead_id,))


# --------------------------------------------------------------------------- #
# Message log
# --------------------------------------------------------------------------- #
def log_message(lead_id, channel, body, status, provider_sid=None, error=None, direction="out"):
    with _lock, _conn() as c:
        c.execute(
            "INSERT INTO messages (lead_id, channel, direction, body, status, provider_sid, error, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (lead_id, channel, direction, body, status, provider_sid, error, time.time()),
        )


def list_messages(lead_id):
    with _lock, _conn() as c:
        rows = c.execute(
            "SELECT * FROM messages WHERE lead_id=? ORDER BY created_at ASC", (lead_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Scheduled follow-up steps
# --------------------------------------------------------------------------- #
def add_step(lead_id, seq_type, channel, due_at):
    with _lock, _conn() as c:
        c.execute(
            "INSERT INTO sequence_steps (lead_id, seq_type, channel, due_at, status, created_at) "
            "VALUES (?,?,?,?, 'pending', ?)",
            (lead_id, seq_type, channel, due_at, time.time()),
        )


def due_steps(now=None):
    now = now if now is not None else time.time()
    with _lock, _conn() as c:
        rows = c.execute(
            "SELECT * FROM sequence_steps WHERE status='pending' AND due_at<=? ORDER BY due_at ASC",
            (now,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_step(step_id, status, attempts=None):
    with _lock, _conn() as c:
        if attempts is None:
            c.execute("UPDATE sequence_steps SET status=? WHERE id=?", (status, step_id))
        else:
            c.execute(
                "UPDATE sequence_steps SET status=?, attempts=? WHERE id=?",
                (status, attempts, step_id),
            )
