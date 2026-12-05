"""Database: fresh creation, migration of older databases (a copy of the real backup and a very old schema),
foreign-key clean-up. The same suite runs on Postgres with STM_TEST_DATABASE_URL (see conftest.py)."""
import shutil
import sqlite3
from datetime import timedelta

import pytest

from conftest import PG_URL, ROOT, app_test, make_user
from core import clock, db
from core.ui import load_overview

T = clock.today()
TABLES = {"users", "assignments", "subtasks", "roles", "sus_responses", "turnitin_checks", "meetings",
          "meeting_rsvps", "meeting_actions", "comments", "notifications", "activity", "app_meta"}


def tables():
    with db.connect() as con:
        if db.is_postgres():
            return {r["tablename"] for r in con.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()}
        return {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_fresh_database_has_every_table_and_init_is_repeatable():
    assert TABLES <= tables()
    db.init_db()
    db.init_db()                                           # running the migrations again changes nothing
    assert TABLES <= tables()


def test_deleting_an_assignment_removes_its_steps_and_roles():
    u = make_user("fk_user")
    aid = db.create_assignment(u["id"], "To delete", "", "", T + timedelta(days=5), True, "template",
                               [{"title": "s", "est_hours": 1, "planned_due": T}], [{"name": "Lead", "member": "fk_user"}])
    db.delete_assignment(aid)
    assert db.list_subtasks(aid) == [] and db.list_roles(aid) == [] and db.get_assignment(aid) is None


BACKUPS = sorted((ROOT / "data").glob("app_backup_*.db"))


@pytest.mark.skipif(PG_URL is not None or not BACKUPS, reason="needs SQLite and a backup of the real database")
def test_migrating_a_copy_of_the_real_backup(tmp_path):
    copy = tmp_path / "migrate.db"
    shutil.copy(BACKUPS[-1], copy)                         # the real backup itself is never opened for writing
    before = {}
    con = sqlite3.connect(copy)
    for t in ("users", "assignments", "subtasks"):
        before[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    con.close()
    db.DB_PATH = copy
    db.init_db()
    with db.connect() as con:
        for t, n in before.items():
            assert con.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] == n
    with db.connect() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM users").fetchall()]
    assert ids
    for uid in ids:                                          # every account in the copy still opens its pages
        u = db.get_user(uid)
        load_overview(u)
        for page in ("dashboard", "my_tasks", "team", "history"):
            at = app_test(u, page)
            assert not at.exception, (uid, page, [str(e.value)[:200] for e in at.exception])


OLD_SCHEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL,
    profile_json TEXT, risk_level TEXT, risk_probs TEXT, daily_hours REAL DEFAULT 3);
CREATE TABLE assignments (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL,
    description TEXT, module TEXT, deadline TEXT NOT NULL, is_group INTEGER DEFAULT 0, source TEXT,
    created_at TEXT NOT NULL);
CREATE TABLE subtasks (id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER NOT NULL, seq INTEGER,
    title TEXT NOT NULL, description TEXT, est_hours REAL, planned_due TEXT, status TEXT DEFAULT 'todo',
    completed_at TEXT, role TEXT);
CREATE TABLE roles (id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER NOT NULL, name TEXT, member TEXT);
INSERT INTO users (username, created_at) VALUES ('olduser', '2025-01-01T10:00:00');
INSERT INTO assignments (user_id, title, deadline, created_at) VALUES (1, 'Old essay', '2027-02-01', '2025-01-02');
INSERT INTO subtasks (assignment_id, seq, title, est_hours, planned_due) VALUES (1, 1, 'Old step', 2, '2027-01-20');
"""


@pytest.mark.skipif(PG_URL is not None, reason="SQLite file migration")
def test_migrating_a_very_old_schema(tmp_path):
    old = tmp_path / "old.db"
    con = sqlite3.connect(old)
    con.executescript(OLD_SCHEMA)
    con.close()
    db.DB_PATH = old
    db.init_db()
    u = db.get_user_by_name("olduser")
    assert u and u["password_hash"] is None                           # migrated column, no password yet
    a = db.list_assignments(u["id"])[0]
    assert a["title"] == "Old essay" and db.list_subtasks(a["id"])[0]["title"] == "Old step"
    assert TABLES <= tables()
    at = app_test(u, "my_tasks")
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
