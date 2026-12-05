"""Database layer: users, assignments, subtasks, roles and SUS responses.

SQLite (data/app.db) by default. Set DATABASE_URL (in .streamlit/secrets.toml or the environment) to a Postgres
connection string, e.g. a free Neon or Supabase database, to keep the data when the app runs on a host whose disk
is wiped on restart (Streamlit Community Cloud). The SQL below is written once, with ? placeholders; the small
adapter here translates it for Postgres."""
import hashlib
import json
import os
import re
import secrets
import threading
import sqlite3
from datetime import date
from pathlib import Path

from core import clock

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
    role          TEXT,
    phase         TEXT             -- Prepare / Design / Implementation / Documentation & presentation
);
CREATE TABLE IF NOT EXISTS comments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subtask_id    INTEGER NOT NULL REFERENCES subtasks(id) ON DELETE CASCADE,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body          TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,   -- assigned / can_start / review / changes / comment / mention / due / overdue / team
    body          TEXT NOT NULL,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE CASCADE,
    subtask_id    INTEGER,         -- no FK: the step may be split or deleted later
    created_at    TEXT NOT NULL,
    is_read       INTEGER DEFAULT 0,
    dedupe_key    TEXT             -- e.g. 'due:<step>:<date>' so a reminder is only sent once
);
CREATE TABLE IF NOT EXISTS activity (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    body          TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meetings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,   -- phase_review / catch_up / final_check / manual
    title         TEXT NOT NULL,
    reason        TEXT,            -- why it was suggested
    phase         TEXT,            -- for a phase review
    status        TEXT NOT NULL,   -- suggested / scheduled / done / dismissed
    slots         TEXT,            -- JSON: the top suggested slots when it was suggested
    start_at      TEXT,            -- ISO local date-time once scheduled
    duration_min  INTEGER DEFAULT 60,
    location      TEXT,            -- room or online link
    agenda        TEXT,
    notes         TEXT,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_rsvps (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id    INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    answer        TEXT NOT NULL,   -- going / cannot
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_actions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id    INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    body          TEXT NOT NULL,
    owner         TEXT,            -- username
    due           TEXT,            -- ISO date
    step_id       INTEGER          -- the step it was turned into (no FK: the step may be split later)
);
CREATE TABLE IF NOT EXISTS turnitin_checks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    subtask_id    INTEGER,         -- the "Run the Turnitin check" step it belongs to
    user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    similarity    REAL NOT NULL,   -- similarity index %
    ai_percent    REAL,            -- optional AI-writing %
    note          TEXT,
    checked_on    TEXT NOT NULL,   -- ISO date the check was run
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_meta (
    key           TEXT PRIMARY KEY,  -- one-off data migrations that have run
    value         TEXT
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


def database_url() -> str | None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            import streamlit as st
            url = st.secrets.get("DATABASE_URL")
        except Exception:                      # no secrets.toml
            url = None
    return str(url).strip() or None if url else None


def is_postgres() -> bool:
    return bool(database_url())


def storage_is_temporary() -> bool:
    """SQLite on Streamlit Community Cloud: the disk is reset whenever the app restarts or redeploys."""
    return not is_postgres() and (os.path.abspath(__file__).startswith("/mount/src")
                                  or os.environ.get("STREAMLIT_RUNTIME_ENV") == "cloud")


_POOL, _POOL_LOCK = None, threading.Lock()


def _pool():
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            _POOL = ConnectionPool(database_url(), min_size=1, max_size=5, open=True,
                                   kwargs={"row_factory": dict_row, "connect_timeout": 15})
    return _POOL


class _PgResult:
    def __init__(self, cursor, lastrowid=None, row=None):
        self._cursor, self.lastrowid, self._row = cursor, lastrowid, row

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class _PgConnection:
    """Gives a pooled Postgres connection the small part of the sqlite3 API this module uses:
    `with connect() as con: con.execute(sql_with_?, params).fetchone() / .fetchall() / .lastrowid`."""

    def __enter__(self):
        self._ctx = _pool().connection()
        self._conn = self._ctx.__enter__()
        return self

    def __exit__(self, *exc):
        return self._ctx.__exit__(*exc)              # commits, or rolls back on an exception

    def execute(self, sql: str, params=()):
        sql_pg = sql.replace("?", "%s")
        returning = (sql.lstrip().upper().startswith("INSERT") and "RETURNING" not in sql.upper()
                     and "APP_META" not in sql.upper())                  # app_meta has no id column
        cur = self._conn.execute(sql_pg + (" RETURNING id" if returning else ""), tuple(params))
        return _PgResult(cur, cur.fetchone()["id"] if returning else None)


def connect():
    if is_postgres():
        return _PgConnection()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _columns(con, table: str) -> set[str]:
    if is_postgres():
        return {r["name"] for r in con.execute(
            "SELECT column_name AS name FROM information_schema.columns WHERE table_name = ?", (table,)).fetchall()}
    return {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}


def init_db():
    with connect() as con:
        if is_postgres():
            schema = re.sub(r"--[^\n]*", "", SCHEMA)          # comments may contain ';'
            schema = schema.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY") \
                           .replace(" REAL", " DOUBLE PRECISION")
            for statement in schema.split(";"):
                if statement.strip():
                    con.execute(statement)
        else:
            con.executescript(SCHEMA)
        if "password_hash" not in _columns(con, "users"):   # migrate databases created before passwords existed
            con.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "start_date" not in _columns(con, "assignments"):
            con.execute("ALTER TABLE assignments ADD COLUMN start_date TEXT")
        if "phase" not in _columns(con, "subtasks"):
            con.execute("ALTER TABLE subtasks ADD COLUMN phase TEXT")
        users = _columns(con, "users")
        if "semester_start" not in users:          # Monday of teaching Week 1 (set in My profile)
            con.execute("ALTER TABLE users ADD COLUMN semester_start TEXT")
        if "semester_weeks" not in users:
            con.execute("ALTER TABLE users ADD COLUMN semester_weeks INTEGER DEFAULT 14")
        if "availability" not in users:            # JSON list like ["Mon-Evening", "Wed-Afternoon"]
            con.execute("ALTER TABLE users ADD COLUMN availability TEXT")
        cols = _columns(con, "assignments")
        for name, kind in (("semester_start", "TEXT"), ("semester_weeks", "INTEGER"),
                           ("deadline_source", "TEXT"),     # stated / teaching_week / default / manual
                           ("join_code", "TEXT"),           # 6 characters, group work only
                           ("reviewer", "TEXT"),            # username who reviews steps (NULL = the leader)
                           ("auto_meetings", "INTEGER DEFAULT 1"),   # plan / confirm / move meetings automatically
                           ("meeting_minutes", "INTEGER DEFAULT 60"),
                           ("meeting_link", "TEXT"),        # default place / online link for meetings
                           ("turnitin_url", "TEXT"),        # the module's own Turnitin submission link
                           ("turnitin_target", "REAL"),     # max similarity % (from the brief, else 20)
                           ("turnitin_override", "TEXT")):  # leader's reason to submit without a good result
            if name not in cols:
                con.execute(f"ALTER TABLE assignments ADD COLUMN {name} {kind}")
        cols = _columns(con, "subtasks")
        for name in ("depends_on",                         # comma-separated ids of steps that must be Done first
                     "blocked_reason", "updated_at",
                     "kind"):                              # 'turnitin' (checkpoint) / 'submit' (final submission)
            if name not in cols:
                con.execute(f"ALTER TABLE subtasks ADD COLUMN {name} TEXT")
    _run_once("prune_same_phase_dependencies_v1", _prune_chain_dependencies)
    _run_once("enforce_dependency_dates_v2", _enforce_all_dependencies)
    _run_once("remove_unneeded_turnitin_v1", _remove_unneeded_turnitin)


def _remove_unneeded_turnitin():
    """One-off: exam / test revision and talk-only presentations should not have a Turnitin checkpoint.
    Removed from existing assignments of those kinds unless a result was already recorded."""
    from core.templates import match_template
    from core.turnitin import checkpoint_applies
    with connect() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT DISTINCT a.id, a.title, a.description FROM assignments a JOIN subtasks s ON s.assignment_id = a.id "
            "WHERE s.kind = 'turnitin'").fetchall()]
    for a in rows:
        text = a["description"] or ""
        if checkpoint_applies(a["title"], text, match_template(f"{a['title']} {text}")):
            continue
        with connect() as con:
            if con.execute("SELECT 1 FROM turnitin_checks WHERE assignment_id=?", (a["id"],)).fetchone():
                continue                                    # a result was recorded: keep it
            ids = [r["id"] for r in con.execute("SELECT id FROM subtasks WHERE assignment_id=? AND kind='turnitin'",
                                                (a["id"],)).fetchall()]
            for row in con.execute("SELECT id, depends_on FROM subtasks WHERE assignment_id=? AND depends_on IS NOT NULL",
                                   (a["id"],)).fetchall():
                keep = [x for x in str(row["depends_on"]).split(",") if x and int(x) not in ids]
                con.execute("UPDATE subtasks SET depends_on=? WHERE id=?", (",".join(keep) or None, row["id"]))
            con.execute("DELETE FROM subtasks WHERE assignment_id=? AND kind='turnitin'", (a["id"],))
            con.execute("UPDATE subtasks SET kind=NULL WHERE assignment_id=? AND kind='submit'", (a["id"],))


