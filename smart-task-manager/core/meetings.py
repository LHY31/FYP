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
KINDS = {"kickoff": "Kick-off meeting", "phase_review": "Phase review", "catch_up": "Catch-up meeting",
         "final_check": "Final check before submission", "manual": "Group meeting"}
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


ACTIVE = ("suggested", "tentative", "confirmed", "scheduled", "done")      # 'scheduled' = older confirmed meetings
TIMED = ("tentative", "confirmed", "scheduled", "done")
ALL_STATUSES = ACTIVE + ("dismissed", "cancelled")


def is_confirmed(m: dict) -> bool:
    return m["status"] in ("confirmed", "scheduled")


def list_meetings(assignment_id: int, statuses: tuple = ACTIVE) -> list[dict]:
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
        for m in list_meetings(a["id"], TIMED):
            if m["start_at"] and start <= date.fromisoformat(m["start_at"][:10]) <= end:
                out.append({**m, "assignment_title": a["title"], "module": a["module"]})
    return out


def _recent_same_kind(assignment_id: int, kind: str, phase: str | None, today: date) -> bool:
    for m in list_meetings(assignment_id, ALL_STATUSES):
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
    if auto_on(a):                                        # automatic: book the best slot right away (tentative)
        slot = best_slot_near(a, today + timedelta(days=1), today + timedelta(days=7))
        if slot:
            return create_tentative(a, kind, title, reason, phase, slot)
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
                                    and m["status"] in ("done", "confirmed", "scheduled") for m in list_meetings(a["id"], ALL_STATUSES))
    if latest and not reviewed_later:
        planned = next((m for m in list_meetings(a["id"], ("tentative",)) if m["kind"] == "phase_review"
                        and m["phase"] == latest and m["start_at"]
                        and date.fromisoformat(m["start_at"][:10]) > today + timedelta(days=COOLDOWN_DAYS)), None)
        if planned and auto_on(a):                        # the phase finished early: bring its review forward
            slot = best_slot_near(a, today + timedelta(days=1), today + timedelta(days=COOLDOWN_DAYS))
            if slot:
                move(planned, slot, f"every step of {latest} is done early")
                new.append(planned["id"])
        else:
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
    """Once per page load: triggers, then confirm / move tentative meetings, then availability reminders."""
    out = []
    for a in db.list_assignments(user["id"]):
        if a["is_group"] and date.fromisoformat(a["deadline"]) >= clock.today():
            out += check_triggers(a)
            auto_update(a)
            remind_missing_availability(a)
    return out


# ---------------- fully automatic meetings ----------------
def auto_on(a: dict) -> bool:
    return bool(a.get("is_group")) and (a.get("auto_meetings") is None or bool(a.get("auto_meetings")))


def _slot_start(slot: dict) -> datetime:
    return datetime.fromisoformat(f"{slot['date']}T{slot['time']}")


def create_tentative(a: dict, kind: str, title: str, reason: str, phase: str | None, slot: dict) -> int:
    """Book a slot as a TENTATIVE meeting and ask everyone whether they can come."""
    start = _slot_start(slot)
    with db.connect() as con:
        mid = con.execute(
            "INSERT INTO meetings (assignment_id, kind, title, reason, phase, status, slots, start_at, duration_min, "
            "location, created_at) VALUES (?, ?, ?, ?, ?, 'tentative', ?, ?, ?, ?, ?)",
            (a["id"], kind, title, reason, phase, json.dumps([slot]), start.isoformat(timespec="minutes"),
             int(a.get("meeting_minutes") or 60), a.get("meeting_link") or "", _now())).lastrowid
    m = get_meeting(mid)
    with db.connect() as con:
        con.execute("UPDATE meetings SET agenda=? WHERE id=?", (build_agenda(a, m), mid))
    collab.log(a["id"], None, f"booked “{title}” (tentative) for {start:%a %d %b %H:%M} — {reason}")
    for p in members_of(a):
        collab.notify(p, "meeting", f"Tentative: {title} ({a['title']}) on {start:%a %d %b, %H:%M} — "
                      f"{slot['score']}/{slot['of']} free. Are you going?", a["id"])
    return mid


