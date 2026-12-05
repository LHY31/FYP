"""Group collaboration: step status + review, dependencies (hand-offs), comments, notifications, activity feed,
join codes and the team overview.

The creator of a group assignment is its leader. Members join with a 6-character code (or are added by username)
and take a role; every step belongs to a role. PRIVACY: nothing here reads another user's ML risk or profile
answers; the team view only uses step progress, lateness and workload.
"""
import re
from datetime import date, timedelta

from core import clock, db

STATUSES = {"todo": "To do", "in_progress": "In progress", "review": "Ready for review", "done": "Done",
            "blocked": "Blocked"}
STATUS_ICONS = {"todo": "radio_button_unchecked", "in_progress": "pending", "review": "rate_review",
                "done": "check_circle", "blocked": "block"}
MENTION = re.compile(r"(?<![\w@])@([a-z0-9._-]{2,30})", re.I)


# ---------------- small helpers ----------------
def _now() -> str:
    return clock.now().isoformat(timespec="seconds")


def dep_ids(step: dict) -> list[int]:
    return [int(x) for x in str(step.get("depends_on") or "").split(",") if x.strip().isdigit()]


def leader_of(a: dict) -> str:
    return a.get("owner") or ""


def reviewer_of(a: dict) -> str:
    return a.get("reviewer") or leader_of(a)


def member_map(roles: list[dict]) -> dict:
    return {r["name"]: (r["member"] or "") for r in roles}


def owner_of_step(step: dict, a: dict, roles: list[dict]) -> str:
    """Username responsible for a step: the member holding its role, otherwise the leader."""
    return member_map(roles).get(step.get("role") or "", "") or leader_of(a)


def _user_id(username: str) -> int | None:
    u = db.get_user_by_name(username) if username else None
    return u["id"] if u else None


def _step(step_id: int) -> dict | None:
    with db.connect() as con:
        row = con.execute("SELECT * FROM subtasks WHERE id=?", (step_id,)).fetchone()
    return dict(row) if row else None


def _context(step_id: int):
    s = _step(step_id)
    if not s:
        raise ValueError("This step no longer exists.")
    a = db.get_assignment(s["assignment_id"])
    return s, a, db.list_roles(a["id"])


def is_member(a: dict, roles: list[dict], username: str) -> bool:
    return username == leader_of(a) or username in member_map(roles).values()


# ---------------- activity + notifications ----------------
def log(assignment_id: int, actor: dict | None, text: str):
    with db.connect() as con:
        con.execute("INSERT INTO activity (assignment_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
                    (assignment_id, actor["id"] if actor else None, text, _now()))


def list_activity(assignment_id: int, limit: int = 40) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT a.*, u.username FROM activity a LEFT JOIN users u ON u.id = a.user_id "
                           "WHERE a.assignment_id=? ORDER BY a.created_at DESC, a.id DESC LIMIT ?",
                           (assignment_id, limit)).fetchall()
    return [dict(r) for r in rows]


def last_activity(assignment_id: int) -> dict:
    """username -> ISO time of their latest activity in this assignment."""
    with db.connect() as con:
        rows = con.execute("SELECT u.username, MAX(a.created_at) AS at FROM activity a JOIN users u ON u.id = a.user_id "
                           "WHERE a.assignment_id=? GROUP BY u.username", (assignment_id,)).fetchall()
    return {r["username"]: r["at"] for r in rows}


def notify(username: str, kind: str, text: str, assignment_id: int | None = None, step_id: int | None = None,
           dedupe: str | None = None, actor: dict | None = None) -> bool:
    """Send one in-app notification. Nobody is notified about their own action; a dedupe key is sent once."""
    if not username or (actor and actor["username"] == username):
        return False
    uid = _user_id(username)
    if uid is None:
        return False
    with db.connect() as con:
        if dedupe and con.execute("SELECT 1 FROM notifications WHERE user_id=? AND dedupe_key=?",
                                  (uid, dedupe)).fetchone():
            return False
        con.execute("INSERT INTO notifications (user_id, kind, body, assignment_id, subtask_id, created_at, is_read, "
                    "dedupe_key) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
                    (uid, kind, text, assignment_id, step_id, _now(), dedupe))
    return True


def list_notifications(user_id: int, limit: int = 20) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT ?",
                           (user_id, limit)).fetchall()
    return [dict(r) for r in rows]


def unread_count(user_id: int) -> int:
    with db.connect() as con:
        row = con.execute("SELECT COUNT(*) AS n FROM notifications WHERE user_id=? AND is_read=0", (user_id,)).fetchone()
    return int(row["n"])


def mark_read(notification_id: int, user_id: int):
    with db.connect() as con:
        con.execute("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?", (notification_id, user_id))