def _enforce_all_dependencies():
    """One-off: fix saved plans where a step is due before a step it depends on (older edits / break-downs)."""
    with connect() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM assignments").fetchall()]
    for aid in ids:
        enforce_dependencies(aid)


def _run_once(key: str, fn):
    with connect() as con:
        if con.execute("SELECT 1 FROM app_meta WHERE key=?", (key,)).fetchone():
            return
    fn()
    with connect() as con:
        con.execute("INSERT INTO app_meta (key, value) VALUES (?, ?)", (key, clock.now().isoformat(timespec="seconds")))


def _prune_chain_dependencies():
    """One-off: older plans chained every step of a phase after the previous one, which blocked whole phases.
    Keep only real hand-offs (across phases, or a stated prerequisite such as draft -> revise), then make sure no
    unfinished step is due on or before a step it waits for (never later than the deadline)."""
    from core.scheduler import respect_dependencies     # local imports: these modules do not import db
    from core.templates import is_real_handoff
    with connect() as con:
        assignments = [dict(r) for r in con.execute("SELECT id, deadline FROM assignments").fetchall()]
    for a in assignments:
        steps = list_subtasks(a["id"])
        by_id = {s["id"]: s for s in steps}
        with connect() as con:
            for s in steps:
                ids = [int(x) for x in str(s.get("depends_on") or "").split(",") if x.strip().isdigit()]
                keep = [i for i in ids if i in by_id and is_real_handoff(s, by_id[i])]
                if keep != ids:
                    s["depends_on"] = ",".join(map(str, keep)) or None
                    con.execute("UPDATE subtasks SET depends_on=? WHERE id=?", (s["depends_on"], s["id"]))
            fixed = respect_dependencies(steps, date.fromisoformat(a["deadline"]))
            for old, new in zip(steps, fixed):
                if str(new["planned_due"]) != old["planned_due"]:
                    con.execute("UPDATE subtasks SET planned_due=? WHERE id=?", (str(new["planned_due"]), old["id"]))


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
        row = con.execute("SELECT * FROM users WHERE username = ?", (normalise_username(username),)).fetchone()
    return dict(row) if row else None


