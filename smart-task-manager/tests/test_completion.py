"""A group assignment is Completed only when the whole group is done. Temporary SQLite database.
Run:  python tests/test_completion.py   (or: pytest tests)"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("DATABASE_URL", None)                          # always SQLite here

from core import clock, db  # noqa: E402
from core.ui import load_overview  # noqa: E402

T = clock.today()


def _setup():
    db.DB_PATH = Path(tempfile.mkdtemp()) / "test.db"
    db.init_db()
    lead, dev = db.create_user("c_lead", "password1"), db.create_user("c_dev", "password1")
    steps = [{"title": "Plan the work", "est_hours": 2, "planned_due": T + timedelta(days=1), "role": "Lead"},
             {"title": "Build the app", "est_hours": 3, "planned_due": T + timedelta(days=2), "role": "Dev"},
             {"title": "Submit the assignment", "est_hours": 0.5, "planned_due": T + timedelta(days=5),
              "role": "Lead", "kind": "submit"}]
    aid = db.create_assignment(lead["id"], "Team project", "", "SE", T + timedelta(days=7), True, "template", steps,
                               [{"name": "Lead", "member": "c_lead"}, {"name": "Dev", "member": "c_dev"}])
    by = {s["title"]: s for s in db.list_subtasks(aid)}
    return lead, dev, aid, by


def _done(step_id):
    with db.connect() as con:
        con.execute("UPDATE subtasks SET status='done', completed_at=? WHERE id=?", (clock.today().isoformat(), step_id))


def _item(user, aid):
    return next(a for a in load_overview(db.get_user(user["id"])) if a["id"] == aid)


def test_my_part_done_but_team_not():
    lead, dev, aid, by = _setup()
    _done(by["Build the app"]["id"])
    a = _item(dev, aid)
    assert a["part_done"] and a["risk"]["level"] == "Low"             # not "Done" -> stays under All / Group work
    assert a["team"] == {"done": 1, "total": 3, "left": 2, "complete": False}
    assert _item(lead, aid)["risk"]["level"] != "Done" and not _item(lead, aid)["part_done"]


def test_completed_when_every_step_done_or_submitted():
    lead, dev, aid, by = _setup()
    _done(by["Build the app"]["id"])
    _done(by["Submit the assignment"]["id"])                            # submitted, one step still open
    for u in (lead, dev):
        a = _item(u, aid)
        assert a["risk"]["level"] == "Done" and a["team"]["complete"] and not a["part_done"]


def test_my_tasks_page_shows_part_done_chip_and_counts():
    lead, dev, aid, by = _setup()
    _done(by["Build the app"]["id"])
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=60)
    at.session_state["user_id"] = dev["id"]
    at.run()
    at.switch_page("views/my_tasks.py").run()
    assert not at.exception, [str(e.value) for e in at.exception]
    page = " ".join(str(m.value) for m in at.markdown)
    assert "Your part is done" in page and "Team: 1 of 3 steps" in page
    pills = at.button_group[0].options if at.button_group else []
    labels = " ".join(str(o) for o in pills)
    assert "Completed · " not in labels, labels


def test_history_does_not_call_an_unfinished_group_completed():
    """BUG-03: History used only the member's own steps, so a group the team had not finished showed as
    'Completed' in History while My tasks still listed it as active."""
    lead, dev, aid, by = _setup()
    _done(by["Build the app"]["id"])
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=60)
    at.session_state["user_id"] = dev["id"]
    at.run()
    at.switch_page("views/history.py").run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert not any("Team project" in e.label for e in at.expander)        # not in History yet


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
