"""Automatic group meetings: when to meet (triggers), when everyone can (slot scoring), what to talk about
(agenda), and what comes out of it (notes, action items -> steps, .ics calendar file).

Availability is a weekly grid per user: "Mon-Morning", "Wed-Evening", ... Each part of the day maps to a fixed
start time (SLOT_TIMES). The leader confirms a suggested meeting; members answer Going / Can't make it.
"""
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from core import clock, collab, db

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
PARTS = ["Morning", "Afternoon", "Evening"]
SLOT_TIMES = {"Morning": "10:00", "Afternoon": "14:00", "Evening": "20:00"}
KINDS = {"phase_review": "Phase review", "catch_up": "Catch-up meeting", "final_check": "Final check before submission",
         "manual": "Group meeting"}
COOLDOWN_DAYS = 3                 # no second suggestion of the same kind within 3 days
BLOCKED_DAYS = 2                  # a step blocked longer than this triggers a catch-up
FINAL_CHECK_DAYS = 4              # final check this many days before the deadline


# ---------------- availability ----------------
def availability(user: dict | None) -> set[str]:
    try:
        return set(json.loads(user.get("availability") or "[]")) if user else set()
    except (TypeError, ValueError):
        return set()


def members_of(a: dict) -> list[str]:
    """Leader + every member holding a role (usernames, no duplicates)."""
    out = [a["owner"]] + [r["member"] for r in db.list_roles(a["id"]) if r["member"]]
    return list(dict.fromkeys(out))


# ---------------- meetings table ----------------
def _now() -> str:
    return clock.now().isoformat(timespec="seconds")


def list_meetings(assignment_id: int, statuses: tuple = ("suggested", "scheduled", "done")) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT * FROM meetings WHERE assignment_id=? ORDER BY COALESCE(start_at, created_at), id",
                           (assignment_id,)).fetchall()
    return [dict(r) for r in rows if r["status"] in statuses]


def get_meeting(meeting_id: int) -> dict | None:
    with db.connect() as con:
        row = con.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()
    return dict(row) if row else None


def meetings_for_user(user: dict, start: date, end: date) -> list[dict]:
    """Scheduled meetings of all the user's group assignments between two dates (for the week strip)."""
    out = []
    for a in db.list_assignments(user["id"]):
        if not a["is_group"]:
            continue
        for m in list_meetings(a["id"], ("scheduled", "done")):
            if m["start_at"] and start <= date.fromisoformat(m["start_at"][:10]) <= end:
                out.append({**m, "assignment_title": a["title"], "module": a["module"]})
    return out


def _recent_same_kind(assignment_id: int, kind: str, phase: str | None, today: date) -> bool:
    for m in list_meetings(assignment_id, ("suggested", "scheduled", "done", "dismissed")):
        if m["kind"] != kind:
            continue
        if kind == "phase_review" and m["phase"] == phase:
            return True                                   # one review per phase
        if kind == "final_check":
            return True                                   # one final check per assignment
        when = date.fromisoformat((m["start_at"] or m["created_at"])[:10])
        if abs((today - when).days) <= COOLDOWN_DAYS or date.fromisoformat(m["created_at"][:10]) >= \
                today - timedelta(days=COOLDOWN_DAYS):
            return True
    return False


def suggest(a: dict, kind: str, reason: str, phase: str | None = None, today: date | None = None) -> int | None:
    """Create a suggested meeting (with its top slots) and tell the leader — unless one of this kind is recent."""
    today = today or clock.today()
    if _recent_same_kind(a["id"], kind, phase, today):
        return None
    title = f"{KINDS[kind]}: {phase}" if kind == "phase_review" else KINDS[kind]
    slots = best_slots(a, today)
    with db.connect() as con:
        mid = con.execute("INSERT INTO meetings (assignment_id, kind, title, reason, phase, status, slots, created_at) "
                          "VALUES (?, ?, ?, ?, ?, 'suggested', ?, ?)",
                          (a["id"], kind, title, reason, phase, json.dumps(slots), _now())).lastrowid
    collab.log(a["id"], None, f"suggested “{title}” — {reason}")
    collab.notify(a["owner"], "meeting", f"Meeting suggested for “{a['title']}”: {title} — {reason}. "
                  "Pick a time on the Team page.", a["id"])
    return mid