class UsernameTaken(ValueError):
    """Raised when a username is already registered (also when two people register it at the same moment)."""


USERNAME_RULE = re.compile(r"[a-z0-9._-]{3,30}")
MIN_PASSWORD = 8


def normalise_username(username: str) -> str:
    return (username or "").strip().lower()


def username_problem(username: str) -> str | None:
    """Why this username can't be registered (None = fine). Does not check whether it is taken."""
    if not USERNAME_RULE.fullmatch(normalise_username(username)):
        return "Use 3–30 characters: letters a–z, numbers, dots, dashes or underscores."
    return None


def username_taken(username: str) -> bool:
    return get_user_by_name(username) is not None


def _is_unique_violation(e: Exception) -> bool:
    if isinstance(e, sqlite3.IntegrityError):
        return True
    try:
        from psycopg import errors
        return isinstance(e, errors.UniqueViolation)
    except ImportError:
        return False


def create_user(username: str, password: str | None = None) -> dict:
    """Insert a user. The UNIQUE constraint on users.username is the real check, so two people registering the
    same name at once can't both succeed: the second gets UsernameTaken."""
    name = normalise_username(username)
    try:
        with connect() as con:
            con.execute("INSERT INTO users (username, created_at, password_hash) VALUES (?, ?, ?)",
                        (name, clock.now().isoformat(timespec="seconds"),
                         _hash_password(password) if password else None))
    except Exception as e:
        if _is_unique_violation(e):
            raise UsernameTaken(f"The username '{name}' is taken.") from None
        raise
    return get_user_by_name(name)


