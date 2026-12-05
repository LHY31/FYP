"""Shared UI helpers and the app's design system (colours, chips, page header, empty states, charts)."""
import html as _html
import json
import re
import time
from datetime import date

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

from core import db, semester
from core.risk import priority, task_risk

# ---------------- colour system (defined once) ----------------
PRIMARY = {"light": "#4338CA", "dark": "#818CF8"}             # brand: buttons, links, "today", progress

# Risk colours are used ONLY for risk (pills, card accents, late labels).
RISK_COLORS = {"High": "#DC2626", "Medium": "#D97706", "Low": "#16A34A", "Done": "#64748B"}
_RISK_DARK = {"High": "#F87171", "Medium": "#FBBF24", "Low": "#4ADE80", "Done": "#94A3B8"}

# 8 soft module colours (no red / amber / green, so they never look like a risk level).
# Each entry: (light-mode colour, dark-mode colour). Ordered so that neighbours differ strongly in hue:
# a user's 1st module gets the 1st colour, the 2nd module the 2nd, and so on (see module_index).
MODULE_PALETTE = [
    ("#4F46E5", "#A5B4FC"),   # indigo
    ("#0891B2", "#67E8F9"),   # cyan
    ("#DB2777", "#F9A8D4"),   # pink
    ("#9A5B32", "#E7B48F"),   # brown
    ("#7C3AED", "#C4B5FD"),   # violet
    ("#2F6690", "#93C5FD"),   # steel blue
    ("#86198F", "#F0ABFC"),   # plum
    ("#475569", "#CBD5E1"),   # slate (also used when there is no module)
]


def is_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def mode() -> str:
    return "dark" if is_dark() else "light"


def colors() -> dict:
    """Neutral colours for custom HTML, matching config.toml for the current light / dark mode."""
    if is_dark():
        return {"text": "#E5E7EB", "muted": "#9CA3AF", "card": "#171A21", "border": "#2A2F3A",
                "subtle": "#1F232C", "primary": PRIMARY["dark"]}
    return {"text": "#111827", "muted": "#6B7280", "card": "#FFFFFF", "border": "#E3E6EB",
            "subtle": "#F3F4F6", "primary": PRIMARY["light"]}


def risk_color(level: str) -> str:
    return (_RISK_DARK if is_dark() else RISK_COLORS).get(level, RISK_COLORS["Done"])


def _module_key(module: str | None) -> str:
    """'DMTA' and 'Data Mining and Text Analytics (DMTA)' are the same module -> same colour."""
    return module_code(module).upper()


_ORDER_CACHE: dict = {}


def _module_order() -> list[str]:
    """The signed-in user's modules in order of first appearance (oldest assignment first).
    Cached for 2 seconds, so one page run asks the database once instead of once per badge."""
    uid = st.session_state.get("user_id")
    hit = _ORDER_CACHE.get(uid)
    if hit and time.monotonic() - hit[0] < 2:
        return hit[1]
    order: list[str] = []
    for a in sorted(db.list_assignments(uid) if uid else [], key=lambda a: (a["created_at"] or "", a["id"])):
        key = _module_key(a["module"])
        if key and key not in order:
            order.append(key)
    _ORDER_CACHE[uid] = (time.monotonic(), order)
    return order


def module_index(module: str | None) -> int:
    """Palette index for a module. Modules get palette colours in the order they first appear in the user's
    assignments, so up to 8 modules are guaranteed distinct for one user. A module the user doesn't have yet
    (e.g. while typing a new one) gets the next free colour."""
    key = _module_key(module)
    if not key:
        return len(MODULE_PALETTE) - 1                       # no module -> neutral slate
    order = _module_order()
    pos = order.index(key) if key in order else len(order)
    return pos % len(MODULE_PALETTE)


def module_color(module: str | None) -> str:
    light, dark = MODULE_PALETTE[module_index(module)]
    return dark if is_dark() else light


_STOP = {"and", "of", "the", "for", "in", "to", "with", "a", "an", "&"}