# ---------------- triggers ----------------
def check_triggers(a: dict, today: date | None = None) -> list[int]:
    """a) every step of a phase is Done -> phase review; b) a step blocked > 2 days or 2+ overdue -> catch-up;
    c) 4 days before the deadline -> final check. Returns the ids of new suggestions."""
    if not a.get("is_group"):
        return []
    today = today or clock.today()
    steps = db.list_subtasks(a["id"])
    new = []
    phases = list(dict.fromkeys(s.get("phase") for s in steps if s.get("phase")))
    finished = [ph for ph in phases if all(s["status"] == "done" for s in steps if s.get("phase") == ph)]
    latest = next((ph for ph in reversed(phases[:-1]) if ph in finished), None)    # only the latest finished phase
    reviewed_later = latest and any(m["kind"] == "phase_review" and m["phase"] in phases[phases.index(latest) + 1:]
                                    for m in list_meetings(a["id"], ("suggested", "scheduled", "done", "dismissed")))
    if latest and not reviewed_later:
        new.append(suggest(a, "phase_review", f"every step of {latest} is done", latest, today))
    blocked = [s for s in steps if s["status"] == "blocked" and s.get("updated_at")
               and date.fromisoformat(s["updated_at"][:10]) < today - timedelta(days=BLOCKED_DAYS)]
    overdue = [s for s in steps if s["status"] != "done" and s["planned_due"] < today.isoformat()]
    if blocked or len(overdue) >= 2:
        why = (f"“{blocked[0]['title']}” has been blocked for more than {BLOCKED_DAYS} days" if blocked
               else f"{len(overdue)} steps are overdue")
        new.append(suggest(a, "catch_up", why, None, today))
    days_left = (date.fromisoformat(a["deadline"]) - today).days
    if 0 < days_left <= FINAL_CHECK_DAYS and any(s["status"] != "done" for s in steps):
        new.append(suggest(a, "final_check", f"the deadline is in {days_left} day(s)", None, today))
    return [m for m in new if m]


def check_all(user: dict) -> list[int]:
    out = []
    for a in db.list_assignments(user["id"]):
        if a["is_group"] and date.fromisoformat(a["deadline"]) >= clock.today():
            out += check_triggers(a)
    return out


# ---------------- slots ----------------
def _busy_days(username: str, exclude_assignment: int) -> set[str]:
    """Days on which this member has ANOTHER assignment due (from their own assignment list)."""
    u = db.get_user_by_name(username)
    if not u:
        return set()
    return {x["deadline"] for x in db.list_assignments(u["id"]) if x["id"] != exclude_assignment}


def best_slots(a: dict, today: date | None = None, n: int = 3) -> list[dict]:
    """Score every Morning / Afternoon / Evening slot in the next 7 days by how many members are free. Days when a
    member has another assignment due are skipped; ties go to the earlier slot."""
    today = today or clock.today()
    people = members_of(a)
    users = {p: db.get_user_by_name(p) for p in people}
    free = {p: availability(u) for p, u in users.items()}
    busy = {p: _busy_days(p, a["id"]) for p in people}
    deadline = date.fromisoformat(a["deadline"])
    out = []
    for k in range(1, 8):
        d = today + timedelta(days=k)
        if d > deadline:
            break
        if any(d.isoformat() in busy[p] for p in people):
            continue
        for part in PARTS:
            key = f"{DAYS[d.weekday()]}-{part}"
            going = [p for p in people if key in free[p]]
            unknown = [p for p in people if not free[p]]                 # never filled in their availability
            out.append({"date": d.isoformat(), "part": part, "time": SLOT_TIMES[part], "free": going,
                        "unknown": unknown, "score": len(going), "of": len(people)})
    out.sort(key=lambda s: (-s["score"], s["date"], PARTS.index(s["part"])))
    return out[:n]


def slot_label(s: dict) -> str:
    d = date.fromisoformat(s["date"])
    return f"{d:%a %d %b} · {s['part'].lower()} ({s['time']})"


