"""Accounts: unique usernames, sign in vs. create account. Uses a temporary SQLite database (app.db is never
touched). Run:  python tests/test_accounts.py   (or: pytest tests)"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("DATABASE_URL", None)                          # always SQLite here

from core import clock, db  # noqa: E402


def _setup():
    db.DB_PATH = Path(tempfile.mkdtemp()) / "test.db"
    db.init_db()


def _app():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=60)
    at.run()
    return at


def _sign_in(at, name, password):
    at.text_input(key="li_user").input(name)
    at.text_input(key="li_pw").input(password)
    next(b for b in at.button if b.label == "Sign in").click().run()
    return at


def test_duplicate_username_rejected_any_case():
    _setup()
    db.register_user("hongyu", "password1")
    for name in ("hongyu", "HongYu", "  HONGYU "):
        try:
            db.register_user(name, "password2")
        except db.UsernameTaken:
            pass
        else:
            raise AssertionError(f"{name!r} was registered twice")
    # the UNIQUE constraint itself (two people registering at the same moment, both past the "taken?" check)
    try:
        db.create_user("HONGYU", "password3")
    except db.UsernameTaken:
        pass
    else:
        raise AssertionError("create_user did not raise UsernameTaken")
    assert db.username_taken("Hongyu") and not db.username_taken("someone_else")
    assert db.username_problem("ab") and db.username_problem("has space") and not db.username_problem("a.b_c-1")


def test_unknown_username_does_not_create_user():
    _setup()
    at = _sign_in(_app(), "ghost", "whatever123")
    assert db.get_user_by_name("ghost") is None
    assert "user_id" not in at.session_state
    assert any("No account with this username" in e.value for e in at.error)


def test_wrong_and_right_password():
    _setup()
    db.register_user("member1", "correct-horse")
    at = _sign_in(_app(), "member1", "wrong-horse")
    assert "user_id" not in at.session_state and any(e.value == "Wrong password." for e in at.error)
    at = _sign_in(_app(), "Member1", "correct-horse")
    assert at.session_state["user_id"] == db.get_user_by_name("member1")["id"]
    assert db.check_password(db.get_user_by_name("member1"), "correct-horse")
    assert not db.check_password(db.get_user_by_name("member1"), "wrong-horse")


def test_member_who_registers_later_sees_the_group():
    _setup()
    lead = db.register_user("leader1", "password1")
    aid = db.create_assignment(lead["id"], "Group report", "", "SE", clock.today() + timedelta(days=14), True,
                               "template", [{"title": "Write the intro", "est_hours": 2,
                                             "planned_due": clock.today() + timedelta(days=3), "role": "Writer"}],
                               [{"name": "Lead", "member": "leader1"}, {"name": "Writer", "member": "late_joiner"}])
    assert "late_joiner" not in db.existing_usernames(["late_joiner"])         # shown as "not registered yet"
    joiner = db.register_user("Late_Joiner", "password1")
    assert any(a["id"] == aid for a in db.list_assignments(joiner["id"]))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