def register_user(username: str, password: str) -> dict:
    """Create account from the sign-up form: checks the rules, then inserts (UsernameTaken if it exists)."""
    problem = username_problem(username)
    if problem:
        raise ValueError(problem)
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"The password needs at least {MIN_PASSWORD} characters.")
    if username_taken(username):
        raise UsernameTaken("This username is taken — try another.")
    return create_user(username, password)


def set_password(user_id: int, password: str):
    with connect() as con:
        con.execute("UPDATE users SET password_hash=? WHERE id=?", (_hash_password(password), user_id))


def get_or_create_user(username: str, password: str | None = None) -> dict:
    """Scripts and tests only (never the sign-in page)."""
    return get_user_by_name(username) or create_user(username, password)


def set_semester(user_id: int, start: date | None, weeks: int):
    with connect() as con:
        con.execute("UPDATE users SET semester_start=?, semester_weeks=? WHERE id=?",
                    (start.isoformat() if start else None, int(weeks), user_id))


def set_availability(user_id: int, slots: list[str]):
    with connect() as con:
        con.execute("UPDATE users SET availability=? WHERE id=?", (json.dumps(sorted(set(slots))), user_id))


def add_step(assignment_id: int, title: str, est_hours: float, due: date, role: str | None, phase: str | None,
             description: str = "") -> int:
    """Append one step (e.g. from a meeting action item) at the end of its phase order."""
    with connect() as con:
        row = con.execute("SELECT MAX(seq) AS m FROM subtasks WHERE assignment_id=?", (assignment_id,)).fetchone()
        return con.execute(
            "INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, role, phase, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (assignment_id, (row["m"] or 0) + 1, title, description, float(est_hours), due.isoformat(), role, phase,
             clock.now().isoformat(timespec="seconds"))).lastrowid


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
                      subtasks: list[dict], roles: list[dict] | None = None, start_date: date | None = None,
                      deadline_source: str | None = None, turnitin_target: float | None = None) -> int:
    """The creator's semester (start + weeks) is copied onto the assignment, so teammates from another intake
    see the same teaching weeks for it."""
    with connect() as con:
        owner = con.execute("SELECT semester_start, semester_weeks FROM users WHERE id=?", (user_id,)).fetchone()
        cur = con.execute(
            "INSERT INTO assignments (user_id, title, description, module, deadline, is_group, source, created_at, "
            "start_date, semester_start, semester_weeks, deadline_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, title, description, module, deadline.isoformat(), int(is_group), source,
             clock.now().isoformat(timespec="seconds"), (start_date or clock.today()).isoformat(),
             owner["semester_start"] if owner else None, owner["semester_weeks"] if owner else None,
             deadline_source))
        aid = cur.lastrowid
        if is_group:
            con.execute("UPDATE assignments SET join_code=? WHERE id=?", (_new_join_code(con), aid))
        if turnitin_target:
            con.execute("UPDATE assignments SET turnitin_target=? WHERE id=?", (float(turnitin_target), aid))
        ids = []
        for i, s in enumerate(subtasks, start=1):
            ids.append(con.execute(
                "INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, role, phase, "
                "updated_at, kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (aid, i, s["title"], s.get("description", ""), float(s["est_hours"]),
                 s["planned_due"].isoformat() if isinstance(s["planned_due"], date) else s["planned_due"],
                 s.get("role"), s.get("phase"), clock.now().isoformat(timespec="seconds"), s.get("kind"))).lastrowid)
        _save_dependencies(con, subtasks, ids)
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
                    ("done" if done else "todo", clock.today().isoformat() if done else None, subtask_id))


