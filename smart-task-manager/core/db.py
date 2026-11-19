"""SQLite database layer: users, assignments, subtasks and roles."""
import hashlib
import json
import secrets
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
    daily_hours   REAL DEFAULT 3,  -- hours per day the student can study (capacity)
    password_hash TEXT             -- optional; "salt$hash" (PBKDF2-SHA256)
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
    created_at    TEXT NOT NULL,
    start_date    TEXT             -- ISO date the student starts working (NULL -> created_at)
);
CREATE TABLE IF NOT EXISTS roles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    member        TEXT             -- username of the group member who holds this role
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
CREATE TABLE IF NOT EXISTS sus_responses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    q1 INTEGER NOT NULL, q2 INTEGER NOT NULL, q3 INTEGER NOT NULL, q4 INTEGER NOT NULL, q5 INTEGER NOT NULL,
    q6 INTEGER NOT NULL, q7 INTEGER NOT NULL, q8 INTEGER NOT NULL, q9 INTEGER NOT NULL, q10 INTEGER NOT NULL,
    score         REAL NOT NULL,   -- 0-100 SUS score
    programme     TEXT,
    year          TEXT,
    comment       TEXT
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
        cols = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
        if "password_hash" not in cols:          # migrate databases created before passwords existed
            con.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "start_date" not in {r["name"] for r in con.execute("PRAGMA table_info(assignments)")}:
            con.execute("ALTER TABLE assignments ADD COLUMN start_date TEXT")


# ---------------- users ----------------
def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${digest}"


def check_password(user: dict, password: str) -> bool:
    stored = user.get("password_hash")
    if not stored:
        return True
    salt = stored.split("$", 1)[0]
    return secrets.compare_digest(_hash_password(password, salt), stored)


def get_user_by_name(username: str) -> dict | None:
    with connect() as con:
        row = con.execute("SELECT * FROM users WHERE username = ?", (username.strip().lower(),)).fetchone()
    return dict(row) if row else None


def create_user(username: str, password: str | None = None) -> dict:
    with connect() as con:
        con.execute("INSERT INTO users (username, created_at, password_hash) VALUES (?, ?, ?)",
                    (username.strip().lower(), datetime.now().isoformat(timespec="seconds"),
                     _hash_password(password) if password else None))
    return get_user_by_name(username)


def set_password(user_id: int, password: str):
    with connect() as con:
        con.execute("UPDATE users SET password_hash=? WHERE id=?", (_hash_password(password), user_id))


def get_or_create_user(username: str) -> dict:
    return get_user_by_name(username) or create_user(username)


def set_daily_hours(user_id: int, daily_hours: float):
    with connect() as con:
        con.execute("UPDATE users SET daily_hours=? WHERE id=?", (daily_hours, user_id))


def get_user(user_id: int) -> dict | None:
    with connect() as con:
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def save_profile(user_id: int, answers: dict, risk_level: str, risk_probs: dict, daily_hours: float):
    with connect() as con:
        con.execute("UPDATE users SET profile_json=?, risk_level=?, risk_probs=?, daily_hours=? WHERE id=?",
                    (json.dumps(answers), risk_level, json.dumps(risk_probs), daily_hours, user_id))


# ---------------- assignments + subtasks ----------------
def _member(name) -> str:
    return (name or "").strip().lower()


def create_assignment(user_id, title, description, module, deadline: date, is_group, source,
                      subtasks: list[dict], roles: list[dict] | None = None, start_date: date | None = None) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO assignments (user_id, title, description, module, deadline, is_group, source, created_at, "
            "start_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, title, description, module, deadline.isoformat(), int(is_group), source,
             datetime.now().isoformat(timespec="seconds"), (start_date or date.today()).isoformat()))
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
                        (aid, r["name"], _member(r.get("member"))))
    return aid


def list_assignments(user_id: int) -> list[dict]:
    """Assignments the user created plus group assignments where they are a member.
    Each row has 'owner' (username of the creator)."""
    with connect() as con:
        rows = con.execute(
            "SELECT a.*, u.username AS owner FROM assignments a JOIN users u ON u.id = a.user_id "
            "WHERE a.user_id = ? OR a.id IN (SELECT r.assignment_id FROM roles r "
            "  WHERE r.member <> '' AND r.member = (SELECT username FROM users WHERE id = ?)) "
            "ORDER BY a.deadline", (user_id, user_id)).fetchall()
    return [dict(r) for r in rows]


