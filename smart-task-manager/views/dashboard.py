from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from core.ui import RISK_COLORS, current_user, days_text, load_overview, onboarding_nudge, start_of

user = current_user()
st.title("📊 Dashboard")
st.caption(f"Hello {user['username']} — here is where you stand today, {date.today():%A %d %B}.")
if msg := st.session_state.pop("flash", None):
    st.success(msg)
onboarding_nudge(user)

items = load_overview(user)
active = [a for a in items if a["risk"]["level"] != "Done"]
if not items:
    st.info("Nothing here yet. Start by adding your first assignment.")
    if st.button("➕ Add an assignment", type="primary"):
        st.switch_page("views/new_assignment.py")
    st.stop()

all_subs = [s for a in items for s in a["mine"]]  # only my steps in group work
done = sum(1 for s in all_subs if s["status"] == "done")
week_end = date.today() + timedelta(days=7)
due_week = [s for s in all_subs if s["status"] != "done" and date.fromisoformat(s["planned_due"]) <= week_end]
high = [a for a in active if a["risk"]["level"] == "High"]

m1, m2, m3, m4 = st.columns(4)
m1.metric("Active assignments", len(active))
m2.metric("Steps completed", f"{done}/{len(all_subs)}")
m3.metric("Steps due in 7 days", len(due_week), help="Unfinished steps whose mini-deadline is within 7 days")
m3.caption(f"≈ {sum(s['est_hours'] for s in due_week):g} h of work")
m4.metric("High-risk assignments", len(high))

# ---- Reminders: what needs attention today ----
today = date.today()
title_of = {s["id"]: a["title"] for a in active for s in a["mine"]}
todo_steps = [s for a in active for s in a["mine"] if s["status"] != "done"]
overdue = sorted((s for s in todo_steps if date.fromisoformat(s["planned_due"]) < today), key=lambda s: s["planned_due"])
soon = sorted((s for s in todo_steps if 0 <= (date.fromisoformat(s["planned_due"]) - today).days <= 1),
              key=lambda s: s["planned_due"])
if overdue or soon:
    st.write("")
    with st.container(border=True):
        st.markdown("#### 🔔 Needs your attention")
        for s in overdue[:5]:
            late = (today - date.fromisoformat(s["planned_due"])).days
            st.markdown(f"<span style='color:{RISK_COLORS['High']}'>⚠️ Late by {late} day{'s' if late > 1 else ''}</span>"
                        f" — **{s['title']}** ({title_of[s['id']]}, {s['est_hours']:g} h)", unsafe_allow_html=True)
        for s in soon[:5]:
            when = "today" if s["planned_due"] == today.isoformat() else "tomorrow"
            st.markdown(f"🕒 Due {when} — **{s['title']}** ({title_of[s['id']]}, {s['est_hours']:g} h)")
        if len(overdue) > 5 or len(soon) > 5:
            st.caption("More in My Tasks.")
    if "reminded" not in st.session_state:          # one pop-up per sign-in
        st.session_state["reminded"] = True
        st.toast(f"{len(overdue)} late step(s), {len(soon)} due today/tomorrow" if overdue
                 else f"{len(soon)} step(s) due today or tomorrow", icon="🔔")

st.write("")
left, right = st.columns([3, 2], gap="large")

with left:
    st.subheader("Focus now")
    if not active:
        st.success("All assignments are complete. 🎉")
    for a in active[:3]:
        r = a["risk"]
        nxt = next((s for s in a["mine"] if s["status"] != "done"), None)
        c = RISK_COLORS[r["level"]]
        st.markdown(f"<div style='border-left:4px solid {c};padding:6px 12px;margin-bottom:10px'>"
                    f"<b>{a['title']}</b>{'' if a['is_owner'] else ' 👥'} — <span style='color:{c}'>{r['level']} risk</span> · {days_text(r['days_left'])}<br>"
                    f"<small>Next step: {nxt['title'] if nxt else '-'} ({nxt['est_hours']:g} h, by "
                    f"{date.fromisoformat(nxt['planned_due']):%d %b})</small></div>", unsafe_allow_html=True)
    if st.button("Open My Tasks →"):
        st.switch_page("views/my_tasks.py")

with right:
    st.subheader("Risk overview")
    counts = pd.Series([a["risk"]["level"] for a in active]).value_counts().reindex(
        ["High", "Medium", "Low"], fill_value=0)
    fig = px.bar(x=counts.index, y=counts.values, color=counts.index, color_discrete_map=RISK_COLORS,
                 labels={"x": "", "y": "Assignments"})
    fig.update_layout(showlegend=False, height=260, margin=dict(l=10, r=10, t=10, b=10))
    fig.update_yaxes(dtick=1)
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Deadline timeline")
rows = []
for a in active:
    rows.append({"Assignment": a["title"], "Start": start_of(a), "Deadline": date.fromisoformat(a["deadline"]),
                 "Risk": a["risk"]["level"], "Progress": f"{a['risk']['progress']:.0%}"})
if rows:
    tl = pd.DataFrame(rows)
    tl.loc[tl["Start"] >= tl["Deadline"], "Start"] = tl["Deadline"] - timedelta(days=1)
    fig = px.timeline(tl, x_start="Start", x_end="Deadline", y="Assignment", color="Risk",
                      color_discrete_map=RISK_COLORS, hover_data=["Progress"])
    fig.add_vline(x=pd.Timestamp(date.today()).timestamp() * 1000, line_dash="dash", line_color="grey")
    fig.add_annotation(x=pd.Timestamp(date.today()), y=1, yref="paper", yanchor="bottom", text="<b>Today</b>",
                       showarrow=False, font=dict(color="#555", size=12), bgcolor="rgba(255,255,255,0.8)")
    fig.update_yaxes(autorange="reversed", title="")
    fig.update_layout(height=80 + 45 * len(tl), margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Progress by assignment")
prog = pd.DataFrame([{"Assignment": a["title"], "Done": a["risk"]["progress"] * 100,
                      "Deadline": a["deadline"]} for a in items]).sort_values("Deadline")
fig = px.bar(prog, x="Done", y="Assignment", orientation="h", range_x=[0, 100],
             labels={"Done": "% of hours completed", "Assignment": ""}, color_discrete_sequence=["#4C72B0"])
fig.update_yaxes(autorange="reversed")
fig.update_layout(height=80 + 40 * len(prog), margin=dict(l=10, r=10, t=10, b=10))
st.plotly_chart(fig, use_container_width=True)
