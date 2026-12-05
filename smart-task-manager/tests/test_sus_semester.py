"""core/sus.py (SUS scoring) and core/semester.py (teaching weeks)."""
from datetime import date

import pytest

from core import semester
from core.semester import Semester
from core.sus import grade, sus_score


# ---------------- SUS ----------------
def test_sus_formula_odd_minus_one_even_five_minus():
    assert sus_score([5, 1] * 5) == 100.0                   # best answers
    assert sus_score([1, 5] * 5) == 0.0                     # worst answers
    assert sus_score([3] * 10) == 50.0                      # all neutral
    # odd: 4-1=3, even: 5-2=3 -> 3*10 = 30 -> x2.5 = 75
    assert sus_score([4, 2, 4, 2, 4, 2, 4, 2, 4, 2]) == 75.0


@pytest.mark.parametrize("bad", [[3] * 9, [3] * 11, [0] + [3] * 9, [6] + [3] * 9])
def test_sus_rejects_bad_answers(bad):
    with pytest.raises(ValueError):
        sus_score(bad)


def test_sus_grades():
    assert grade(85).startswith("Excellent") and grade(70).startswith("Above") and grade(55).startswith("Below")
    assert grade(40).startswith("Poor")


# ---------------- semester ----------------
SEM = Semester(date(2026, 9, 21))                             # a Monday; default 14 weeks


def test_default_weeks_and_monday():
    assert semester.DEFAULT_WEEKS == 14 and SEM.weeks == 14
    u = {"semester_start": "2026-09-23"}                      # a Wednesday -> moved to that week's Monday
    assert semester.from_user(u).start == date(2026, 9, 21)


def test_teaching_week_numbers():
    assert semester.week_of(date(2026, 9, 21), SEM) == 1
    assert semester.week_of(date(2026, 9, 27), SEM) == 1      # Sunday still Week 1
    assert semester.week_of(date(2026, 12, 3), SEM) == 11
    assert semester.week_text(date(2026, 9, 1), SEM) == "Before Week 1"
    assert semester.week_text(date(2027, 1, 30), SEM) == "After Week 14"
    assert semester.week_of(date(2026, 12, 3), Semester()) is None


def test_date_for_week_and_end():
    assert semester.date_for_week(10, "Fri", SEM) == date(2026, 11, 27)
    assert semester.date_for_week(10, "monday", SEM) == date(2026, 11, 23)
    assert semester.semester_end(SEM) == date(2026, 12, 27)
    assert semester.now_text(date(2026, 12, 3), SEM) == "Week 11 of 14"


def test_resolve_deadline_order():
    today = date(2026, 12, 3)
    assert semester.resolve_deadline(date(2026, 12, 20), 12, None, SEM, today)[1] == "stated"
    d, src, wk = semester.resolve_deadline(None, 12, "Thu", SEM, today)
    assert (d, src, wk) == (date(2026, 12, 10), "teaching_week", 12)
    d, src, _ = semester.resolve_deadline(None, None, None, SEM, today)
    assert src == "default" and d == date(2026, 12, 25)          # Friday of Week 14
    d, src, _ = semester.resolve_deadline(None, None, None, Semester(), today)
    assert src == "default" and (d - today).days == 14           # no semester: two weeks from today