def mark_all_read(user_id: int):
    with db.connect() as con:
        con.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (user_id,))


def sync_due_notifications(user: dict, today: date | None = None) -> int:
    """'Due tomorrow' and 'overdue' reminders for the user's own unfinished steps (each sent once)."""
    from core.ui import load_overview                      # local import: ui imports this module indirectly
    today = today or clock.today()
    sent = 0
    for a in load_overview(user):
        for s in a["mine"]:
            if s["status"] == "done":
                continue
            due = date.fromisoformat(s["planned_due"])
            if due == today + timedelta(days=1):
                sent += notify(user["username"], "due", f"Due tomorrow: “{s['title']}” ({a['title']})", a["id"],
                               s["id"], dedupe=f"due:{s['id']}:{s['planned_due']}")
            elif due < today:
                sent += notify(user["username"], "overdue", f"Overdue since {due:%d %b}: “{s['title']}” "
                               f"({a['title']})", a["id"], s["id"], dedupe=f"overdue:{s['id']}:{s['planned_due']}")
    return sent


# ---------------- status + review ----------------
def allowed_statuses(a: dict, actor: str, current: str) -> list[str]:
    """Group work: only the reviewer can mark a step Done directly; members send it to review."""
    if not a.get("is_group"):
        opts = ["todo", "in_progress", "blocked", "done"]
    elif actor == reviewer_of(a):
        opts = ["todo", "in_progress", "blocked", "review", "done"]
    else:
        opts = ["todo", "in_progress", "blocked", "review"]
    return opts + ([current] if current not in opts else [])


def set_status(step_id: int, new: str, actor: dict, reason: str | None = None) -> str:
    """Move a step to a new status and tell the right people. Returns the status actually set
    (in group work a member's 'Done' becomes 'Ready for review')."""
    if new not in STATUSES:
        raise ValueError("Unknown status.")
    s, a, roles = _context(step_id)
    if new == "blocked" and not (reason or "").strip():
        raise ValueError("Say why the step is blocked.")
    if new == "done" and s.get("kind") == "submit":         # Turnitin checkpoint before submitting
        from core import turnitin
        why = turnitin.submit_blocked(a)
        if why:
            raise ValueError(why)
    if new == "done" and a["is_group"] and actor["username"] != reviewer_of(a):
        new = "review"
    if new == s["status"] and new != "blocked":
        return new
    with db.connect() as con:
        con.execute("UPDATE subtasks SET status=?, completed_at=?, blocked_reason=?, updated_at=? WHERE id=?",
                    (new, (s["completed_at"] or clock.today().isoformat()) if new == "done" else None,
                     reason.strip() if new == "blocked" else None, _now(), step_id))
    text = f"moved “{s['title']}” to {STATUSES[new]}" + (f" — {reason.strip()}" if new == "blocked" else "")
    log(a["id"], actor, text)
    if new == "review":
        notify(reviewer_of(a), "review", f"Review requested: “{s['title']}” by {actor['username']} ({a['title']})",
               a["id"], step_id, actor=actor)
    elif new == "blocked":
        notify(leader_of(a), "team", f"Blocked: “{s['title']}” — {reason.strip()} ({actor['username']})", a["id"],
               step_id, actor=actor)
    elif new == "done":
        _unlock_next(s, a, roles, actor)
    _meeting_triggers(a)
    return new


def _meeting_triggers(a: dict):
    """Steps changed: maybe a phase is finished or work is stuck -> suggest a meeting (core/meetings.py)."""
    if a.get("is_group"):
        from core import meetings                  # local import: meetings imports this module
        meetings.check_triggers(a)


def approve(step_id: int, actor: dict):
    s, a, roles = _context(step_id)
    if actor["username"] != reviewer_of(a):
        raise ValueError("Only the reviewer can approve steps.")
    set_status(step_id, "done", actor)
    notify(owner_of_step(s, a, roles), "review", f"Approved: “{s['title']}” ({a['title']})", a["id"], step_id,
           actor=actor)


def request_changes(step_id: int, actor: dict, comment: str):
    s, a, roles = _context(step_id)
    if actor["username"] != reviewer_of(a):
        raise ValueError("Only the reviewer can request changes.")
    if not (comment or "").strip():
        raise ValueError("Say what should change.")
    with db.connect() as con:
        con.execute("UPDATE subtasks SET status='in_progress', completed_at=NULL, updated_at=? WHERE id=?",
                    (_now(), step_id))
    add_comment(step_id, actor, f"Changes requested: {comment.strip()}", notify_owner=False)
    log(a["id"], actor, f"requested changes on “{s['title']}”")
    notify(owner_of_step(s, a, roles), "changes", f"Changes requested on “{s['title']}”: {comment.strip()}",
           a["id"], step_id, actor=actor)


