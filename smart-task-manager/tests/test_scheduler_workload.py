"""core/scheduler.py (mini-deadlines) and core/workload.py (weekly load, peaks, suggestions)."""
from datetime import date, timedelta

import pytest

from core import workload
from core.scheduler import respect_dependencies, schedule, work_end

START = date(2026, 12, 3)                                    # a Thursday


def plan(n, hours=3, roles=None, phases=None):
    out = []
    for i in range(n):
        s = {"title": f"Step {i + 1}", "est_hours": hours}
        if roles:
            s["role"] = roles[i % len(roles)]
        if phases:
            s["phase"] = phases[i * len(phases) // n]
        out.append(s)
    return out


@pytest.mark.parametrize("days", [0, 1, 2, 3, 6, 7, 14, 30, 90])
@pytest.mark.parametrize("group", [False, True])
def test_dates_never_after_deadline_or_before_start(days, group):
    deadline = START + timedelta(days=days)
    steps = plan(12, roles=["A", "B", "C"] if group else None,
                 phases=["Prepare", "Design", "Implementation", "Documentation & presentation"])
    out = schedule(steps, deadline, START)
    assert len(out) == 12
    for s in out:
        assert START <= s["planned_due"] <= deadline or days == 0 and s["planned_due"] == deadline


def test_buffer_before_deadline():
    out = schedule(plan(5), START + timedelta(days=20), START)
    assert max(s["planned_due"] for s in out) == START + timedelta(days=18)     # ~10% buffer kept
    assert work_end(START, START + timedelta(days=20)) == START + timedelta(days=18)


def test_sequential_order_kept():
    out = schedule(plan(8), START + timedelta(days=30), START)
    dues = [s["planned_due"] for s in out]
    assert dues == sorted(dues)


def test_parallel_roles_share_a_phase():
    steps = plan(6, roles=["Dev", "Writer"], phases=["Prepare"])
    out = schedule(steps, START + timedelta(days=30), START)
    dev = [s["planned_due"] for s in out if s["role"] == "Dev"]
    wri = [s["planned_due"] for s in out if s["role"] == "Writer"]
    assert dev[0] == wri[0]                          # both members start at the same time (parallel, not queued)


def test_step_never_due_before_its_prerequisite():
    steps = [{"title": "Research", "est_hours": 2, "role": "A", "phase": "Prepare"},
             {"title": "Design ERD", "est_hours": 5, "role": "B", "phase": "Design", "after": ["Research"]},
             {"title": "Build tables", "est_hours": 1, "role": "A", "phase": "Design", "after": ["Design ERD"]},
             {"title": "Write queries", "est_hours": 1, "role": "C", "phase": "Implementation",
              "after": ["Build tables"]}]
    for days in (3, 5, 10, 40):
        out = {s["title"]: s["planned_due"] for s in schedule(steps, START + timedelta(days=days), START)}
        if days >= 5:
            assert out["Research"] < out["Design ERD"] < out["Build tables"] < out["Write queries"], (days, out)
        else:                                       # too short to keep a day between each: never reversed
            assert out["Research"] <= out["Design ERD"] <= out["Build tables"] <= out["Write queries"], out


def test_respect_dependencies_done_steps_keep_date():
    steps = [{"title": "A", "planned_due": START + timedelta(days=5), "status": "done"},
             {"title": "B", "planned_due": START + timedelta(days=2), "after": ["A"]}]
    out = respect_dependencies(steps, START + timedelta(days=20))
    assert out[0]["planned_due"] == START + timedelta(days=5) and out[1]["planned_due"] == START + timedelta(days=6)


def test_weekends_are_not_skipped_by_design():
    """Students also study at weekends, so mini-deadlines can fall on Saturday / Sunday (documented behaviour)."""
    out = schedule(plan(10), START + timedelta(days=14), START)
    assert any(s["planned_due"].weekday() >= 5 for s in out)


# ---------------- workload ----------------
def _load(today):
    a1 = {"id": 1, "title": "Light", "deadline": (today + timedelta(days=12)).isoformat()}
    a2 = {"id": 2, "title": "Heavy", "deadline": (today + timedelta(days=12)).isoformat()}
    wk2 = (today + timedelta(days=8)).isoformat()
    subs = {1: [{"id": 11, "title": "L1", "est_hours": 4, "planned_due": wk2, "status": "todo"}],
            2: [{"id": 21, "title": "H1", "est_hours": 20, "planned_due": wk2, "status": "todo"},
                {"id": 22, "title": "H2", "est_hours": 3, "planned_due": wk2, "status": "done"},
                {"id": 23, "title": "Old", "est_hours": 2, "planned_due": (today - timedelta(days=9)).isoformat(),
                 "status": "todo"}]}
    return workload.weekly_load([a1, a2], subs, today), a1


def test_weekly_load_skips_done_and_moves_overdue_to_this_week():
    today = date(2026, 12, 3)
    load, _ = _load(today)
    assert set(load["subtask"]) == {"L1", "H1", "Old"}
    assert load.loc[load["subtask"] == "Old", "week"].iloc[0] == workload.week_start(today)


def test_peaks_and_suggestion_moves_the_lightest_assignment_earlier():
    today = date(2026, 12, 3)
    load, _ = _load(today)
    peaks = workload.find_peaks(load, capacity_week=21)
    over = peaks[peaks["over"] > 0]
    assert len(over) == 1 and over["hours"].iloc[0] == 24
    moves = workload.suggestions(load, capacity_week=21, today=today)
    assert moves and moves[0]["subtask_id"] == 11              # "Light" is moved, not "Heavy"
    assert workload.week_start(moves[0]["to_date"]) < workload.week_start(today + timedelta(days=8))


def test_empty_workload():
    import pandas as pd
    assert workload.find_peaks(pd.DataFrame(), 21).empty and workload.suggestions(pd.DataFrame(), 21) == []