def update_subtask_due(subtask_id: int, new_due: date):
    with connect() as con:
        con.execute("UPDATE subtasks SET planned_due=? WHERE id=?", (new_due.isoformat(), subtask_id))
        row = con.execute("SELECT assignment_id FROM subtasks WHERE id=?", (subtask_id,)).fetchone()
    if row:
        enforce_dependencies(row["assignment_id"])


def _dates(assignment_id: int) -> dict:
    return {s["id"]: s["planned_due"] for s in list_subtasks(assignment_id) if s["status"] != "done"}


def _work_window(assignment_id: int) -> tuple[date, date]:
    from core.scheduler import work_end
    with connect() as con:
        a = dict(con.execute("SELECT deadline, start_date, created_at FROM assignments WHERE id=?",
                             (assignment_id,)).fetchone())
    start = max(date.fromisoformat((a["start_date"] or a["created_at"])[:10]), clock.today())
    return start, work_end(start, date.fromisoformat(a["deadline"]))


def enforce_dependencies(assignment_id: int) -> str:
    """After any date change: every unfinished step is due after the steps it depends on (and not after the end
    of the work window). Returns a summary such as '2 steps moved, latest now Fri 15 Jan' ('' if none moved)."""
    from core.scheduler import moved_summary, respect_dependencies
    steps = list_subtasks(assignment_id)
    before = _dates(assignment_id)
    fixed = respect_dependencies(steps, _work_window(assignment_id)[1])
    with connect() as con:
        for old, new in zip(steps, fixed):
            if str(new["planned_due"]) != old["planned_due"]:
                con.execute("UPDATE subtasks SET planned_due=? WHERE id=?", (str(new["planned_due"]), old["id"]))
    return moved_summary(before, _dates(assignment_id))


def reschedule_open_steps(assignment_id: int) -> str:
    """Spread the unfinished steps again between today (or the start) and the deadline, dependency-aware.
    Used when the deadline, the hours or the dependencies change. Returns what moved."""
    from core.scheduler import moved_summary, schedule
    before = _dates(assignment_id)
    with connect() as con:
        a = dict(con.execute("SELECT deadline FROM assignments WHERE id=?", (assignment_id,)).fetchone())
    todo = [s for s in list_subtasks(assignment_id) if s["status"] != "done"]
    if todo:
        start = _work_window(assignment_id)[0]
        planned = schedule(todo, date.fromisoformat(a["deadline"]), start=start)
        with connect() as con:
            for s in planned:
                con.execute("UPDATE subtasks SET planned_due=? WHERE id=?", (str(s["planned_due"]), s["id"]))
    enforce_dependencies(assignment_id)
    return moved_summary(before, _dates(assignment_id))


def update_details(assignment_id: int, title: str, module: str, start_date: date, deadline: date,
                   deadline_source: str | None = None, turnitin_url: str | None = None):
    with connect() as con:
        con.execute("UPDATE assignments SET title=?, module=?, start_date=?, deadline=?, "
                    "deadline_source=COALESCE(?, deadline_source) WHERE id=?",
                    (title, module, start_date.isoformat(), deadline.isoformat(), deadline_source, assignment_id))
        if turnitin_url is not None:
            con.execute("UPDATE assignments SET turnitin_url=? WHERE id=?", (turnitin_url.strip() or None,
                                                                              assignment_id))


def update_step(step_id: int, title: str, description: str, role: str | None, est_hours: float, due: date,
                depends_on: list[int]):
    with connect() as con:
        con.execute("UPDATE subtasks SET title=?, description=?, role=?, est_hours=?, planned_due=?, depends_on=?, "
                    "updated_at=? WHERE id=?",
                    (title, description, role, float(est_hours), due.isoformat(),
                     ",".join(map(str, depends_on)) or None, clock.now().isoformat(timespec="seconds"), step_id))


