"""Automatic sub-task scheduling: spread mini-deadlines between today and the final deadline."""
from datetime import date, timedelta


def schedule(subtasks: list[dict], deadline: date, start: date | None = None) -> list[dict]:
    """Give each sub-task a planned_due date, proportional to cumulative estimated hours.

    A small buffer is kept before the real deadline (1 day for short tasks, ~10% for long ones),
    so the student finishes early instead of on the last night.
    """
    start = start or date.today()
    span = (deadline - start).days
    if span <= 0:
        return [{**s, "planned_due": deadline} for s in subtasks]

    buffer = 0 if span < 3 else max(1, round(span * 0.1))
    work_end = deadline - timedelta(days=buffer)
    work_days = max((work_end - start).days, 1)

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
