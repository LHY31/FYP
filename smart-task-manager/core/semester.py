"""Semester calendar: teaching weeks <-> dates.

Week 1 starts on the Monday the student sets in My profile (semester_start); a semester has N teaching weeks
(semester_weeks, default 14). Every assignment keeps its own copy of the creator's semester, so group members
from another intake still see the same week numbers for it.
"""
from dataclasses import dataclass
from datetime import date, timedelta

DEFAULT_WEEKS = 14
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass(frozen=True)
class Semester:
    start: date | None = None          # Monday of Week 1; None = not set (today-based fallback)
    weeks: int = DEFAULT_WEEKS

    @property
    def known(self) -> bool:
        return self.start is not None


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _parse(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def from_user(user: dict | None) -> Semester:
    if not user:
        return Semester()
    start = _parse(user.get("semester_start"))
    return Semester(monday_of(start) if start else None, int(user.get("semester_weeks") or DEFAULT_WEEKS))


def for_assignment(a: dict, user: dict | None = None) -> Semester:
    """The assignment's own semester (copied from its creator); older assignments fall back to the viewer's."""
    start = _parse(a.get("semester_start"))
    if start:
        return Semester(monday_of(start), int(a.get("semester_weeks") or DEFAULT_WEEKS))
    return from_user(user)


def week_of(d: date, sem: Semester) -> int | None:
    """Teaching week number of a date: 1..weeks inside the semester, <= 0 before Week 1, > weeks after the last
    week. None if the semester start is not set."""
    if not sem.known:
        return None
    return (d - sem.start).days // 7 + 1


def weekday_index(weekday: str | None) -> int:
    w = (weekday or "Fri").strip()[:3].title()
    return WEEKDAYS.index(w) if w in WEEKDAYS else 4


def date_for_week(week: int, weekday: str = "Fri", sem: Semester | None = None) -> date | None:
    """Date of a weekday in a teaching week, e.g. Friday of Week 10. None if the semester start is not set."""
    if not sem or not sem.known:
        return None
    return sem.start + timedelta(days=(int(week) - 1) * 7 + weekday_index(weekday))


def semester_end(sem: Semester) -> date | None:
    """Last day (Sunday) of the last teaching week."""
    return sem.start + timedelta(days=sem.weeks * 7 - 1) if sem.known else None


def week_text(d: date, sem: Semester) -> str:
    """'Week 12', 'Before Week 1' or 'After Week 14' ('' if no semester is set)."""
    w = week_of(d, sem)
    if w is None:
        return ""
    if w < 1:
        return "Before Week 1"
    if w > sem.weeks:
        return f"After Week {sem.weeks}"
    return f"Week {w}"


def deadline_text(d: date, sem: Semester, year: bool = False) -> str:
    """'Week 12 · Fri 4 Dec' (or just 'Fri 4 Dec' without a semester)."""
    day = f"{d:%a} {d.day} {d:%b}" + (f" {d:%Y}" if year else "")
    wk = week_text(d, sem)
    return f"{wk} · {day}" if wk else day


def now_text(today: date, sem: Semester) -> str:
    """Header text for today: 'Week 9 of 14', 'Semester starts in 5 days', 'Semester ended'."""
    w = week_of(today, sem)
    if w is None:
        return ""
    if w < 1:
        days = (sem.start - today).days
        return f"Semester starts in {days} day{'s' if days != 1 else ''}"
    if w > sem.weeks:
        return f"Semester ended (Week {sem.weeks} was the last)"
    return f"Week {w} of {sem.weeks}"


def resolve_deadline(stated: date | None, week: int | None, weekday: str | None, sem: Semester,
                     today: date) -> tuple[date, str, int | None]:
    """Pick the deadline in the order: a date stated in the brief -> 'Week N' (Friday unless a weekday is given)
    -> estimated end of the semester (Friday of the last week; without a semester, two weeks from today).
    Returns (deadline, source, week) with source 'stated' | 'teaching_week' | 'default'."""
    if stated:
        return stated, "stated", week_of(stated, sem)
    if week and sem.known:
        return date_for_week(week, weekday or "Fri", sem), "teaching_week", int(week)
    if sem.known:
        last = date_for_week(sem.weeks, "Fri", sem)
        if last > today:
            return last, "default", sem.weeks
    return today + timedelta(days=14), "default", week