def module_code(module: str | None) -> str:
    """Short label for a module badge.
    'Data Mining and Text Analytics (DMTA)' -> 'DMTA'   (code in brackets)
    'CT108-3-3-DSC Data Science'           -> 'DSC'    (last part of a university module code)
    'DMTA'                                 -> 'DMTA'   (already short)
    'DMTA Assignment'                      -> 'DMTA'   (an all-caps word)
    'Data Mining and Text Analytics'       -> 'DMTA'   (initials)"""
    m = (module or "").strip()
    if not m:
        return ""
    hit = re.search(r"[(\[]\s*([A-Z][A-Z0-9]{1,7})\s*[)\]]", m)
    if hit:
        return hit.group(1)
    hit = re.search(r"\b[A-Z]{2,5}\d{3,4}(?:-\d+)*-([A-Z]{2,6})\b", m)
    if hit:
        return hit.group(1)
    if len(m) <= 8:
        return m
    hit = re.search(r"\b([A-Z]{2,6})\b", m)
    if hit:
        return hit.group(1)
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9]*", m) if w.lower() not in _STOP]
    if len(words) >= 2:
        return "".join(w[0] for w in words[:6]).upper()
    return m.split()[0][:12]


# ---------------- small HTML pieces ----------------
def esc(text) -> str:
    """User text (titles, step names, roles, usernames, PDF text) going into custom HTML: escape it, so '<', '&'
    or quotes show as text and a teammate cannot put HTML onto someone else's dashboard."""
    return _html.escape("" if text is None else str(text), quote=True)


def chip(text: str, color: str, *, filled: bool = True, size: str = "0.72rem") -> str:
    bg = f"{color}1f" if filled else "transparent"
    return (f"<span class='stm-chip' style='color:{color};background:{bg};border:1px solid {color}33;"
            f"font-size:{size}'>{text}</span>")


def module_badge(module: str | None) -> str:
    return chip(esc(module_code(module)), module_color(module)) if module else ""


def risk_pill(level: str) -> str:
    return chip(level if level == "Done" else f"{level} risk", risk_color(level))


def badge(level: str) -> str:                                   # kept for older call sites
    return risk_pill(level)


def neutral_chip(text: str) -> str:
    return chip(esc(text), colors()["muted"])


def member_chips(members: list[str]) -> str | None:
    """Chips for group members: a grey "not registered yet" note for usernames with no account (still allowed —
    they see the group as soon as they register with that username). None when there are no members."""
    from core import db
    members = list(dict.fromkeys(m for m in members if m))
    if not members:
        return None
    known = db.existing_usernames(members)
    parts = [chip(esc(m), colors()["primary"]) if m in known
             else neutral_chip(f"{m} · not registered yet") for m in members]
    note = ("<div class='stm-muted' style='font-size:0.75rem;margin-top:4px'>Not registered yet = no account with "
            "that username. They see this group as soon as they create an account with exactly that name.</div>"
            if len(known) < len(members) else "")
    return f"<div style='display:flex;flex-wrap:wrap;gap:6px;margin:4px 0'>{''.join(parts)}</div>{note}"


def icon(name: str, color: str | None = None, size: str = "1.05em") -> str:
    """Google Material Symbol inside custom HTML (Streamlit already loads the font)."""
    style = f"font-size:{size};" + (f"color:{color};" if color else "")
    return f"<span class='stm-icon' style='{style}'>{name}</span>"


def bar(fraction: float, color: str | None = None, height: int = 5) -> str:
    c = colors()
    fill = color or c["primary"]
    pct = max(0.0, min(1.0, fraction)) * 100
    return (f"<div style='background:{c['subtle']};border-radius:99px;height:{height}px;overflow:hidden'>"
            f"<div style='width:{pct:.0f}%;background:{fill};height:100%;border-radius:99px'></div></div>")


def html(markup: str):
    st.markdown(markup, unsafe_allow_html=True)


# ---------------- semester weeks ----------------
def user_semester(user: dict | None) -> semester.Semester:
    return semester.from_user(user)


def assignment_semester(a: dict, user: dict | None) -> semester.Semester:
    return semester.for_assignment(a, user)


def due_label(a: dict, user: dict | None, year: bool = False) -> str:
    """'Week 12 · Fri 4 Dec' for an assignment's deadline (its own semester, so teammates see the same weeks)."""
    return semester.deadline_text(date.fromisoformat(a["deadline"]), assignment_semester(a, user), year)


def is_estimated(a: dict) -> bool:
    """The deadline was guessed (no date or week in the brief) and nobody confirmed or changed it."""
    return a.get("deadline_source") == "default"


def estimated_chip() -> str:
    return chip("estimated", risk_color("Medium"))


