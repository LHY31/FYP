"""SQLite database layer: users, assignments, subtasks and roles."""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    created_at    TEXT NOT NULL,
    profile_json  TEXT,            -- onboarding questionnaire answers
    risk_level    TEXT,            -- High / Medium / Low (student-level, from ML model)
    risk_probs    TEXT,            -- JSON {High:..., Medium:..., Low:...}
    daily_hours   REAL DEFAULT 3   -- hours per day the student can study (capacity)
);
CREATE TABLE IF NOT EXISTS assignments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title         TEXT NOT NULL,
    description   TEXT,
    module        TEXT,
    deadline      TEXT NOT NULL,   -- ISO date
    is_group      INTEGER DEFAULT 0,
    source        TEXT,            -- 'llm' or 'template'
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    member        TEXT
);
CREATE TABLE IF NOT EXISTS subtasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    title         TEXT NOT NULL,
    description   TEXT,
    est_hours     REAL NOT NULL,
    planned_due   TEXT NOT NULL,   -- ISO date (mini-deadline from scheduler)
    status        TEXT DEFAULT 'todo',   -- 'todo' / 'done'
    completed_at  TEXT,            -- ISO date; compared with planned_due -> future real risk label
    role          TEXT
);
"""


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)


# ---------------- users ----------------
def get_or_create_user(username: str) -> dict:
    username = username.strip().lower()
    with connect() as con:
        row = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row is None:
            con.execute("INSERT INTO users (username, created_at) VALUES (?, ?)",
                        (username, datetime.now().isoformat(timespec="seconds")))
            row = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return dict(row)


def get_user(user_id: int) -> dict | None:
    with connect() as con:
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def save_profile(user_id: int, answers: dict, risk_level: str, risk_probs: dict, daily_hours: float):
    with connect() as con:
        con.execute("UPDATE users SET profile_json=?, risk_level=?, risk_probs=?, daily_hours=? WHERE id=?",
                    (json.dumps(answers), risk_level, json.dumps(risk_probs), daily_hours, user_id))


# ---------------- assignments + subtasks ----------------
def create_assignment(user_id, title, description, module, deadline: date, is_group, source,
                      subtasks: list[dict], roles: list[dict] | None = None) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO assignments (user_id, title, description, module, deadline, is_group, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, title, description, module, deadline.isoformat(), int(is_group), source,
             datetime.now().isoformat(timespec="seconds")))
        aid = cur.lastrowid
        for i, s in enumerate(subtasks, start=1):
            con.execute(
                "INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, role) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (aid, i, s["title"], s.get("description", ""), float(s["est_hours"]),
                 s["planned_due"].isoformat() if isinstance(s["planned_due"], date) else s["planned_due"],
                 s.get("role")))
        for r in roles or []:
            con.execute("INSERT INTO roles (assignment_id, name, member) VALUES (?, ?, ?)",
                        (aid, r["name"], r.get("member", "")))
    return aid


def list_assignments(user_id: int) -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM assignments WHERE user_id=? ORDER BY deadline", (user_id,)).fetchall()
    return [dict(r) for r in rows]


def list_subtasks(assignment_id: int) -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM subtasks WHERE assignment_id=? ORDER BY seq", (assignment_id,)).fetchall()
    return [dict(r) for r in rows]


def list_roles(assignment_id: int) -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM roles WHERE assignment_id=?", (assignment_id,)).fetchall()
    return [dict(r) for r in rows]


def set_subtask_status(subtask_id: int, done: bool):
    with connect() as con:
        con.execute("UPDATE subtasks SET status=?, completed_at=? WHERE id=?",
                    ("done" if done else "todo", date.today().isoformat() if done else None, subtask_id))


def update_subtask_due(subtask_id: int, new_due: date):
    with connect() as con:
        con.execute("UPDATE subtasks SET planned_due=? WHERE id=?", (new_due.isoformat(), subtask_id))


def delete_assignment(assignment_id: int):
    with connect() as con:
        con.execute("DELETE FROM assignments WHERE id=?", (assignment_id,))
