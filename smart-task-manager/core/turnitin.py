"""Turnitin checkpoint. Turnitin has no student API, so nothing is checked inside the app: the plan gets a
"Run the Turnitin check" step, its details link to the APU LMS Turnitin area, and the student records the
similarity % (and optional AI-writing %) by hand. The final submission step cannot be Done until a result
within the target is recorded, unless the leader overrides it with a reason.
"""
import re
from datetime import date, timedelta

from core import clock, db

DEFAULT_URL = "https://lms2.apiit.edu.my/mod/assign/view.php?id=1285999"
_NOT_CONTENT = re.compile(r"(?i)rehears|presentation|\bdemo\b|slides|format|proofread|final check|workload matrix")
DEFAULT_TARGET = 20.0
SUBMIT = re.compile(r"(?i)\bsubmi(t|ssion)\b")
_TARGET = [re.compile(r"(?i)(?:similarity|turnitin|plagiarism)[^.%\n]{0,60}?(?:below|under|less than|lower than|"
                      r"not (?:exceed|be more than|more than)|no more than|max(?:imum)?\.?|at most|<=|≤|<)\s*(\d{1,2})"
                      r"(?:\.\d+)?\s*%"),
           re.compile(r"(?i)(?:below|under|less than|no more than|max(?:imum)?|at most|<=|≤|<)\s*(\d{1,2})\s*%[^.\n]{0,40}"
                      r"(?:similarity|turnitin|plagiarism)")]
_EACH_SUBMITS = re.compile(r"(?i)\beach\s+(?:group\s+)?(?:member|student)\s+"
                           r"(?:(?:must|should|will|is required to|has to|needs to)\s+)?"
                           r"(?:submit|submits|write|writes|produce|produces|complete|completes)\s+"
                           r"(?:their|his or her|his/her|her/his|an?|the)?\s*(?:own\s+)?(?:individual\s+)?"
                           r"(?:section|part|chapter|component)")
_EXAM = re.compile(r"(?i)\b(exams?|tests?|quiz(?:zes)?|mid-?terms?|revision)\b")
_WRITTEN = re.compile(r"(?i)\b(report|essay|paper|documentation|document|proposal|dissertation|thesis|write-?up|"
                      r"assignment submission|coursework)\b")
_PRESENTATION_UPLOAD = re.compile(r"(?i)\breport\b|upload (?:the |your )?slides|slides? (?:must be |are )?(?:uploaded|submitted)"
                                  r"|turnitin")


def checkpoint_applies(title: str, text: str, template: str | None) -> bool:
    """A Turnitin check only makes sense when something written is submitted.
    No: the 'Exam / test revision' template, or a title / brief about an exam, test, quiz or mid-term revision.
    Presentation-only work: only if the brief mentions a report, a slides upload or Turnitin."""
    title, text = title or "", text or ""
    if template == "Exam / test revision":
        return False
    if _EXAM.search(title) and not _WRITTEN.search(title):
        return False
    if _EXAM.search(text) and re.search(r"(?i)\b(revise|revision|exam|quiz|mid-?term)\b", text) \
            and not _WRITTEN.search(text) and not re.search(r"(?i)turnitin|\bsubmi(t|ssion)\b", text):
        return False
    if template == "Presentation" or (re.search(r"(?i)\bpresentation\b", title) and not _WRITTEN.search(title)):
        return bool(_PRESENTATION_UPLOAD.search(f"{title}\n{text}"))
    return True


# ---------------- where to check, what the target is ----------------
def turnitin_url(a: dict | None) -> str:
    """The assignment's own link -> TURNITIN_URL from secrets -> the APU LMS default."""
    if a and (a.get("turnitin_url") or "").strip():
        return a["turnitin_url"].strip()
    try:
        import streamlit as st
        url = st.secrets.get("TURNITIN_URL")
    except Exception:                                    # no secrets.toml at all
        url = None
    return str(url).strip() if url else DEFAULT_URL


