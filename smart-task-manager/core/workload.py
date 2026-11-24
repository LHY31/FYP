"""Cross-assignment workload balancing.

Each unfinished sub-task's hours are placed in the week of its planned due date. A week is a
peak when its hours exceed the student's weekly capacity (daily study hours x 7). For each peak
week, the system suggests moving sub-tasks of the *lightest* assignment due that week into an
earlier week with spare capacity (= "finish less demanding assignments early").
"""
from datetime import date, timedelta

import pandas as pd

from core import clock


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_load(assignments: list[dict], subtasks_by_a: dict, today: date | None = None) -> pd.DataFrame:
    today = today or clock.today()
    rows = []
    for a in assignments:
        for s in subtasks_by_a[a["id"]]:
            if s["status"] == "done":
                continue
            due = max(date.fromisoformat(s["planned_due"]), today)
            rows.append({"week": week_start(due), "assignment": a["title"], "assignment_id": a["id"],
                         "subtask_id": s["id"], "subtask": s["title"], "hours": s["est_hours"],
                         "due": due, "deadline": date.fromisoformat(a["deadline"])})
    return pd.DataFrame(rows)


def find_peaks(load: pd.DataFrame, capacity_week: float) -> pd.DataFrame:
    if load.empty:
        return pd.DataFrame(columns=["week", "hours", "capacity", "over", "deadlines"])
    wk = load.groupby("week").agg(hours=("hours", "sum")).reset_index()
    dl = load.drop_duplicates("assignment_id")
    dl = dl.assign(dweek=dl["deadline"].map(week_start)).groupby("dweek").size()
    wk["deadlines"] = wk["week"].map(dl).fillna(0).astype(int)
    wk["capacity"] = capacity_week
    wk["over"] = (wk["hours"] - capacity_week).round(1)
    return wk.sort_values("week")


def suggestions(load: pd.DataFrame, capacity_week: float, today: date | None = None) -> list[dict]:
    """Return a list of suggested moves: {subtask_id, subtask, assignment, from_week, to_date, hours, reason}"""
    today = today or clock.today()
    if load.empty:
        return []
    hours = load.groupby("week")["hours"].sum().to_dict()
    this_week = week_start(today)
    moves = []
    for wk in sorted(hours):
        if hours[wk] <= capacity_week:
            continue
        in_week = load[load["week"] == wk]
        # lightest assignment (fewest remaining hours this week) gets pulled forward
        by_a = in_week.groupby(["assignment_id", "assignment"])["hours"].sum().sort_values()
        for (aid, aname), _ in by_a.items():
            for _, s in in_week[in_week["assignment_id"] == aid].sort_values("due").iterrows():
                if hours[wk] <= capacity_week:
                    break
                # find the latest earlier week with enough spare capacity
                target = None
                w = wk - timedelta(days=7)
                while w >= this_week:
                    if hours.get(w, 0) + s["hours"] <= capacity_week:
                        target = w
                        break
                    w -= timedelta(days=7)
                if target is None:
                    continue
                new_due = max(target + timedelta(days=4), today)   # Friday of the target week
                reason = f"Week of {wk:%d %b} has {hours[wk]:.0f}h planned (capacity {capacity_week:.0f}h)."
                hours[wk] -= s["hours"]
                hours[target] = hours.get(target, 0) + s["hours"]
                moves.append({"subtask_id": int(s["subtask_id"]), "subtask": s["subtask"], "assignment": aname,
                              "hours": s["hours"], "from_week": wk, "to_date": new_due,
                              "reason": reason})
    return moves