# ---------------- agenda ----------------
def build_agenda(a: dict, m: dict | None = None, today: date | None = None) -> str:
    """Markdown agenda: done since the last meeting, blocked and overdue steps with owners, the next phase."""
    today = today or clock.today()
    steps, roles = db.list_subtasks(a["id"]), db.list_roles(a["id"])
    owner = lambda s: collab.owner_of_step(s, a, roles)
    past = [x for x in list_meetings(a["id"], ("done", "scheduled")) if x["start_at"]
            and (not m or x["id"] != m["id"]) and x["start_at"][:10] <= today.isoformat()]
    since = max((x["start_at"][:10] for x in past), default=(a.get("start_date") or a["created_at"])[:10])
    done = [s for s in steps if s["status"] == "done" and (s.get("completed_at") or "") >= since]
    blocked = [s for s in steps if s["status"] == "blocked"]
    overdue = [s for s in steps if s["status"] not in ("done", "blocked") and s["planned_due"] < today.isoformat()]
    phases = list(dict.fromkeys(s.get("phase") or "Other" for s in steps))
    nxt = next((p for p in phases if any(s["status"] != "done" for s in steps if (s.get("phase") or "Other") == p)),
               None)
    if m and m.get("kind") == "phase_review" and m.get("phase") in phases:      # the first unfinished phase after it
        later = phases[phases.index(m["phase"]) + 1:]
        nxt = next((p for p in later if any(s["status"] != "done" for s in steps
                                            if (s.get("phase") or "Other") == p)), nxt)
    lines = [f"**1. Done since {date.fromisoformat(since):%d %b}**"]
    lines += [f"- {s['title']} — {owner(s)}" for s in done] or ["- (nothing yet)"]
    lines += ["", "**2. Blocked and overdue**"]
    lines += [f"- Blocked: {s['title']} — {owner(s)} ({s.get('blocked_reason') or 'no reason given'})"
              for s in blocked]
    lines += [f"- Overdue since {date.fromisoformat(s['planned_due']):%d %b}: {s['title']} — {owner(s)}"
              for s in overdue]
    if not blocked and not overdue:
        lines.append("- (none)")
    lines += ["", f"**3. Next: {nxt or 'final checks'}**"]
    lines += [f"- {s['title']} — {owner(s)}, due {date.fromisoformat(s['planned_due']):%d %b}"
              for s in steps if (s.get("phase") or "Other") == nxt and s["status"] != "done"][:12] or ["- (nothing left)"]
    lines += ["", "**4. Any other business**"]
    return "\n".join(lines)


# ---------------- scheduling, RSVP, notes ----------------
def schedule(meeting_id: int, start: datetime, duration_min: int, location: str, agenda: str, actor: dict):
    m = get_meeting(meeting_id)
    a = db.get_assignment(m["assignment_id"])
    collab._require_leader(a, actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET status='scheduled', start_at=?, duration_min=?, location=?, agenda=? "
                    "WHERE id=?", (start.isoformat(timespec="minutes"), int(duration_min), location.strip(), agenda,
                                   meeting_id))
        con.execute("DELETE FROM meeting_rsvps WHERE meeting_id=?", (meeting_id,))      # a new time: ask again
    collab.log(a["id"], actor, f"scheduled “{m['title']}” for {start:%a %d %b %H:%M}")
    for p in members_of(a):
        collab.notify(p, "meeting", f"{m['title']} ({a['title']}) on {start:%a %d %b, %H:%M}"
                      + (f" · {location.strip()}" if location.strip() else "") + " — are you going?", a["id"],
                      actor=actor)
    set_rsvp(meeting_id, actor, "going")


def create_manual(a: dict, actor: dict) -> int:
    collab._require_leader(a, actor)
    with db.connect() as con:
        return con.execute("INSERT INTO meetings (assignment_id, kind, title, reason, status, slots, created_at) "
                           "VALUES (?, 'manual', ?, 'planned by the leader', 'suggested', ?, ?)",
                           (a["id"], KINDS["manual"], json.dumps(best_slots(a)), _now())).lastrowid


