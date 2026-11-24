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
    if len(roles) < 2:
        return _sequential(subtasks, start, work_days, work_end)
    return _parallel(subtasks, start, work_days, work_end)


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