def _unlock_next(done_step: dict, a: dict, roles: list[dict], actor: dict):
    """A step became Done: tell the owners of steps that were waiting only for finished steps."""
    steps = db.list_subtasks(a["id"])
    status = {x["id"]: x["status"] for x in steps}
    for x in steps:
        deps = dep_ids(x)
        if done_step["id"] in deps and x["status"] != "done" and all(status.get(d) == "done" for d in deps):
            notify(owner_of_step(x, a, roles), "can_start",
                   f"You can start “{x['title']}” — “{done_step['title']}” is done ({a['title']})", a["id"], x["id"],
                   dedupe=f"start:{x['id']}:{done_step['id']}")


def waiting_for(step: dict, steps: list[dict], a: dict, roles: list[dict]) -> list[tuple[str, str]]:
    """[(title, who)] of the unfinished steps this step depends on."""
    by_id = {x["id"]: x for x in steps}
    return [(by_id[d]["title"], owner_of_step(by_id[d], a, roles)) for d in dep_ids(step)
            if d in by_id and by_id[d]["status"] != "done"]


# ---------------- comments ----------------
def add_comment(step_id: int, actor: dict, body: str, notify_owner: bool = True) -> int:
    body = (body or "").strip()
    if not body:
        raise ValueError("Write a comment first.")
    s, a, roles = _context(step_id)
    with db.connect() as con:
        cid = con.execute("INSERT INTO comments (subtask_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
                          (step_id, actor["id"], body[:2000], _now())).lastrowid
    mentioned = {m.lower() for m in MENTION.findall(body)}
    for name in mentioned:
        if is_member(a, roles, name):
            notify(name, "mention", f"{actor['username']} mentioned you on “{s['title']}”: {body[:120]}", a["id"],
                   step_id, actor=actor)
    owner = owner_of_step(s, a, roles)
    if notify_owner and owner not in mentioned:
        notify(owner, "comment", f"{actor['username']} commented on “{s['title']}”: {body[:120]}", a["id"],
               step_id, actor=actor)
    if notify_owner:
        log(a["id"], actor, f"commented on “{s['title']}”")
    return cid


def list_comments(step_id: int) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT c.*, u.username FROM comments c JOIN users u ON u.id = c.user_id "
                           "WHERE c.subtask_id=? ORDER BY c.created_at, c.id", (step_id,)).fetchall()
    return [dict(r) for r in rows]


def comment_counts(assignment_id: int) -> dict:
    with db.connect() as con:
        rows = con.execute("SELECT c.subtask_id, COUNT(*) AS n FROM comments c JOIN subtasks s ON s.id = c.subtask_id "
                           "WHERE s.assignment_id=? GROUP BY c.subtask_id", (assignment_id,)).fetchall()
    return {r["subtask_id"]: int(r["n"]) for r in rows}


# ---------------- membership: join code, leader actions ----------------
def find_by_code(code: str) -> dict | None:
    code = (code or "").strip().upper()
    if len(code) != 6:
        return None
    with db.connect() as con:
        row = con.execute("SELECT id FROM assignments WHERE join_code=?", (code,)).fetchone()
    return db.get_assignment(row["id"]) if row else None


def open_roles(assignment_id: int) -> list[str]:
    return [r["name"] for r in db.list_roles(assignment_id) if not r["member"]]


def _steps_of_role(assignment_id: int, role: str) -> list[dict]:
    return [s for s in db.list_subtasks(assignment_id) if s.get("role") == role]


def join(code: str, role: str, user: dict) -> dict:
    a = find_by_code(code)
    if not a:
        raise ValueError("No group assignment has this code.")
    roles = db.list_roles(a["id"])
    if is_member(a, roles, user["username"]):
        raise ValueError("You are already in this group.")
    if role not in open_roles(a["id"]):
        raise ValueError("That role has just been taken — pick another one.")
    _set_member(a["id"], role, user["username"])
    n = len(_steps_of_role(a["id"], role))
    log(a["id"], user, f"joined as {role}")
    notify(leader_of(a), "team", f"{user['username']} joined “{a['title']}” as {role}", a["id"], actor=user)
    notify(user["username"], "assigned", f"You joined “{a['title']}” as {role}: {n} step(s) are yours", a["id"])
    return a


def _set_member(assignment_id: int, role: str, username: str):
    with db.connect() as con:
        con.execute("UPDATE roles SET member=? WHERE assignment_id=? AND name=?",
                    ((username or "").strip().lower(), assignment_id, role))


