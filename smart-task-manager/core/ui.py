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
    """All assignments the user can see (own + group ones they are a member of), sorted by priority.

    For a group assignment where the user holds one or more roles, 'mine' holds only the steps of those
    roles, and risk / workload are calculated on 'mine'. Otherwise 'mine' is every step.
    """
    probs = student_probs(user)
    out = []
    for a in db.list_assignments(user["id"]):
        subs = db.list_subtasks(a["id"])
        roles = db.list_roles(a["id"])
        my_roles = {r["name"] for r in roles if r["member"] == user["username"]}
        mine = [s for s in subs if s.get("role") in my_roles] if my_roles else subs
        r = task_risk(probs, mine or subs, date.fromisoformat(a["deadline"]), user.get("daily_hours") or 3)
        out.append({**a, "subtasks": subs, "mine": mine, "roles": roles, "my_roles": my_roles,
                    "is_owner": a["user_id"] == user["id"], "risk": r, "priority": priority(r)})
    return sorted(out, key=lambda x: x["priority"], reverse=True)


def start_of(a: dict) -> date:
    return date.fromisoformat((a.get("start_date") or a["created_at"])[:10])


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