def target_from_text(text: str | None) -> float | None:
    """'Turnitin similarity must be below 20%' -> 20.0 (None if the brief does not say)."""
    for pat in _TARGET:
        m = pat.search(text or "")
        if m and 1 <= int(m.group(1)) <= 60:
            return float(m.group(1))
    return None


def target_of(a: dict) -> float:
    return float(a.get("turnitin_target") or DEFAULT_TARGET)


# ---------------- the checkpoint step in a new plan ----------------
def step_title(target: float, member: str | None = None) -> str:
    base = f"Run the Turnitin check (target ≤ {target:g}%)"
    return f"{member}: Run the Turnitin check on your section (target ≤ {target:g}%)" if member else base


def add_checkpoint(steps: list[dict], roles: list[str], text: str | None, target: float) -> list[dict]:
    """Add 'Run the Turnitin check' to the last phase, before the submission step (which then waits for it).
    Owned by the leader (first role); one per member if the brief says each member submits their own section.
    Marks the submission step kind='submit' (adds one if the plan has none)."""
    if not steps or any(s.get("kind") == "turnitin" for s in steps):
        return steps
    last_phase = steps[-1].get("phase")
    submit = next((s for s in reversed(steps) if SUBMIT.search(s["title"]) and s.get("phase") == last_phase), None) \
        or next((s for s in reversed(steps) if SUBMIT.search(s["title"])), None)
    if submit is None:
        submit = {"title": "Submit the assignment", "description": "Upload the final files before the deadline.",
                  "est_hours": 0.5, "phase": last_phase, "role": roles[0] if roles else None, "after": []}
        steps = steps + [submit]
    submit["kind"] = "submit"
    if roles:                                            # the leader submits, whether it was found or added
        submit["role"] = roles[0]
    each = bool(roles) and len(roles) > 1 and bool(_EACH_SUBMITS.search(text or ""))
    owners = roles if each else [roles[0] if roles else None]
    by_title = {s["title"]: s for s in steps}
    # the check needs the written content, not the formatting / rehearsal that can run alongside it
    content = [t for t in submit.get("after") or [] if t != submit["title"] and not _NOT_CONTENT.search(t)] \
        or [t for t in submit.get("after") or [] if t != submit["title"]]
    checks = []
    for r in owners:
        short = r.split(" — ")[0] if (each and r) else None
        own = [t for t in content if by_title.get(t, {}).get("role") == r] if each else []
        checks.append({"title": step_title(target, short), "kind": "turnitin", "phase": submit.get("phase"),
                       "role": r, "est_hours": 1.0,
                       "description": f"Upload the draft to Turnitin (APU LMS) and record the similarity here. "
                                      f"Target: {target:g}% or less.",
                       "after": own or content})
    i = steps.index(submit)
    steps = steps[:i] + checks + steps[i:]
    submit["after"] = list(dict.fromkeys((submit.get("after") or []) + [c["title"] for c in checks]))
    return steps


def place_checkpoints(steps: list[dict]) -> list[dict]:
    """After scheduling: each Turnitin check is due 3 days before the submission step that waits for it (2 if the
    plan is very short). Its prerequisites are pulled earlier when needed so they still come first."""
    by_title = {s["title"]: s for s in steps}
    as_date = lambda v: date.fromisoformat(v) if isinstance(v, str) else v
    earliest = min((as_date(s["planned_due"]) for s in steps), default=None)
    for t in [s for s in steps if s.get("kind") == "turnitin" and s.get("status") != "done"]:
        sub = next((s for s in steps if s.get("kind") == "submit" and t["title"] in (s.get("after") or [])), None)
        if not sub:
            continue
        sub_due = as_date(sub["planned_due"])
        due = sub_due - timedelta(days=3)
        if earliest and due < earliest:
            due = max(sub_due - timedelta(days=2), earliest)
        t["planned_due"] = due
        _pull_earlier(t, by_title, earliest, as_date)
    return steps