def plan_meetings(a: dict, today: date | None = None) -> list[int]:
    """When a group assignment is saved: kick-off within 2 days of the start, a review at the planned end of each
    phase (latest mini-deadline of its steps, +0-2 days) and a final check 3-4 days before the deadline — all
    tentative, each in the best slot of its window."""
    a = db.get_assignment(a["id"])
    if not auto_on(a):
        return []
    today = today or clock.today()
    deadline = date.fromisoformat(a["deadline"])
    start = date.fromisoformat((a.get("start_date") or a["created_at"])[:10])
    existing = {(m["kind"], m["phase"]): (m["start_at"] or m["created_at"])[:10] for m in list_meetings(a["id"], ALL_STATUSES)}
    plan = [("kickoff", "Kick-off meeting", "start of the assignment", None, start, start + timedelta(days=2))]
    steps = db.list_subtasks(a["id"])
    phases = list(dict.fromkeys(s.get("phase") for s in steps if s.get("phase")))
    final_first, final_last = deadline - timedelta(days=4), deadline - timedelta(days=3)
    for ph in phases[:-1]:                                   # the last phase ends with the final check
        end = max(date.fromisoformat(s["planned_due"]) for s in steps if s.get("phase") == ph)
        if end + timedelta(days=2) < final_first:
            plan.append(("phase_review", f"Phase review: {ph}", f"planned end of {ph}", ph, end,
                         end + timedelta(days=2)))
    plan.append(("final_check", KINDS["final_check"], "3–4 days before the deadline", None, final_first, final_last))
    made, last_meeting = [], None
    for kind, title, reason, phase, first, last in plan:
        if (kind, phase) in existing:
            last_meeting = date.fromisoformat(existing[(kind, phase)])
            continue
        if last < today + timedelta(days=1):
            continue
        if kind == "phase_review" and last_meeting and first <= last_meeting + timedelta(days=2):
            continue                         # a short phase right after another meeting: that meeting covers it
        slot = best_slot_near(a, max(first, today + timedelta(days=1)), last)
        if slot:
            made.append(create_tentative(a, kind, title, reason, phase, slot))
            last_meeting = date.fromisoformat(slot["date"])
    if made:
        remind_missing_availability(a)
    return made


def move(m: dict, slot: dict, why: str):
    """Move a tentative meeting to another slot, ask everyone again and tell them."""
    a = db.get_assignment(m["assignment_id"])
    start = _slot_start(slot)
    with db.connect() as con:
        con.execute("UPDATE meetings SET start_at=?, status='tentative', slots=? WHERE id=?",
                    (start.isoformat(timespec="minutes"), json.dumps([slot]), m["id"]))
        con.execute("DELETE FROM meeting_rsvps WHERE meeting_id=?", (m["id"],))
    collab.log(a["id"], None, f"moved “{m['title']}” to {start:%a %d %b %H:%M} — {why}")
    for p in members_of(a):
        collab.notify(p, "meeting", f"“{m['title']}” moved to {short_time(start)} ({start:%d %b}) — "
                      f"{slot['score']}/{slot['of']} can come", a["id"])


def short_time(start: datetime) -> str:
    """'Thu 8 pm' / 'Sat 10 am' (works on every OS, unlike %-I)."""
    hour = start.hour % 12 or 12
    mins = f":{start.minute:02d}" if start.minute else ""
    return f"{start:%a} {hour}{mins} {'am' if start.hour < 12 else 'pm'}"


