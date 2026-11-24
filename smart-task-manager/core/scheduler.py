"""Automatic sub-task scheduling: spread mini-deadlines between today and the final deadline."""
from datetime import date, timedelta

from core import clock


def _window(span: int, start: date, deadline: date) -> tuple[int, date]:
    """Working days and the last working day, keeping a buffer before the real deadline
    (1 day for short tasks, ~10% for long ones) so the student finishes early instead of on the last night."""
    buffer = 0 if span < 3 else max(1, round(span * 0.1))
    work_end = deadline - timedelta(days=buffer)
    return max((work_end - start).days, 1), work_end


def schedule(subtasks: list[dict], deadline: date, start: date | None = None) -> list[dict]:
    """Give each sub-task a planned_due date.

    One person (or steps without roles): one after another, proportional to cumulative estimated hours.
    Group work (steps with two or more roles): the phases (Prepare -> Design -> ...) still follow each other,
    but inside a phase every role works in parallel on its own steps. Each phase gets time in proportion to its
    longest role (the critical path), so members no longer wait for each other's unrelated steps.
    The order of the returned list is the order of the input.
    """
    start = start or clock.today()
    span = (deadline - start).days
    if span <= 0:
        return [{**s, "planned_due": deadline} for s in subtasks]
    work_days, work_end = _window(span, start, deadline)
    roles = {s.get("role") for s in subtasks if s.get("role")}
    out = (_sequential if len(roles) < 2 else _parallel)(subtasks, start, work_days, work_end)
    return respect_dependencies(out, work_end)


def _dependency_index(steps: list[dict]) -> list[list[int]]:
    """For each step, the positions of the steps it waits for: 'after' (titles, in plans and the editor) or
    'depends_on' (ids, for saved steps)."""
    by_title = {}
    by_id = {}
    for i, s in enumerate(steps):
        by_title.setdefault(str(s.get("title", "")).strip().lower(), i)
        if s.get("id") is not None:
            by_id[str(s["id"])] = i
    out = []
    for i, s in enumerate(steps):
        deps = [by_title.get(t.strip().lower()) for t in (s.get("after") or []) if isinstance(t, str)]
        deps += [by_id.get(x.strip()) for x in str(s.get("depends_on") or "").split(",") if x.strip()]
        out.append([d for d in dict.fromkeys(deps) if d is not None and d != i])
    return out


def respect_dependencies(steps: list[dict], work_end: date) -> list[dict]:
    """Make every step due strictly after all the steps it depends on (topological order), never after the end
    of the work window (the buffer before the deadline is kept). Done steps keep their date."""
    deps = _dependency_index(steps)
    indeg = [len(d) for d in deps]
    users = [[] for _ in steps]
    for i, d in enumerate(deps):
        for j in d:
            users[j].append(i)
    order, ready = [], [i for i, n in enumerate(indeg) if n == 0]
    while ready:                                          # Kahn's algorithm (list order on ties)
        i = ready.pop(0)
        order.append(i)
        for k in users[i]:
            indeg[k] -= 1
            if indeg[k] == 0:
                ready.append(k)
    order += [i for i in range(len(steps)) if i not in order]   # a cycle (should not happen): keep list order
    out = [dict(s) for s in steps]
    as_date = lambda v: date.fromisoformat(v) if isinstance(v, str) else v
    for s in out:
        s["planned_due"] = as_date(s["planned_due"])
    open_ = lambda i: out[i].get("status") != "done"
    for i in order:                                       # forward: push a step after its prerequisites
        if deps[i] and open_(i):
            latest = max(out[j]["planned_due"] for j in deps[i])
            if out[i]["planned_due"] <= latest:
                out[i]["planned_due"] = min(latest + timedelta(days=1), max(work_end, latest))
    earliest = min((s["planned_due"] for s in out), default=work_end)
    for i in reversed(order):                             # backward: near the deadline, pull prerequisites earlier
        for j in deps[i]:
            if open_(j) and out[j]["planned_due"] >= out[i]["planned_due"]:
                out[j]["planned_due"] = max(out[i]["planned_due"] - timedelta(days=1), earliest)
    return out


def _sequential(subtasks, start, work_days, work_end):
    total = sum(float(s["est_hours"]) for s in subtasks) or 1
    out, cum, prev = [], 0.0, start
    for s in subtasks:
        cum += float(s["est_hours"])
        due = start + timedelta(days=round(work_days * cum / total))
        due = max(due, prev)                       # keep the order
        out.append({**s, "planned_due": due})
        prev = due
    out[-1]["planned_due"] = work_end            # last step finishes at the end of the work window
    return out


def _parallel(subtasks, start, work_days, work_end):
    phases = list(dict.fromkeys(s.get("phase") or "" for s in subtasks))     # in plan order
    lanes = {}                                                                # (phase, role) -> [index]
    for i, s in enumerate(subtasks):
        lanes.setdefault((s.get("phase") or "", s.get("role") or ""), []).append(i)
    lane_hours = {k: sum(float(subtasks[i]["est_hours"]) for i in idx) for k, idx in lanes.items()}
    critical = {p: max(h for (ph, _), h in lane_hours.items() if ph == p) for p in phases}
    total = sum(critical.values()) or 1

    out = [dict(s) for s in subtasks]
    done_before = 0.0
    for p in phases:
        p_start = done_before / total
        p_end = (done_before + critical[p]) / total
        for (ph, _), idx in lanes.items():
            if ph != p:
                continue
            lane_total = lane_hours[(ph, _)] or 1
            cum, prev = 0.0, start + timedelta(days=round(work_days * p_start))
            for i in idx:
                cum += float(subtasks[i]["est_hours"])
                frac = p_start + (p_end - p_start) * cum / lane_total
                due = max(start + timedelta(days=round(work_days * frac)), prev)
                out[i]["planned_due"] = min(due, work_end)
                prev = due
        done_before += critical[p]
    for (ph, _), idx in lanes.items():               # the very last phase ends exactly at the work window's end
        if ph == phases[-1]:
            out[idx[-1]]["planned_due"] = work_end
    return out
