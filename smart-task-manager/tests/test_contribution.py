"""Contribution matrix and weekly summary, on a temporary database (app.db is never touched).
Run:  python tests/test_contribution.py   (or: pytest tests)"""
import io
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)                          # always SQLite here

from core import clock, db, reports, turnitin  # noqa: E402

T = clock.today()


def _setup():
    db.DB_PATH = Path(tempfile.mkdtemp()) / "test.db"
    db.init_db()
    lead, dev = db.get_or_create_user("m_lead"), db.get_or_create_user("m_dev")
    D = lambda d: T + timedelta(days=d)
    steps = [
        {"title": "Draw the ERD", "est_hours": 4, "planned_due": D(-5), "role": "Lead"},            # done on time
        {"title": "Write the report", "est_hours": 2, "planned_due": D(-4), "role": "Lead"},        # done 2 days late
        {"title": "Create the tables", "est_hours": 6, "planned_due": D(-3), "role": "Dev"},        # done on time
        {"title": "Write the queries", "est_hours": 3, "planned_due": D(2), "role": "Dev"},         # to do, due soon
        {"title": "Dev: Run the Turnitin check on your section (target ≤ 20%)", "est_hours": 1,
         "planned_due": D(5), "role": "Dev", "kind": "turnitin"},
        {"title": "Design the screens", "est_hours": 2, "planned_due": D(-1), "role": "Designer"},  # open role, late
    ]
    aid = db.create_assignment(lead["id"], "Matrix test", "", "MT", D(20), True, "template", steps,
                               [{"name": "Lead", "member": "m_lead"}, {"name": "Dev", "member": "m_dev"},
                                {"name": "Designer", "member": ""}])
    ids = {s["title"]: s["id"] for s in db.list_subtasks(aid)}
    with db.connect() as con:
        for title, done_on in (("Draw the ERD", D(-6)), ("Write the report", D(-2)), ("Create the tables", D(-3))):
            con.execute("UPDATE subtasks SET status='done', completed_at=? WHERE id=?", (done_on.isoformat(), ids[title]))
    turnitin.record(aid, ids["Dev: Run the Turnitin check on your section (target ≤ 20%)"], dev, 12, None, "")
    return db.get_assignment(aid), lead, dev


def test_matrix_numbers():
    a, lead, dev = _setup()
    rows = {r["role"]: r for r in reports.contribution_matrix(a)}
    # done hours: Lead 4 + 2 = 6, Dev 6 -> total 12
    assert (rows["Lead"]["done"], rows["Lead"]["assigned"], rows["Lead"]["hours_done"]) == (2, 2, 6)
    assert (rows["Dev"]["done"], rows["Dev"]["assigned"], rows["Dev"]["hours_done"]) == (1, 3, 6)
    assert rows["Lead"]["share_pct"] == 50 and rows["Dev"]["share_pct"] == 50 and rows["Designer"]["share_pct"] == 0
    assert rows["Lead"]["on_time_pct"] == 50 and rows["Dev"]["on_time_pct"] == 100
    assert rows["Designer"]["on_time_pct"] is None and rows["Designer"]["member"] == ""
    assert rows["Dev"]["turnitin"] == 12 and rows["Lead"]["turnitin"] is None


def test_visibility_and_files():
    a, lead, dev = _setup()
    assert len(reports.visible_rows(a, "m_lead")) == 3                  # leader: everyone
    assert [r["member"] for r in reports.visible_rows(a, "m_dev")] == ["m_dev"]   # member: own row only
    csv = reports.matrix_csv(a, reports.contribution_matrix(a)).decode()
    assert csv.splitlines()[0] == "Role,Member,Steps done / assigned,Hours done,Share of done hours %,On-time steps %,Turnitin %"
    assert "Dev,m_dev,1 / 3,6,50,100,12" in csv
    from docx import Document
    doc = Document(io.BytesIO(reports.matrix_docx(a, reports.contribution_matrix(a))))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Workload matrix – Matrix test" in text and "Generated from task records in Smart Task Manager on" in text
    assert text.count("Signature: ____") == 3 and len(doc.tables[0].rows) == 4


def test_weekly_summary():
    a, lead, dev = _setup()
    text = reports.weekly_summary(a)
    assert "✅ Done this week (3):" in text and "• m_lead: Write the report" in text
    assert "• m_lead: Design the screens — 1 day late" in text              # open role -> the leader
    assert "• m_dev: Write the queries (" in text and "🔍 Turnitin: 12% (target ≤ 20%) ✅" in text
    reports.post_summary(a, lead, text)
    from core import collab
    assert any(n["body"].startswith("Weekly summary for “Matrix test”") for n in collab.list_notifications(dev["id"]))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