def auto_update(a: dict, now: datetime | None = None) -> list[str]:
    """Tentative meetings: more than half can't come -> move to the next best slot; at least half going, or
    24 h before the start -> confirmed. Returns what happened (for tests / logs)."""
    a = db.get_assignment(a["id"])
    if not auto_on(a):
        return []
    now = now or clock.now()
    people = members_of(a)
    events = []
    for m in list_meetings(a["id"], ("tentative",)):
        start = datetime.fromisoformat(m["start_at"])
        if start <= now:
            continue
        answers = {p: x for p, x in rsvps(m["id"]).items() if p in people}
        going = sum(1 for x in answers.values() if x == "going")
        cannot = sum(1 for x in answers.values() if x == "cannot")
        if cannot * 2 > len(people):
            cur = (m["start_at"][:10], part_of_day(m["start_at"][11:16]))
            tried = tuple((x["date"], x["part"]) for x in json.loads(m.get("slots") or "[]")) + (cur,)
            slot = best_slot_near(a, now.date() + timedelta(days=1), now.date() + timedelta(days=7), exclude=tried)
            if slot:
                with db.connect() as con:                  # remember every slot already tried
                    con.execute("UPDATE meetings SET slots=? WHERE id=?",
                                (json.dumps(json.loads(m.get("slots") or "[]") + [slot]), m["id"]))
                move({**get_meeting(m["id"])}, slot, f"{cannot} of {len(people)} couldn't make the old time")
                events.append(f"moved {m['id']}")
            continue
        if going * 2 >= len(people) or start - now <= timedelta(hours=24):
            with db.connect() as con:
                con.execute("UPDATE meetings SET status='confirmed' WHERE id=?", (m["id"],))
            why = f"{going} of {len(people)} are going" if going * 2 >= len(people) else "it starts within 24 hours"
            collab.log(a["id"], None, f"confirmed “{m['title']}” — {why}")
            for p in people:
                collab.notify(p, "meeting", f"Confirmed: {m['title']} ({a['title']}) on {start:%a %d %b, %H:%M}"
                              + (f" · {m['location']}" if m.get("location") else ""), a["id"])
            events.append(f"confirmed {m['id']}")
    return events


def remind_missing_availability(a: dict):
    """Members who never filled in their free times get one notification (and a banner on the Team page)."""
    for p in members_of(a):
        u = db.get_user_by_name(p)
        if u and not availability(u):
            collab.notify(p, "meeting", "Add your free times in My profile so group meetings fit you.", a["id"],
                          dedupe=f"availability:{p}")


def reschedule(meeting_id: int, start: datetime, duration_min: int, location: str, actor: dict):
    """Leader changes the time / place of a planned meeting; everyone is asked again."""
    m = get_meeting(meeting_id)
    a = db.get_assignment(m["assignment_id"])
    collab._require_leader(a, actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET start_at=?, duration_min=?, location=? WHERE id=?",
                    (start.isoformat(timespec="minutes"), int(duration_min), location.strip(), meeting_id))
        con.execute("DELETE FROM meeting_rsvps WHERE meeting_id=?", (meeting_id,))
    collab.log(a["id"], actor, f"changed “{m['title']}” to {start:%a %d %b %H:%M}")
    for p in members_of(a):
        collab.notify(p, "meeting", f"Changed: {m['title']} ({a['title']}) is now {start:%a %d %b, %H:%M}"
                      + (f" · {location.strip()}" if location.strip() else "") + " — are you going?", a["id"],
                      actor=actor)
    set_rsvp(meeting_id, actor, "going")


def cancel(meeting_id: int, actor: dict):
    m = get_meeting(meeting_id)
    a = db.get_assignment(m["assignment_id"])
    collab._require_leader(a, actor)
    with db.connect() as con:
        con.execute("UPDATE meetings SET status='cancelled' WHERE id=?", (meeting_id,))
    collab.log(a["id"], actor, f"cancelled “{m['title']}”")
    for p in members_of(a):
        collab.notify(p, "meeting", f"Cancelled: {m['title']} ({a['title']})", a["id"], actor=actor)


# ---------------- slots ----------------
def _busy_days(username: str, exclude_assignment: int) -> set[str]:
    """Days on which this member has ANOTHER assignment due (from their own assignment list)."""
    u = db.get_user_by_name(username)
    if not u:
        return set()
    return {x["deadline"] for x in db.list_assignments(u["id"]) if x["id"] != exclude_assignment}


