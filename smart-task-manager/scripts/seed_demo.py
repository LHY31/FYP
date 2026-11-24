"""Create a demo user 'demo' with realistic assignments (for screenshots and the viva demo).
Run from the project folder:  python scripts/seed_demo.py
"""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import clock, db                                   # noqa: E402
from core.risk import predict_student_risk, load_model  # noqa: E402
from core.scheduler import schedule                   # noqa: E402
from core.templates import assign_roles, build_from_template  # noqa: E402

db.init_db()
T = clock.today()
u = db.get_or_create_user("demo")
teammate = db.get_or_create_user("alex")              # second account to show shared group work
with db.connect() as con:
    con.execute("DELETE FROM assignments WHERE user_id=?", (u["id"],))

_, meta = load_model()
answers = {f: meta["feature_medians"].get(f) for f in meta["numeric_features"]}
answers.update(mental_state="Distracted", procrastination_index=8, consistency_score=4, study_hours_per_day=3.0,
               focus_score=5, burnout_risk=6, stress_level=7)
r = predict_student_risk(answers)
db.save_profile(u["id"], answers, r["risk_level"], r["probabilities"], daily_hours=3.0)
# semester calendar: today is in teaching Week 10 of 14 (assignments copy this, so alex sees the same weeks)
db.set_semester(u["id"], T - timedelta(days=T.weekday()) - timedelta(weeks=9), 14)

# (title, module, template, hours, started N days ago, deadline in N days, steps done, group roles)
demo = [
    ("Data Mining individual report", "DMTA", "Written report / essay", 20, 10, 8, 2, None),
    ("Mobile app group project", "MAD", "Programming / system project", 40, 14, 20, 3,
     [("Project Manager", "demo"), ("Developer", "alex"), ("UI Designer", "")]),
    ("Cloud computing presentation", "CC", "Presentation", 12, 3, 19, 0, None),
    ("Statistics mid-term revision", "STAT", "Exam / test revision", 10, 2, 5, 1, None),
    ("Research methods literature review", "RMCT", "Written report / essay", 16, 1, 21, 0, None),
]
for title, module, tmpl, hours, ago, due, n_done, roles in demo:
    subs = build_from_template(tmpl, hours)
    subs = assign_roles(subs, [name for name, _ in roles or []])
    planned = schedule(subs, T + timedelta(days=due), start=T - timedelta(days=ago))
    aid = db.create_assignment(u["id"], title, f"Demo: {title}", module, T + timedelta(days=due), bool(roles),
                               "template", planned, [{"name": n, "member": m} for n, m in roles or []],
                               start_date=T - timedelta(days=ago))
    with db.connect() as con:
        con.execute("UPDATE assignments SET created_at=? WHERE id=?", ((T - timedelta(days=ago)).isoformat(), aid))
    for s in db.list_subtasks(aid)[:n_done]:
        db.set_subtask_status(s["id"], True)
print("Demo user 'demo' created with", len(demo), "assignments. Sign in with username: demo")
print("Teammate 'alex' is the Developer in 'Mobile app group project' — sign in as alex to see it shared.")