def update_agenda(meeting_id: int, agenda: str, actor: dict):
    m = get_meeting(meeting_id)
    collab._require_leader(db.get_assignment(m["assignment_id"]), actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET agenda=? WHERE id=?", (agenda, meeting_id))


def dismiss(meeting_id: int, actor: dict):
    m = get_meeting(meeting_id)
    collab._require_leader(db.get_assignment(m["assignment_id"]), actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET status='dismissed' WHERE id=?", (meeting_id,))


def set_rsvp(meeting_id: int, user: dict, answer: str):
    if answer not in ("going", "cannot"):
        raise ValueError("Answer Going or Can't make it.")
    with db.connect() as con:
        if con.execute("SELECT 1 FROM meeting_rsvps WHERE meeting_id=? AND user_id=?", (meeting_id, user["id"])).fetchone():
            con.execute("UPDATE meeting_rsvps SET answer=?, updated_at=? WHERE meeting_id=? AND user_id=?",
                        (answer, _now(), meeting_id, user["id"]))
        else:
            con.execute("INSERT INTO meeting_rsvps (meeting_id, user_id, answer, updated_at) VALUES (?, ?, ?, ?)",
                        (meeting_id, user["id"], answer, _now()))
    m = get_meeting(meeting_id)
    a = db.get_assignment(m["assignment_id"])
    if answer == "cannot":
        collab.notify(a["owner"], "meeting", f"{user['username']} can't make “{m['title']}”", a["id"], actor=user)


def rsvps(meeting_id: int) -> dict:
    with db.connect() as con:
        rows = con.execute("SELECT u.username, r.answer FROM meeting_rsvps r JOIN users u ON u.id = r.user_id "
                           "WHERE r.meeting_id=?", (meeting_id,)).fetchall()
    return {r["username"]: r["answer"] for r in rows}


def save_notes(meeting_id: int, notes: str, actor: dict):
    m = get_meeting(meeting_id)
    collab._require_leader(db.get_assignment(m["assignment_id"]), actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET notes=?, status='done' WHERE id=?", (notes, meeting_id))
    collab.log(m["assignment_id"], actor, f"saved the notes of “{m['title']}”")


def add_action(meeting_id: int, body: str, owner: str, due: date, actor: dict) -> int:
    m = get_meeting(meeting_id)
    collab._require_leader(db.get_assignment(m["assignment_id"]), actor)
    if not body.strip():
        raise ValueError("Describe the action item.")
    with db.connect() as con:
        return con.execute("INSERT INTO meeting_actions (meeting_id, body, owner, due) VALUES (?, ?, ?, ?)",
                           (meeting_id, body.strip(), owner, due.isoformat())).lastrowid


def list_actions(meeting_id: int) -> list[dict]:
    with db.connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM meeting_actions WHERE meeting_id=? ORDER BY id",
                                             (meeting_id,)).fetchall()]


def action_to_step(action_id: int, actor: dict, hours: float = 2.0) -> int:
    """One click: the action item becomes a step of the assignment, owned by the role its owner holds."""
    with db.connect() as con:
        act = dict(con.execute("SELECT * FROM meeting_actions WHERE id=?", (action_id,)).fetchone())
    if act.get("step_id"):
        return act["step_id"]
    m = get_meeting(act["meeting_id"])
    a = db.get_assignment(m["assignment_id"])
    collab._require_leader(a, actor)
    roles = db.list_roles(a["id"])
    role = next((r["name"] for r in roles if r["member"] == act["owner"]), None)
    steps = db.list_subtasks(a["id"])
    phase = next((s.get("phase") for s in steps if s["status"] != "done" and s.get("phase")), None)
    sid = db.add_step(a["id"], act["body"], hours, date.fromisoformat(act["due"]), role, phase,
                      f"From the meeting “{m['title']}”.")
    with db.connect() as con:
        con.execute("UPDATE meeting_actions SET step_id=? WHERE id=?", (sid, action_id))
    collab.log(a["id"], actor, f"turned the action “{act['body']}” into a step for {act['owner'] or 'the team'}")
    collab.notify(act["owner"], "assigned", f"New step from the meeting: “{act['body']}” (due "
                  f"{date.fromisoformat(act['due']):%d %b}, {a['title']})", a["id"], sid, actor=actor)
    return sid


# ---------------- calendar file ----------------
def to_ics(m: dict, a: dict) -> str:
    """An .ics file any calendar app can import (no Google Calendar API). Times are converted to UTC."""
    start = datetime.fromisoformat(m["start_at"]).replace(tzinfo=clock._zone())
    end = start + timedelta(minutes=int(m.get("duration_min") or 60))
    utc = lambda d: d.astimezone(ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%SZ")
    esc = lambda t: (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Smart Task Manager//Group meetings//EN", "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT", f"UID:stm-meeting-{m['id']}@smart-task-manager", f"DTSTAMP:{utc(clock.now().replace(tzinfo=clock._zone()))}",
        f"DTSTART:{utc(start)}", f"DTEND:{utc(end)}", f"SUMMARY:{esc(m['title'] + ' — ' + a['title'])}",
        f"LOCATION:{esc(m.get('location'))}", f"DESCRIPTION:{esc(m.get('agenda'))}", "END:VEVENT", "END:VCALENDAR", ""])