# ---------------- page structure ----------------
def page_header(title: str, subtitle: str = "", action: tuple[str, str, str] | None = None, kicker: str = ""):
    """Plain title + small grey subtitle; optional primary button on the right: (label, page_path, icon)."""
    left, right = st.columns([5, 1.4], vertical_alignment="bottom")
    with left:
        if kicker:
            html(f"<div class='stm-kicker'>{kicker}</div>")
        html(f"<h1 class='stm-title'>{title}</h1>"
             + (f"<div class='stm-subtitle'>{subtitle}</div>" if subtitle else ""))
    if action:
        label, page, ic = action
        if right.button(label, icon=ic, type="primary", width="stretch", key=f"hdr_{page}"):
            st.switch_page(page)


def empty_state(icon_name: str, title: str, text: str, button: tuple[str, str, str] | None = None):
    """Friendly message + a primary button to the next action. button = (label, page_path, icon)."""
    with st.container(border=True):
        c = colors()
        html(f"<div style='text-align:center;padding:28px 8px 6px'>{icon(icon_name, c['primary'], '2.2rem')}"
             f"<div style='font-weight:650;font-size:1.05rem;margin-top:8px'>{title}</div>"
             f"<div style='color:{c['muted']};font-size:0.9rem;margin-top:4px'>{text}</div></div>")
        if button:
            _, mid, _ = st.columns([1, 1.2, 1])
            label, page, ic = button
            if mid.button(label, icon=ic, type="primary", width="stretch", key=f"empty_{page}"):
                st.switch_page(page)
        st.write("")


def section_title(text: str, right_html: str = ""):
    html(f"<div class='stm-section'><span>{text}</span>{right_html}</div>")


# ---------------- charts: one shared Plotly style ----------------
pio.templates["stm"] = go.layout.Template(layout=go.Layout(
    font=dict(family="Inter, sans-serif", size=12),
    colorway=[light for light, _ in MODULE_PALETTE],
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    xaxis=dict(showgrid=False, zeroline=False, showline=False, ticks=""),
    yaxis=dict(gridcolor="rgba(128,128,128,0.15)", zeroline=False, showline=False, ticks=""),
    legend=dict(orientation="h", y=-0.18, title_text=""),
    hoverlabel=dict(font_family="Inter, sans-serif"),
    margin=dict(l=8, r=8, t=28, b=8),
))
pio.templates.default = "plotly_white+stm"


def style_chart(fig, height: int = 300):
    """Apply the shared look explicitly (Streamlit's chart theme would otherwise replace the template)."""
    fig.update_layout(template="plotly_white+stm", height=height, font_family="Inter, sans-serif",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(l=8, r=8, t=28, b=8), legend_title_text="")
    fig.update_xaxes(showgrid=False, zeroline=False, showline=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)", zeroline=False, showline=False)
    return fig


def show_chart(fig, height: int = 300):
    st.plotly_chart(style_chart(fig, height), width="stretch", config={"displayModeBar": False})


# ---------------- data helpers (unchanged logic) ----------------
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
        deadline = date.fromisoformat(a["deadline"])
        team = team_progress(subs)
        r = task_risk(probs, mine or subs, deadline, user.get("daily_hours") or 3)
        part_done = False
        if team["complete"]:
            r = {**r, "level": "Done", "score": 0.0, "remaining_h": 0, "progress": 1.0}
        elif r["level"] == "Done":
            # my part is finished but the team's is not: the assignment stays active, at Low risk
            part_done = bool(a["is_group"])
            r = {**r, "level": "Low", "score": 0.0, "progress": 1.0, "remaining_h": 0}
        out.append({**a, "subtasks": subs, "mine": mine, "roles": roles, "my_roles": my_roles,
                    "is_owner": a["user_id"] == user["id"], "risk": r, "team": team, "part_done": part_done,
                    "priority": -0.5 if part_done else priority(r)})
    return sorted(out, key=lambda x: x["priority"], reverse=True)


def team_progress(subs: list[dict]) -> dict:
    """The whole assignment: {'done', 'total', 'left', 'complete'}. Complete = every step is done, or the
    submission step (kind 'submit') is done."""
    done = sum(1 for s in subs if s["status"] == "done")
    submitted = any(s.get("kind") == "submit" and s["status"] == "done" for s in subs)
    return {"done": done, "total": len(subs), "left": len(subs) - done,
            "complete": bool(subs) and (done == len(subs) or submitted)}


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
        st.info("Complete **My profile** (15 quick questions) so the system can predict your deadline risk. "
                "Until then, a neutral risk is assumed.", icon=":material/person:")
