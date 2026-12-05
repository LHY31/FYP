"""core/meetings.py (best slot, plan, auto-confirm, auto-move, cooldown) and core/turnitin.py (target, gate,
override)."""
from datetime import datetime, timedelta

import pytest

from conftest import make_group, make_user
from core import clock, collab, db, meetings, turnitin

T = clock.today()


def _team(steps=None, days=21):
    lead, b, c = make_user("lead"), make_user("bee"), make_user("cee")
    aid = make_group(lead, {"Lead": "lead", "Dev": "bee", "Writer": "cee"},
                     steps or [("Plan", 2, "Lead", 2, {"phase": "Prepare"}),
                               ("Build", 4, "Dev", 8, {"phase": "Implementation"}),
                               ("Write", 3, "Writer", 12, {"phase": "Documentation & presentation"})], days=days)
    return lead, b, c, db.get_assignment(aid)


# ---------------- best slot ----------------
def test_best_slot_uses_availability_and_skips_deadline_days():
    lead, b, c, a = _team()
    day = T + timedelta(days=2)
    key = f"{meetings.DAYS[day.weekday()]}-Afternoon"
    for u in (lead, b, c):
        db.set_availability(u["id"], [key])
    best = meetings.best_slots(a, T)[0]
    assert best["date"] == day.isoformat() and best["part"] == "Afternoon" and best["score"] == 3
    # bee has another assignment due that day -> that day is skipped for the group
    db.create_assignment(b["id"], "Other", "", "X", day, False, "template",
                         [{"title": "x", "est_hours": 1, "planned_due": T}])
    assert all(s["date"] != day.isoformat() for s in meetings.best_slots(a, T, n=21))


def test_no_availability_means_evenings():
    _, _, _, a = _team()
    slots = meetings.best_slots(a, T, n=5)
    assert slots and all(s["part"] == "Evening" for s in slots[:3])


def test_plan_meetings_kickoff_reviews_final_check():
    lead, b, c, a = _team(days=30)
    ids = meetings.plan_meetings(a, T)
    kinds = [meetings.get_meeting(i)["kind"] for i in ids]
    assert kinds[0] == "kickoff" and kinds[-1] == "final_check"
    assert all(meetings.get_meeting(i)["status"] == "tentative" for i in ids)
    assert meetings.plan_meetings(a, T) == []                     # planning again makes no duplicates
    starts = [meetings.get_meeting(i)["start_at"][:13] for i in ids]
    assert len(starts) == len(set(starts))                       # never two meetings in the same slot


# ---------------- auto-confirm / auto-move ----------------
def _tentative(a):
    mid = meetings.plan_meetings(a, T)[0]
    return meetings.get_meeting(mid)


def test_auto_confirm_when_half_going():
    lead, b, c, a = _team(days=30)
    m = _tentative(a)
    meetings.set_rsvp(m["id"], lead, "going")
    assert meetings.get_meeting(m["id"])["status"] == "tentative"          # 1 of 3 is not half
    meetings.set_rsvp(m["id"], b, "going")
    assert meetings.get_meeting(m["id"])["status"] == "confirmed"          # 2 of 3


def test_auto_confirm_24h_before():
    lead, b, c, a = _team(days=30)
    m = _tentative(a)
    start = datetime.fromisoformat(m["start_at"])
    assert meetings.auto_update(a, now=start - timedelta(hours=30)) == []
    assert meetings.auto_update(a, now=start - timedelta(hours=20)) == [f"confirmed {m['id']}"]


def test_auto_move_when_more_than_half_cannot():
    lead, b, c, a = _team(days=30)
    m = _tentative(a)
    meetings.set_rsvp(m["id"], b, "cannot")
    assert meetings.get_meeting(m["id"])["start_at"] == m["start_at"]       # 1 of 3 can't: stays
    meetings.set_rsvp(m["id"], c, "cannot")
    moved = meetings.get_meeting(m["id"])
    assert moved["start_at"] != m["start_at"] and moved["status"] == "tentative"
    assert meetings.rsvps(m["id"]) == {}                                   # everyone is asked again


def test_rsvp_rejects_other_answers():
    lead, b, c, a = _team(days=30)
    with pytest.raises(ValueError):
        meetings.set_rsvp(_tentative(a)["id"], b, "maybe")


def test_cooldown_no_second_catch_up_within_3_days():
    lead, b, c, a = _team(days=30)
    db.set_meeting_settings(a["id"], False, 60, "")                        # manual mode -> suggestions
    a = db.get_assignment(a["id"])
    first = meetings.suggest(a, "catch_up", "work is stuck", today=T)
    assert first is not None
    assert meetings.suggest(a, "catch_up", "still stuck", today=T + timedelta(days=2)) is None
    assert meetings.suggest(a, "catch_up", "stuck again", today=T + timedelta(days=meetings.COOLDOWN_DAYS + 2))


# ---------------- Turnitin ----------------
@pytest.mark.parametrize("text,target", [("Turnitin similarity must be below 20%.", 20.0),
                                         ("The similarity index should not exceed 15 %", 15.0),
                                         ("max 25% similarity on Turnitin", 25.0),
                                         ("Submit via Moodle.", None)])
def test_target_from_text(text, target):
    assert turnitin.target_from_text(text) == target


def _turnitin_plan():
    lead, b = make_user("lead"), make_user("bee")
    make_user("cee")
    steps = [("Write report", 4, "Writer", 5, {}),
             ("Run the Turnitin check (target ≤ 20%)", 1, "Lead", 8, {"kind": "turnitin"}),
             ("Submit the assignment", 0.5, "Lead", 11, {"kind": "submit"})]
    aid = make_group(lead, {"Lead": "lead", "Writer": "bee"}, steps)
    by = {s["title"]: s for s in db.list_subtasks(aid)}
    return lead, b, db.get_assignment(aid), by


def test_gate_blocks_submit_until_result_within_target():
    lead, b, a, by = _turnitin_plan()
    sub, chk = by["Submit the assignment"]["id"], by["Run the Turnitin check (target ≤ 20%)"]["id"]
    with pytest.raises(ValueError, match="Record a Turnitin result first"):
        collab.set_status(sub, "done", lead)
    turnitin.record(a["id"], chk, lead, 27, None, "")
    with pytest.raises(ValueError, match="27% \\(target 20%\\)"):
        collab.set_status(sub, "done", lead)
    turnitin.record(a["id"], chk, lead, 12, 3, "after rewording")
    assert turnitin.latest(a["id"], chk)["checked_on"] == T.isoformat()     # default date = today
    assert collab.set_status(sub, "done", lead) == "done"


def test_override_only_by_leader_with_reason():
    lead, b, a, by = _turnitin_plan()
    with pytest.raises(ValueError):
        turnitin.override(a, b, "please")
    with pytest.raises(ValueError):
        turnitin.override(a, lead, "  ")
    turnitin.override(a, lead, "Lecturer allowed 25% for this module")
    a = db.get_assignment(a["id"])
    assert turnitin.submit_blocked(a) is None
    assert collab.set_status(by["Submit the assignment"]["id"], "done", lead) == "done"


def test_record_rejects_out_of_range():
    lead, b, a, by = _turnitin_plan()
    for bad in (-1, 101):
        with pytest.raises(ValueError):
            turnitin.record(a["id"], None, lead, bad, None, "")
