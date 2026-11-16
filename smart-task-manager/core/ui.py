"""Shared UI helpers."""
import json
from datetime import date

import streamlit as st

from core import db
from core.risk import priority, task_risk

RISK_COLORS = {"High": "#d64545", "Medium": "#e6a23c", "Low": "#3c9d5d", "Done": "#7a869a"}


def badge(level: str) -> str:
    c = RISK_COLORS.get(level, "#7a869a")
    return (f"<span style='background:{c}1a;color:{c};border:1px solid {c}55;padding:2px 10px;"
            f"border-radius:999px;font-size:0.8rem;font-weight:600'>{level}{'' if level == 'Done' else ' risk'}</span>")


def current_user() -> dict | None:
    uid = st.session_state.get("user_id")
    return db.get_user(uid) if uid else None


def student_probs(user: dict) -> dict | None:
    return json.loads(user["risk_probs"]) if user and user.get("risk_probs") else None


def load_overview(user: dict) -> list[dict]:
    """All assignments of the user with their sub-tasks, risk and priority, sorted by priority."""
    probs = student_probs(user)
    out = []
    for a in db.list_assignments(user["id"]):
        subs = db.list_subtasks(a["id"])
        r = task_risk(probs, subs, date.fromisoformat(a["deadline"]), user.get("daily_hours") or 3)
        out.append({**a, "subtasks": subs, "risk": r, "priority": priority(r)})
    return sorted(out, key=lambda x: x["priority"], reverse=True)


def days_text(days: int) -> str:
    if days < 0:
        return f"overdue by {-days} day{'s' if days != -1 else ''}"
    if days == 0:
        return "due today"
    if days == 1:
        return "due tomorrow"
    return f"due in {days} days"


def onboarding_nudge(user: dict):
    if not user.get("risk_level"):
        st.info("Complete **My Profile** (15 quick questions) so the system can predict your deadline risk. "
                "Until then, a neutral risk is assumed.", icon="🧭")