def rename_role_in_steps(assignment_id: int, old: str, new: str):
    with connect() as con:
        con.execute("UPDATE subtasks SET role=? WHERE assignment_id=? AND role=?", (new, assignment_id, old))


def set_dependencies(step_id: int, depends_on: list[int]):
    with connect() as con:
        con.execute("UPDATE subtasks SET depends_on=? WHERE id=?", (",".join(map(str, depends_on)) or None, step_id))


def update_assignment(assignment_id: int, title: str, module: str, deadline: date, subtasks: list[dict],
                      start_date: date | None = None, deadline_source: str | None = None):
    """Save edits from My Tasks. subtasks: dicts with optional 'id' (existing step) plus title, description,
    est_hours, planned_due, status, role. Steps missing from the list are deleted."""
    with connect() as con:
        con.execute("UPDATE assignments SET title=?, module=?, deadline=?, "
                    "start_date=COALESCE(?, start_date), deadline_source=COALESCE(?, deadline_source) WHERE id=?",
                    (title, module, deadline.isoformat(), start_date.isoformat() if start_date else None,
                     deadline_source, assignment_id))
        keep = [int(s["id"]) for s in subtasks if s.get("id")]
        if keep:
            con.execute(f"DELETE FROM subtasks WHERE assignment_id=? AND id NOT IN ({','.join('?' * len(keep))})",
                        (assignment_id, *keep))
        else:                                   # every old step was removed (NOT IN (NULL) would delete nothing)
            con.execute("DELETE FROM subtasks WHERE assignment_id=?", (assignment_id,))
        ids = []
        for i, s in enumerate(subtasks, start=1):
            due = s["planned_due"].isoformat() if isinstance(s["planned_due"], date) else s["planned_due"]
            status = s.get("status") or "todo"
            ids.append(int(s["id"]) if s.get("id") else None)
            if s.get("id"):
                con.execute("UPDATE subtasks SET seq=?, title=?, description=?, est_hours=?, planned_due=?, status=?, "
                            "completed_at=CASE WHEN ?='done' THEN COALESCE(completed_at, ?) ELSE NULL END, role=?, "
                            "phase=? WHERE id=? AND assignment_id=?",
                            (i, s["title"], s.get("description") or "", float(s["est_hours"]), due, status,
                             status, clock.today().isoformat(), s.get("role"), s.get("phase"), int(s["id"]),
                             assignment_id))
            else:
                ids[-1] = con.execute(
                    "INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, "
                    "status, completed_at, role, phase, kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (assignment_id, i, s["title"], s.get("description") or "", float(s["est_hours"]), due,
                     status, clock.today().isoformat() if status == "done" else None, s.get("role"),
                     s.get("phase"), s.get("kind"))).lastrowid
        if any("after" in s for s in subtasks):
            _save_dependencies(con, subtasks, ids)


