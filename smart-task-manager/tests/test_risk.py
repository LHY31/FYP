"""core/risk.py: task risk formula (0.40 student + 0.35 urgency + 0.25 behind), levels and priority."""
from datetime import date, timedelta

import pytest

from core.risk import priority, task_risk

T = date(2026, 12, 3)


def steps(*items):
    """items: (hours, due_in_days, done)"""
    return [{"est_hours": h, "planned_due": (T + timedelta(days=d)).isoformat(), "status": "done" if dn else "todo"}
            for h, d, dn in items]


def test_formula_weights():
    probs = {"High": 0.5, "Medium": 0.2, "Low": 0.3}                  # student = 0.5 + 0.1 = 0.6
    subs = steps((10, -1, False), (10, 5, False))                       # 1 of 2 behind -> behind part = 1.0
    r = task_risk(probs, subs, T + timedelta(days=10), daily_hours=4, today=T)
    # urgency = 20 h / (10 days * 4 h) = 0.5
    assert r["parts"] == {"student": pytest.approx(0.24), "urgency": pytest.approx(0.175),
                          "behind": pytest.approx(0.25)}
    assert r["score"] == pytest.approx(0.24 + 0.175 + 0.25, abs=1e-3)
    assert r["level"] == "High"                                         # 0.665 >= 0.6


@pytest.mark.parametrize("high,expected", [(1.0, "Medium"), (0.0, "Low")])
def test_level_thresholds(high, expected):
    probs = {"High": high, "Medium": 0.0, "Low": 1 - high}
    subs = steps((1, 30, False))
    r = task_risk(probs, subs, T + timedelta(days=60), daily_hours=3, today=T)
    # only the student part counts: 0.40 (Medium, since 0.35 <= 0.40 < 0.6) or 0.0 (+ tiny urgency) -> Low
    assert r["level"] == expected


def test_threshold_boundaries():
    # student 1.0 (0.40) + urgency 0.6 (0.21) = 0.61 -> High; with urgency 0.5 (0.175) = 0.575 -> Medium
    probs = {"High": 1.0, "Medium": 0.0, "Low": 0.0}
    hi = task_risk(probs, steps((6, 9, False)), T + timedelta(days=10), daily_hours=1, today=T)
    mid = task_risk(probs, steps((5, 9, False)), T + timedelta(days=10), daily_hours=1, today=T)
    assert hi["score"] >= 0.6 and hi["level"] == "High"
    assert 0.35 <= mid["score"] < 0.6 and mid["level"] == "Medium"


def test_no_profile_uses_neutral_student():
    r = task_risk(None, steps((1, 30, False)), T + timedelta(days=60), 3, today=T)
    assert r["student"] == pytest.approx(0.33 + 0.165)


def test_all_done_and_overdue():
    assert task_risk(None, steps((2, 1, True)), T + timedelta(days=5), 3, today=T)["level"] == "Done"
    late = task_risk({"Low": 1.0}, steps((1, -5, False)), T - timedelta(days=1), 3, today=T)
    assert late["score"] == 1.0 and late["level"] == "High"


def test_priority_orders_by_risk_and_closeness():
    near = task_risk(None, steps((5, 1, False)), T + timedelta(days=2), 3, today=T)
    far = task_risk(None, steps((5, 20, False)), T + timedelta(days=30), 3, today=T)
    done = task_risk(None, steps((5, 1, True)), T + timedelta(days=2), 3, today=T)
    assert priority(near) > priority(far) > priority(done) == -1
