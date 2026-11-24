"""One clock for the whole app: "today" in the student's time zone, not the server's.

Streamlit Community Cloud runs in UTC, 8 hours behind Malaysia, so date.today() there would give yesterday's date
until 8 am (wrong overdue labels, week strip and greeting). Set TIMEZONE in secrets.toml or the environment to
change it; the default is Asia/Kuala_Lumpur."""
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Kuala_Lumpur"


def _zone() -> ZoneInfo:
    name = os.environ.get("TIMEZONE")
    if not name:
        try:
            import streamlit as st
            name = st.secrets.get("TIMEZONE")
        except Exception:
            name = None
    try:
        return ZoneInfo(str(name or DEFAULT_TIMEZONE))
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def now() -> datetime:
    """Local wall-clock time (naive, like the ISO strings already stored in the database)."""
    return datetime.now(_zone()).replace(tzinfo=None)


def today() -> date:
    return now().date()