def replace_subtask(subtask_id: int, parts: list[dict]):
    """'Break down further': replace one step with smaller ones. Their mini-deadlines are spread between the
    previous step's deadline and this step's deadline, by hours; later steps move down in the order."""
    with connect() as con:
        old = con.execute("SELECT * FROM subtasks WHERE id=?", (subtask_id,)).fetchone()
        if old is None or not parts:
            return
        a = con.execute("SELECT start_date, created_at FROM assignments WHERE id=?", (old["assignment_id"],)).fetchone()
        prev = con.execute("SELECT MAX(planned_due) AS d FROM subtasks WHERE assignment_id=? AND seq<?",
                           (old["assignment_id"], old["seq"])).fetchone()["d"]
        begin = max(date.fromisoformat((prev or a["start_date"] or a["created_at"])[:10]), clock.today())
        end = max(date.fromisoformat(old["planned_due"]), begin)
        total = sum(float(p["est_hours"]) for p in parts) or 1
        con.execute("UPDATE subtasks SET seq = seq + ? WHERE assignment_id=? AND seq>?",
                    (len(parts) - 1, old["assignment_id"], old["seq"]))
        cum, new_ids = 0.0, []
        for k, p in enumerate(parts):
            cum += float(p["est_hours"])
            due = begin + (end - begin) * (cum / total) if k < len(parts) - 1 else end
            # part 1 waits for what the old step waited for; every later part waits for the part before it
            deps = old["depends_on"] if k == 0 else str(new_ids[-1])
            new_ids.append(con.execute(
                "INSERT INTO subtasks (assignment_id, seq, title, description, est_hours, planned_due, "
                "role, phase, depends_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (old["assignment_id"], old["seq"] + k, p["title"], p.get("description") or "",
                 float(p["est_hours"]), (due if isinstance(due, date) else end).isoformat(),
                 p.get("role", old["role"]), p.get("phase", old["phase"]), deps)).lastrowid)
        con.execute("UPDATE comments SET subtask_id=? WHERE subtask_id=?", (new_ids[0], subtask_id))
        for row in con.execute("SELECT id, depends_on FROM subtasks WHERE assignment_id=? AND depends_on IS NOT NULL",
                               (old["assignment_id"],)).fetchall():      # whoever waited for it now waits for the last part
            ids = [x for x in (row["depends_on"] or "").split(",") if x]
            if str(subtask_id) in ids:
                ids = [str(new_ids[-1]) if x == str(subtask_id) else x for x in ids]
                con.execute("UPDATE subtasks SET depends_on=? WHERE id=?", (",".join(ids), row["id"]))
        con.execute("DELETE FROM subtasks WHERE id=?", (subtask_id,))
    enforce_dependencies(old["assignment_id"])


JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"         # no 0/O or 1/I, easy to read out loud


def _new_join_code(con) -> str:
    while True:
        code = "".join(secrets.choice(JOIN_ALPHABET) for _ in range(6))
        if not con.execute("SELECT 1 FROM assignments WHERE join_code=?", (code,)).fetchone():
            return code


def set_meeting_settings(assignment_id: int, auto: bool, minutes: int, link: str):
    with connect() as con:
        con.execute("UPDATE assignments SET auto_meetings=?, meeting_minutes=?, meeting_link=? WHERE id=?",
                    (int(bool(auto)), int(minutes), (link or "").strip() or None, assignment_id))


def ensure_join_code(assignment_id: int) -> str:
    with connect() as con:
        row = con.execute("SELECT join_code FROM assignments WHERE id=?", (assignment_id,)).fetchone()
        if row and row["join_code"]:
            return row["join_code"]
        code = _new_join_code(con)
        con.execute("UPDATE assignments SET join_code=? WHERE id=?", (code, assignment_id))
        return code


def _save_dependencies(con, subtasks: list[dict], ids: list[int]):
    """Steps refer to the steps they wait for by title ('after': [titles]); store them as ids."""
    by_title = {}
    for s, sid in zip(subtasks, ids):
        by_title.setdefault(str(s["title"]).strip().lower(), sid)
    for s, sid in zip(subtasks, ids):
        after = s.get("after")
        if after is None or isinstance(after, float):            # NaN from a table
            after = []
        deps = [by_title[t.strip().lower()] for t in after if isinstance(t, str) and t.strip().lower() in by_title]
        deps = [d for d in dict.fromkeys(deps) if d != sid]
        con.execute("UPDATE subtasks SET depends_on=? WHERE id=?", (",".join(map(str, deps)) or None, sid))


def get_assignment(assignment_id: int) -> dict | None:
    with connect() as con:
        row = con.execute("SELECT a.*, u.username AS owner FROM assignments a JOIN users u ON u.id = a.user_id "
                          "WHERE a.id=?", (assignment_id,)).fetchone()
    return dict(row) if row else None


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
            (user_id, clock.now().isoformat(timespec="seconds"), *[int(a) for a in answers], float(score),
             programme, year, comment))
    return cur.lastrowid


def list_sus() -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT s.*, u.username FROM sus_responses s JOIN users u ON u.id = s.user_id "
                           "ORDER BY s.created_at").fetchall()
    return [dict(r) for r in rows]