def replace_roles(assignment_id: int, roles: list[dict]):
    with connect() as con:
        con.execute("DELETE FROM roles WHERE assignment_id=?", (assignment_id,))
        for r in roles:
            con.execute("INSERT INTO roles (assignment_id, name, member) VALUES (?, ?, ?)",
                        (assignment_id, r["name"], _member(r.get("member"))))


def past_teammates(user_id: int) -> list[str]:
    """Usernames the user has been in a group with before (for the quick team picker)."""
    with connect() as con:
        rows = con.execute(
            "SELECT DISTINCT r.member FROM roles r WHERE r.member <> '' "
            "AND r.member <> (SELECT username FROM users WHERE id = ?) "
            "AND r.assignment_id IN (SELECT id FROM assignments WHERE user_id = ? UNION "
            "  SELECT assignment_id FROM roles WHERE member = (SELECT username FROM users WHERE id = ?)) "
            "ORDER BY r.member", (user_id, user_id, user_id)).fetchall()
    return [r["member"] for r in rows]


def existing_usernames(names: list[str]) -> set[str]:
    names = [_member(n) for n in names if _member(n)]
    if not names:
        return set()
    with connect() as con:
        rows = con.execute(f"SELECT username FROM users WHERE username IN ({','.join('?' * len(names))})",
                           names).fetchall()
    return {r["username"] for r in rows}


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


def update_assignment(assignment_id: int, title: str, module: str, deadline: date, subtasks: list[dict],
                      start_date: date | None = None):
    """Save edits from My Tasks. subtasks: dicts with optional 'id' (existing step) plus title, description,
    est_hours, planned_due, status, role. Steps missing from the list are deleted."""
    with connect() as con:
        con.execute("UPDATE assignments SET title=?, module=?, deadline=?, "
                    "start_date=COALESCE(?, start_date) WHERE id=?",
                    (title, module, deadline.isoformat(), start_date.isoformat() if start_date else None,
                     assignment_id))
        keep = [int(s["id"]) for s in subtasks if s.get("id")]
        con.execute(f"DELETE FROM subtasks WHERE assignment_id=? AND id NOT IN ({','.join('?' * len(keep)) or 'NULL'})",
                    (assignment_id, *keep))
        for i, s in enumerate(subtasks, start=1):
            due = s["planned_due"].isoformat() if isinstance(s["planned_due"], date) else s["planned_due"]
            status = s.get("status") or "todo"
            if s.get("id"):
                con.execute("UPDATE subtasks SET seq=?, title=?, description=?, est_hours=?, planned_due=?, status=?, "
                            "completed_at=CASE WHEN ?='done' THEN COALESCE(completed_at, ?) ELSE NULL END, role=? "
                            "WHERE id=? AND assignment_id=?",
                            (i, s["title"], s.get("description") or "", float(s["est_hours"]), due, status,
                             status, date.today().isoformat(), s.get("role"), int(s["id"]), assignment_id))
            else:
                con.execute("INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, "
                            "status, completed_at, role) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (assignment_id, i, s["title"], s.get("description") or "", float(s["est_hours"]), due,
                             status, date.today().isoformat() if status == "done" else None, s.get("role")))


def delete_assignment(assignment_id: int):
    with connect() as con:
        con.execute("DELETE FROM assignments WHERE id=?", (assignment_id,))


# ---------------- SUS feedback ----------------
def save_sus(user_id: int, answers: list[int], score: float, programme: str, year: str, comment: str) -> int:
    """Store one SUS submission (a user may submit more than once; every submission is kept)."""
    cols = ", ".join(f"q{i}" for i in range(1, 11))
    with connect() as con:
        cur = con.execute(
            f"INSERT INTO sus_responses (user_id, created_at, {cols}, score, programme, year, comment) "
            f"VALUES (?, ?, {', '.join('?' * 10)}, ?, ?, ?, ?)",
            (user_id, datetime.now().isoformat(timespec="seconds"), *[int(a) for a in answers], float(score),
             programme, year, comment))
    return cur.lastrowid


def list_sus() -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT s.*, u.username FROM sus_responses s JOIN users u ON u.id = s.user_id "
                           "ORDER BY s.created_at").fetchall()
    return [dict(r) for r in rows]
