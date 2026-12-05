"""Shared test setup.

- Every test gets its own empty SQLite database in a temporary folder (data/app.db is never used). With
  STM_TEST_DATABASE_URL set, the same tests run on that Postgres database instead (tables are emptied before
  each test).
- The real LLM key in .streamlit/secrets.toml is hidden: no test calls the live AI by accident (tests that need
  the AI use a mocked client, see test_llm.py).
- At the end the real data/app.db is checked: no user created by a test may appear in it. (A byte-for-byte check
  is not used because the owner's own running app may write to app.db at the same time.)
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REAL_DB = ROOT / "data" / "app.db"
PG_URL = os.environ.get("STM_TEST_DATABASE_URL")
if not PG_URL:
    os.environ.pop("DATABASE_URL", None)

from core import db, llm  # noqa: E402

db.DB_PATH = Path(tempfile.mkdtemp()) / "import.db"        # nothing touches app.db, even at import time
_REAL_SECRET = llm._get_secret
_HIDDEN = {"LLM_API_KEY", "LLM_MODEL", "LLM_FALLBACK_MODELS", "LLM_BASE_URL"}


CREATED: set = set()
_real_create = db.create_user


def _recording_create(username, password=None):
    CREATED.add(db.normalise_username(username))
    return _real_create(username, password)


db.create_user = _recording_create


def _real_usernames() -> set:
    if not REAL_DB.exists():
        return set()
    con = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)          # read-only: the real file is never written
    try:
        return {r[0] for r in con.execute("SELECT username FROM users")}
    finally:
        con.close()


@pytest.fixture(scope="session", autouse=True)
def real_db_untouched():
    before = _real_usernames()
    yield
    leaked = (CREATED - before) & _real_usernames()
    assert not leaked, f"test users found in data/app.db: {sorted(leaked)}"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "_get_secret", lambda name, default=None:
                        default if name in _HIDDEN else _REAL_SECRET(name, default))
    if PG_URL:
        monkeypatch.setenv("DATABASE_URL", PG_URL)
        db.init_db()
        with db.connect() as con:
            tables = [r["tablename"] for r in con.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
            con.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE")
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        db.DB_PATH = tmp_path / "test.db"
    db.init_db()
    yield tmp_path


# ---------------- small helpers used by several test files ----------------
def make_user(name, password="password1", **profile):
    u = db.create_user(name, password)
    if profile:
        db.save_profile(u["id"], profile.get("answers", {}), profile["risk_level"], profile.get("probs", {}),
                        profile.get("daily_hours", 3))
    return db.get_user(u["id"])


def make_group(leader, members, steps, title="Group project", days=21, start=None):
    """members: {role: username or ''}; steps: [(title, hours, role, due_in_days, extra dict)]."""
    from datetime import timedelta
    from core import clock
    T = clock.today()
    subs = [{"title": t, "est_hours": h, "role": r, "planned_due": T + timedelta(days=d), **(x or {})}
            for t, h, r, d, x in steps]
    aid = db.create_assignment(leader["id"], title, "", "SE", T + timedelta(days=days), True, "template", subs,
                               [{"name": r, "member": m} for r, m in members.items()], start_date=start)
    return aid


def app_test(user=None, page=None, **state):
    """Run the real app (app.py + navigation) like a browser, optionally signed in and on one page."""
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    if user:
        at.session_state["user_id"] = user["id"]
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    if user and page:
        at.switch_page(f"views/{page}.py").run()
    return at


def page_text(at) -> str:
    parts = []
    for kind in ("markdown", "caption", "title", "header", "subheader", "success", "info", "warning", "error",
                 "text", "code"):
        parts += [str(getattr(e, "value", "")) for e in getattr(at, kind)]
    return "\n".join(parts)