def best_slots(a: dict, today: date | None = None, n: int = 3, first: date | None = None, last: date | None = None,
               exclude: tuple = ()) -> list[dict]:
    """Score every Morning / Afternoon / Evening slot between `first` and `last` (default: the next 7 days) by
    how many members are free. Days when a member has another assignment due are skipped; ties go to the
    earlier slot. If nobody has set their availability yet, evenings count as free for everyone.
    `exclude` = ("YYYY-MM-DD", "Evening") pairs to leave out (e.g. the slot a meeting is moving away from)."""
    today = today or clock.today()
    people = members_of(a)
    users = {p: db.get_user_by_name(p) for p in people}
    free = {p: availability(u) for p, u in users.items()}
    if not any(free.values()):                                     # nobody filled it in: use evenings
        free = {p: {f"{d}-Evening" for d in DAYS} for p in people}
    busy = {p: _busy_days(p, a["id"]) for p in people}
    exclude = tuple(exclude) + tuple(_taken_slots(people))          # never two meetings at the same time
    deadline = date.fromisoformat(a["deadline"])
    first = max(first or today + timedelta(days=1), today + timedelta(days=1))
    last = min(last or today + timedelta(days=7), deadline)
    out = []
    d = first
    while d <= last:
        if not any(d.isoformat() in busy[p] for p in people):
            for part in PARTS:
                if (d.isoformat(), part) in exclude:
                    continue
                key = f"{DAYS[d.weekday()]}-{part}"
                going = [p for p in people if key in free[p]]
                unknown = [p for p in people if not availability(users[p])]
                out.append({"date": d.isoformat(), "part": part, "time": SLOT_TIMES[part], "free": going,
                            "unknown": unknown, "score": len(going), "of": len(people)})
        d += timedelta(days=1)
    out.sort(key=lambda s: (-s["score"], s["date"], PARTS.index(s["part"])))
    return out[:n]


def part_of_day(hhmm: str) -> str:
    hour = int(hhmm[:2])
    return "Morning" if hour < 12 else "Afternoon" if hour < 17 else "Evening"


def _taken_slots(people: list[str]) -> set:
    """(date, part of day) of every planned meeting of these members, in any of their group assignments."""
    taken, seen = set(), set()
    for p in people:
        u = db.get_user_by_name(p)
        for x in db.list_assignments(u["id"]) if u else []:
            if not x["is_group"] or x["id"] in seen:
                continue
            seen.add(x["id"])
            for m in list_meetings(x["id"], ("tentative", "confirmed", "scheduled")):
                if m["start_at"]:
                    taken.add((m["start_at"][:10], part_of_day(m["start_at"][11:16])))
    return taken


def best_slot_near(a: dict, first: date, last: date, exclude: tuple = ()) -> dict | None:
    """The best slot in a window; if every day there is blocked, widen it up to 3 days each way."""
    for widen in range(0, 4):
        slots = best_slots(a, n=1, first=first - timedelta(days=widen), last=last + timedelta(days=widen),
                           exclude=exclude)
        if slots:
            return slots[0]
    return None


def slot_label(s: dict) -> str:
    d = date.fromisoformat(s["date"])
    return f"{d:%a %d %b} · {s['part'].lower()} ({s['time']})"


# ---------------- agenda ----------------
def build_agenda(a: dict, m: dict | None = None, today: date | None = None) -> str:
    """Markdown agenda: done since the last meeting, blocked and overdue steps with owners, the next phase."""
    today = today or clock.today()
    steps, roles = db.list_subtasks(a["id"]), db.list_roles(a["id"])
    owner = lambda s: collab.owner_of_step(s, a, roles)
    past = [x for x in list_meetings(a["id"], ("done", "confirmed", "scheduled")) if x["start_at"]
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
        con.execute("UPDATE meetings SET status='confirmed', start_at=?, duration_min=?, location=?, agenda=? "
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
    if m["status"] == "tentative":
        auto_update(a)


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
