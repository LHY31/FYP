"""Shared UI helpers and the app's design system (colours, chips, page header, empty states, charts)."""
import hashlib
import json
from datetime import date

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

from core import db
from core.risk import priority, task_risk

# ---------------- colour system (defined once) ----------------
PRIMARY = {"light": "#4338CA", "dark": "#818CF8"}             # brand: buttons, links, "today", progress

# Risk colours are used ONLY for risk (pills, card accents, late labels).
RISK_COLORS = {"High": "#DC2626", "Medium": "#D97706", "Low": "#16A34A", "Done": "#64748B"}
_RISK_DARK = {"High": "#F87171", "Medium": "#FBBF24", "Low": "#4ADE80", "Done": "#94A3B8"}

# 8 soft module colours (no red / amber / green, so they never look like a risk level).
# Each entry: (light-mode colour, dark-mode colour). A module always gets the same one (hash of its name).
MODULE_PALETTE = [
    ("#4F46E5", "#A5B4FC"),   # indigo
    ("#0891B2", "#67E8F9"),   # cyan
    ("#7C3AED", "#C4B5FD"),   # violet
    ("#DB2777", "#F9A8D4"),   # pink
    ("#475569", "#CBD5E1"),   # slate
    ("#9A5B32", "#E7B48F"),   # brown
    ("#86198F", "#F0ABFC"),   # plum
    ("#2F6690", "#93C5FD"),   # steel blue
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


def module_index(module: str | None) -> int:
    """Stable palette index for a module (md5, so it is the same on every run and for every user)."""
    if not module:
        return len(MODULE_PALETTE) - 1                       # no module -> neutral stone
    return int(hashlib.md5(module.strip().upper().encode()).hexdigest(), 16) % len(MODULE_PALETTE)


def module_color(module: str | None) -> str:
    light, dark = MODULE_PALETTE[module_index(module)]
    return dark if is_dark() else light


def module_code(module: str | None) -> str:
    """Short label for a module badge: the module text if short, else its first word."""
    m = (module or "").strip()
    return m if len(m) <= 8 else m.split()[0][:12]


# ---------------- small HTML pieces ----------------
def chip(text: str, color: str, *, filled: bool = True, size: str = "0.72rem") -> str:
    bg = f"{color}1f" if filled else "transparent"
    return (f"<span class='stm-chip' style='color:{color};background:{bg};border:1px solid {color}33;"
            f"font-size:{size}'>{text}</span>")


def module_badge(module: str | None) -> str:
    return chip(module_code(module), module_color(module)) if module else ""


def risk_pill(level: str) -> str:
    return chip(level if level == "Done" else f"{level} risk", risk_color(level))


def badge(level: str) -> str:                                   # kept for older call sites
    return risk_pill(level)


def neutral_chip(text: str) -> str:
    return chip(text, colors()["muted"])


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
        if right.button(label, icon=ic, type="primary", use_container_width=True, key=f"hdr_{page}"):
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
            if mid.button(label, icon=ic, type="primary", use_container_width=True, key=f"empty_{page}"):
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
    st.plotly_chart(style_chart(fig, height), use_container_width=True, config={"displayModeBar": False})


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
        st.info("Complete **My profile** (15 quick questions) so the system can predict your deadline risk. "
                "Until then, a neutral risk is assumed.", icon=":material/person:")
