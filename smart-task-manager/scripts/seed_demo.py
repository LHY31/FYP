"""Create a demo user 'demo' with realistic assignments (for screenshots and the viva demo).
Run from the project folder:  python scripts/seed_demo.py
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import clock, db                                   # noqa: E402
from core.risk import predict_student_risk, load_model  # noqa: E402
from core.scheduler import schedule                   # noqa: E402
from core import collab, meetings, turnitin            # noqa: E402
from core.templates import (assign_roles, build_from_template, infer_dependencies, order_by_phase,  # noqa: E402
                            split_long_steps)

db.init_db()
T = clock.today()
DEMO_PASSWORD = "demo1234"
u = db.get_or_create_user("demo")
teammate = db.get_or_create_user("alex")              # demo group of 3: demo (leader), alex and sam
sam = db.get_or_create_user("sam")
for x in (u, teammate, sam):                          # the demo accounts always have the demo password
    db.set_password(x["id"], DEMO_PASSWORD)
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
     [("Project Manager", "demo"), ("Developer", "alex"), ("UI Designer", "sam")]),
    ("Cloud computing presentation", "CC", "Presentation", 12, 3, 19, 0, None),
    ("Statistics mid-term revision", "STAT", "Exam / test revision", 10, 2, 5, 1, None),
    ("Research methods literature review", "RMCT", "Written report / essay", 16, 1, 21, 0, None),
]
for title, module, tmpl, hours, ago, due, n_done, roles in demo:
    subs = infer_dependencies(order_by_phase(split_long_steps(build_from_template(tmpl, hours))))
    subs = assign_roles(subs, [name for name, _ in roles or []])
    if turnitin.checkpoint_applies(title, "", tmpl):              # not for exam revision / talk-only work
        subs = turnitin.add_checkpoint(subs, [name for name, _ in roles or []], "", turnitin.DEFAULT_TARGET)
    planned = schedule(subs, T + timedelta(days=due), start=T - timedelta(days=ago))
    aid = db.create_assignment(u["id"], title, f"Demo: {title}", module, T + timedelta(days=due), bool(roles),
                               "template", planned, [{"name": n, "member": m} for n, m in roles or []],
                               start_date=T - timedelta(days=ago))
    with db.connect() as con:
        con.execute("UPDATE assignments SET created_at=? WHERE id=?", ((T - timedelta(days=ago)).isoformat(), aid))
    for s in db.list_subtasks(aid)[:n_done]:
        db.set_subtask_status(s["id"], True)
    if roles:
        group_id = aid

# ---------------- the demo group: statuses, a block, a review, comments, notifications, activity ----------------
by_name = {x["username"]: x for x in (db.get_user(u["id"]), db.get_user(teammate["id"]), db.get_user(sam["id"]))}
collab.announce_new_assignment(group_id, by_name["demo"])
collab.log(group_id, by_name["alex"], "joined as Developer")
collab.log(group_id, by_name["sam"], "joined as UI Designer")
steps = db.list_subtasks(group_id)
owner = {s["id"]: collab.owner_of_step(s, db.get_assignment(group_id), db.list_roles(group_id)) for s in steps}
todo = [s for s in steps if s["status"] != "done"]
first_of = lambda who: next((s for s in todo if owner[s["id"]] == who), None)
if (s := first_of("alex")):
    collab.set_status(s["id"], "in_progress", by_name["alex"])
    collab.add_comment(s["id"], by_name["alex"], "Started on this — @demo can you check the API list in the brief?")
    collab.set_status(s["id"], "done", by_name["alex"])              # alex is not the reviewer -> Ready for review
if (s := first_of("sam")):
    collab.set_status(s["id"], "blocked", by_name["sam"], "Waiting for the colour palette from the client")
    collab.add_comment(s["id"], by_name["sam"], "Draft screens: https://example.com/figma-demo (links are fine)")
if (s := first_of("demo")):
    collab.set_status(s["id"], "in_progress", by_name["demo"])
# ---------------- demo meetings: availability, a past phase review with notes, an upcoming catch-up ----------------
db.set_availability(u["id"], ["Mon-Evening", "Tue-Afternoon", "Wed-Evening", "Thu-Afternoon", "Sat-Morning"])
db.set_availability(teammate["id"], ["Tue-Afternoon", "Wed-Evening", "Thu-Afternoon", "Fri-Evening"])
db.set_availability(sam["id"], ["Wed-Evening", "Thu-Afternoon", "Sat-Morning", "Sun-Evening"])
group = db.get_assignment(group_id)
leader = db.get_user(u["id"])
# the status changes above already made the app suggest "Phase review: Design" -> use that one (held 3 days ago)
past_id = next((m["id"] for m in meetings.list_meetings(group_id, ("suggested", "tentative"))
                if m["kind"] == "phase_review"), None) or meetings.create_manual(group, leader)
with db.connect() as con:
    con.execute("UPDATE meetings SET kind='phase_review', phase='Design', title='Phase review: Design', "
                "reason='every step of Design is done' WHERE id=?", (past_id,))
meetings.schedule(past_id, datetime.combine(T - timedelta(days=3), datetime.min.time()).replace(hour=20), 45,
                  "Library discussion room 2", meetings.build_agenda(group), leader)
meetings.set_rsvp(past_id, db.get_user(teammate["id"]), "going")
meetings.set_rsvp(past_id, db.get_user(sam["id"]), "going")
meetings.save_notes(past_id, "- Design signed off.\n- alex starts the core features; sam finishes the screens.\n"
                             "- Next check-in after the first features work.", leader)
act = meetings.add_action(past_id, "Share the API list with the team", "alex", T + timedelta(days=2), leader)
meetings.action_to_step(act, leader, hours=1)
next_id = meetings.create_manual(group, leader)
with db.connect() as con:
    con.execute("UPDATE meetings SET kind='catch_up', title='Catch-up meeting', "
                "reason='a step is blocked (colour palette)' WHERE id=?", (next_id,))
slot = meetings.best_slots(group)[0]
meetings.schedule(next_id, datetime.fromisoformat(f"{slot['date']}T{slot['time']}"), 30,
                  "https://meet.example.com/mad-group", meetings.build_agenda(group, meetings.get_meeting(next_id)), leader)
meetings.set_rsvp(next_id, db.get_user(teammate["id"]), "going")
meetings.set_rsvp(next_id, db.get_user(sam["id"]), "cannot")
# ---------------- fully automatic meetings: a second group project, meetings planned when it is saved ----------------
auto_steps = infer_dependencies(order_by_phase(split_long_steps(build_from_template("Programming / system project", 36))))
auto_steps = assign_roles(auto_steps, ["Project Manager", "Developer", "UI Designer"])
auto_steps = turnitin.add_checkpoint(auto_steps, ["Project Manager", "Developer", "UI Designer"], "",
                                     turnitin.DEFAULT_TARGET)
auto_id = db.create_assignment(u["id"], "Software engineering group project", "Demo: automatic meetings", "SE",
                               T + timedelta(days=24), True, "template",
                               schedule(auto_steps, T + timedelta(days=24), start=T),
                               [{"name": "Project Manager", "member": "demo"}, {"name": "Developer", "member": "alex"},
                                {"name": "UI Designer", "member": "sam"}], start_date=T)
db.set_meeting_settings(auto_id, True, 45, "https://meet.example.com/se-group")
collab.announce_new_assignment(auto_id, leader)
planned = meetings.plan_meetings(db.get_assignment(auto_id))          # kick-off, phase reviews, final check (tentative)
kick = meetings.get_meeting(planned[0])
meetings.set_rsvp(kick["id"], leader, "going")
meetings.set_rsvp(kick["id"], db.get_user(teammate["id"]), "going")   # 2 of 3 going -> confirmed automatically
if len(planned) > 1:
    second = meetings.get_meeting(planned[1])
    meetings.set_rsvp(second["id"], db.get_user(teammate["id"]), "cannot")
    meetings.set_rsvp(second["id"], db.get_user(sam["id"]), "cannot")  # 2 of 3 can't -> moved to the next best slot
# ---------------- Turnitin: one result above the target (amber warning), one finished assignment for History ----------------
tii = next(x for x in db.list_subtasks(group_id) if x.get("kind") == "turnitin")
turnitin.record(group_id, tii["id"], db.get_user(teammate["id"]), 27, 8, "Methodology section copied from the template",
                T - timedelta(days=1))
done_id = db.create_assignment(u["id"], "Cloud computing lab report", "Demo: finished", "CC", T - timedelta(days=6), False,
                               "template", schedule(turnitin.add_checkpoint(infer_dependencies(order_by_phase(split_long_steps(
                                   build_from_template("Written report / essay", 8)))), [], "", 20),
                                   T - timedelta(days=6), start=T - timedelta(days=20)), start_date=T - timedelta(days=20))
for x in db.list_subtasks(done_id):
    if x.get("kind") == "turnitin":
        turnitin.record(done_id, x["id"], leader, 12, None, "", T - timedelta(days=9))
    with db.connect() as con:
        con.execute("UPDATE subtasks SET status='done', completed_at=? WHERE id=?", (x["planned_due"], x["id"]))
code = db.ensure_join_code(group_id)
print("Demo user 'demo' created with", len(demo), "assignments.")
print(f"Sign in as demo, alex or sam — password for all three: {DEMO_PASSWORD}")
print(f"Demo group 'Mobile app group project': demo leads, alex = Developer, sam = UI Designer (join code {code}).")
print(f"Demo meetings: a past phase review with notes, and a catch-up on {slot['date']} {slot['time']}.")
print(f"Automatic meetings: 'Software engineering group project' got {len(planned)} planned meetings "
      "(kick-off confirmed by RSVPs, the next one moved because 2 of 3 can't come).")
