from datetime import date

import plotly.express as px
import streamlit as st

from core import db
from core.ui import current_user, load_overview
from core.workload import find_peaks, suggestions, week_start, weekly_load

user = current_user()
st.title("⚖️ Workload Balancer")
st.write("Looks at all your assignments together, finds weeks where the planned work is more than you can "
         "handle, and suggests which lighter assignments to start earlier.")

items = [a for a in load_overview(user) if a["risk"]["level"] != "Done"]
if not items:
    st.info("Add some assignments first — the balancer needs at least one unfinished assignment.")
    st.stop()

daily = st.slider("How many hours can you study per day?", 1.0, 10.0, float(user.get("daily_hours") or 3), 0.5, format="%.1f h/day",
                  help="Taken from your profile; adjust it to test different scenarios.")
capacity = daily * 7
if daily != float(user.get("daily_hours") or 3):
    if st.button(f"💾 Save {daily:g} h/day as my usual study time",
                 help="Also used for task risk and the plan warnings."):
        db.set_daily_hours(user["id"], daily)
        st.rerun()

load = weekly_load(items, {a["id"]: a["mine"] for a in items})  # group work: only my steps
peaks = find_peaks(load, capacity)

by = load.groupby(["week", "assignment"], as_index=False)["hours"].sum()
by["Week"] = by["week"].map(lambda d: f"{d:%d %b}")
fig = px.bar(by, x="Week", y="hours", color="assignment", labels={"hours": "Planned hours", "assignment": "Assignment"})
fig.add_hline(y=capacity, line_dash="dash", line_color="#d64545",
              annotation_text=f"your capacity: {capacity:g} h/week", annotation_position="top left")
for _, p in peaks[peaks["deadlines"] > 0].iterrows():
    fig.add_annotation(x=f"{p['week']:%d %b}", y=p["hours"], text=f"📌 {p['deadlines']} deadline(s)",
                       showarrow=False, yshift=12)
fig.update_layout(height=420, margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.2))
st.plotly_chart(fig, use_container_width=True)

over = peaks[peaks["over"] > 0]
if over.empty:
    st.success(f"No overloaded weeks — every week fits within {capacity:g} hours. 👍")
    st.stop()

st.subheader(f"⚠️ {len(over)} overloaded week(s)")
for _, p in over.iterrows():
    st.markdown(f"- Week of **{p['week']:%d %b}**: {p['hours']:g} h planned — **{p['over']:g} h over** your capacity"
                + (f", {p['deadlines']} deadline(s) that week" if p["deadlines"] else ""))

if (over["week"] == week_start(date.today())).any():
    st.caption("ℹ️ This week includes steps that are already late, so it can't be fixed by moving work earlier — "
               "tackle the late steps first (see My Tasks).")

moves = suggestions(load, capacity)
st.subheader("Suggestions")
if not moves:
    st.warning("There is no free time in earlier weeks to move work into. Options: start right away, increase "
               "your daily study time, or ask for help / reduce the scope of the lightest assignment.")
    st.stop()

st.caption("The lightest assignment in each overloaded week is brought forward into the latest earlier week "
           "that still has spare time.")
for i, m in enumerate(moves):
    c1, c2 = st.columns([5, 1])
    c1.markdown(f"**Start '{m['subtask']}'** ({m['assignment']}, {m['hours']:g} h) earlier — finish by "
                f"**{m['to_date']:%a %d %b}** instead of the week of {m['from_week']:%d %b}.  \n"
                f"<small>{m['reason']}</small>", unsafe_allow_html=True)
    if c2.button("Apply", key=f"mv_{i}"):
        db.update_subtask_due(m["subtask_id"], m["to_date"])
        st.rerun()
if st.button("Apply all suggestions", type="primary"):
    for m in moves:
        db.update_subtask_due(m["subtask_id"], m["to_date"])
    st.rerun()