def _pull_earlier(step: dict, by_title: dict, earliest, as_date):
    """Make every (indirect) prerequisite of `step` due strictly before it (never before `earliest`)."""
    todo = [step]
    while todo:
        cur = todo.pop()
        for t in cur.get("after") or []:
            dep = by_title.get(t)
            if dep and dep.get("status") != "done" and as_date(dep["planned_due"]) >= as_date(cur["planned_due"]):
                dep["planned_due"] = max(as_date(cur["planned_due"]) - timedelta(days=1), earliest or date.min)
                todo.append(dep)


# ---------------- results ----------------
def record(assignment_id: int, step_id: int | None, user: dict, similarity: float, ai_percent: float | None,
           note: str, checked_on: date | None = None) -> int:
    checked_on = checked_on or clock.today()
    if not 0 <= float(similarity) <= 100:
        raise ValueError("Similarity must be between 0 and 100%.")
    if ai_percent is not None and not 0 <= float(ai_percent) <= 100:
        raise ValueError("AI-writing % must be between 0 and 100%.")
    with db.connect() as con:
        return con.execute(
            "INSERT INTO turnitin_checks (assignment_id, subtask_id, user_id, similarity, ai_percent, note, checked_on, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (assignment_id, step_id, user["id"], float(similarity), None if ai_percent is None else float(ai_percent),
             (note or "").strip(), checked_on.isoformat(), clock.now().isoformat(timespec="seconds"))).lastrowid


def results(assignment_id: int, step_id: int | None = None) -> list[dict]:
    """Recorded checks, newest first (optionally for one checkpoint step)."""
    with db.connect() as con:
        rows = con.execute("SELECT t.*, u.username FROM turnitin_checks t LEFT JOIN users u ON u.id = t.user_id "
                           "WHERE t.assignment_id=? ORDER BY t.checked_on DESC, t.id DESC", (assignment_id,)).fetchall()
    out = [dict(r) for r in rows]
    return [r for r in out if step_id is None or r["subtask_id"] == step_id]


def latest(assignment_id: int, step_id: int | None = None) -> dict | None:
    rows = results(assignment_id, step_id)
    return rows[0] if rows else None


def status(a: dict) -> dict:
    """{'checks': [checkpoint steps], 'missing': [...], 'over': [(step, result)], 'ok': bool, 'latest': result}.
    ok = every checkpoint has a latest result within the target. Assignments without a checkpoint are ok."""
    target = target_of(a)
    checks = [s for s in db.list_subtasks(a["id"]) if s.get("kind") == "turnitin"]
    missing, over = [], []
    for s in checks:
        r = latest(a["id"], s["id"])
        if r is None:
            missing.append(s)
        elif r["similarity"] > target:
            over.append((s, r))
    return {"checks": checks, "missing": missing, "over": over, "ok": not missing and not over,
            "latest": latest(a["id"]), "target": target}


def submit_blocked(a: dict) -> str | None:
    """Why the submission step can't be Done yet (None = allowed)."""
    if a.get("turnitin_override"):
        return None
    st_ = status(a)
    if not st_["checks"] or st_["ok"]:
        return None
    t = st_["target"]
    if st_["missing"]:
        return f"Record a Turnitin result first (step “{st_['missing'][0]['title']}”) — it must be {t:g}% or less."
    s, r = st_["over"][0]
    return (f"The latest Turnitin similarity is {r['similarity']:g}% (target {t:g}%). Revise and check again, or the "
            "leader can override with a reason.")


def override(a: dict, actor: dict, reason: str):
    if actor["username"] != a.get("owner"):
        raise ValueError("Only the group leader can override the Turnitin checkpoint.")
    if not (reason or "").strip():
        raise ValueError("Give a reason for the override.")
    with db.connect() as con:
        con.execute("UPDATE assignments SET turnitin_override=? WHERE id=?",
                    (f"{reason.strip()} (by {actor['username']}, {clock.today():%d %b})", a["id"]))