def _require_leader(a: dict, actor: dict):
    if actor["username"] != leader_of(a):
        raise ValueError("Only the group leader can do this.")


def remove_member(assignment_id: int, role: str, actor: dict):
    a = db.get_assignment(assignment_id)
    _require_leader(a, actor)
    old = member_map(db.list_roles(assignment_id)).get(role, "")
    _set_member(assignment_id, role, "")
    log(assignment_id, actor, f"removed {old or 'nobody'} from {role}")
    notify(old, "team", f"You were removed from “{a['title']}” ({role})", assignment_id, actor=actor)


def reassign_role(assignment_id: int, role: str, username: str, actor: dict):
    a = db.get_assignment(assignment_id)
    _require_leader(a, actor)
    username = (username or "").strip().lower()
    old = member_map(db.list_roles(assignment_id)).get(role, "")
    if username == old:
        return
    _set_member(assignment_id, role, username)
    log(assignment_id, actor, f"gave {role} to {username or 'nobody'}" + (f" (was {old})" if old else ""))
    n = len(_steps_of_role(assignment_id, role))
    notify(username, "assigned", f"You are now {role} in “{a['title']}”: {n} step(s) assigned to you",
           assignment_id, actor=actor)
    notify(old, "team", f"{role} in “{a['title']}” was given to {username or 'nobody'}", assignment_id, actor=actor)


def reassign_step(step_id: int, role: str, actor: dict):
    s, a, roles = _context(step_id)
    _require_leader(a, actor)
    with db.connect() as con:
        con.execute("UPDATE subtasks SET role=?, updated_at=? WHERE id=?", (role, _now(), step_id))
    log(a["id"], actor, f"reassigned “{s['title']}” to {role}")
    notify(member_map(roles).get(role) or leader_of(a), "assigned", f"Step assigned to you: “{s['title']}” "
           f"({a['title']})", a["id"], step_id, actor=actor)


def set_reviewer(assignment_id: int, username: str, actor: dict):
    a = db.get_assignment(assignment_id)
    _require_leader(a, actor)
    with db.connect() as con:
        con.execute("UPDATE assignments SET reviewer=? WHERE id=?", ((username or "").strip().lower() or None,
                                                                    assignment_id))
    log(assignment_id, actor, f"made {username or leader_of(a)} the reviewer")


def announce_new_assignment(assignment_id: int, actor: dict):
    """After a group assignment is saved: activity entry + 'assigned' notification for each named member."""
    a = db.get_assignment(assignment_id)
    log(assignment_id, actor, "created the assignment")
    steps = db.list_subtasks(assignment_id)
    for r in db.list_roles(assignment_id):
        if r["member"]:
            n = sum(1 for s in steps if s.get("role") == r["name"])
            notify(r["member"], "assigned", f"{actor['username']} added you to “{a['title']}” as {r['name']}: "
                   f"{n} step(s) are yours", assignment_id, actor=actor)


# ---------------- team overview (no personal risk / profile data) ----------------
def team_overview(a: dict, today: date | None = None) -> dict:
    today = today or clock.today()
    steps, roles = db.list_subtasks(a["id"]), db.list_roles(a["id"])
    seen = last_activity(a["id"])
    rows = []
    for r in roles:
        mine = [s for s in steps if s.get("role") == r["name"]]
        done = [s for s in mine if s["status"] == "done"]
        rows.append({"role": r["name"], "member": r["member"] or "",
                     "done": len(done), "total": len(mine),
                     "hours_done": sum(s["est_hours"] for s in done),
                     "hours_left": sum(s["est_hours"] for s in mine if s["status"] != "done"),
                     "late": sum(1 for s in mine if s["status"] != "done" and s["planned_due"] < today.isoformat()),
                     "blocked": sum(1 for s in mine if s["status"] == "blocked"),
                     "in_review": sum(1 for s in mine if s["status"] == "review"),
                     "last": seen.get(r["member"]) if r["member"] else None})
    total_h = sum(s["est_hours"] for s in steps) or 1
    progress = sum(s["est_hours"] for s in steps if s["status"] == "done") / total_h
    start = date.fromisoformat((a.get("start_date") or a["created_at"])[:10])
    deadline = date.fromisoformat(a["deadline"])
    elapsed = min(max((today - start).days / max((deadline - start).days, 1), 0.0), 1.0)
    issues = [s for s in steps if s["status"] == "blocked"
              or (s["status"] != "done" and s["planned_due"] < today.isoformat())]
    return {"members": rows, "progress": progress, "elapsed": elapsed,
            "on_track": progress >= elapsed - 0.10, "issues": issues, "steps": steps, "roles": roles}
