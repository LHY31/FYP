
import plotly.express as px
import streamlit as st

from core import clock, db, semester
from core.ui import (user_semester, esc, chip, colors, current_user, empty_state, html, icon, load_overview, module_badge, module_color,
                     page_header, risk_color, show_chart)
from core.workload import find_peaks, suggestions, week_start, weekly_load

user = current_user()
c = colors()
page_header("Workload", "All your assignments together — find weeks with more work than you can handle, "
                        "and start lighter work earlier.")

items = [a for a in load_overview(user) if a["risk"]["level"] != "Done"]
sem = user_semester(user)


def week_axis(d) -> str:
    """Chart label: 'W9 · 16 Nov' with a semester, else '16 Nov'."""
    w = semester.week_of(d, sem)
    return f"W{w} · {d:%d %b}" if w is not None and 1 <= w <= sem.weeks else f"{d:%d %b}"


def week_name(d) -> str:
    wk = semester.week_text(d, sem)
    return f"{wk} ({d:%d %b})" if wk else f"Week of {d:%d %b}"
if not items:
    empty_state("balance", "Nothing to balance yet",
                "The balancer needs at least one unfinished assignment.",
                ("Add an assignment", "views/new_assignment.py", ":material/add:"))
    st.stop()

with st.container(border=True):
    s1, s2 = st.columns([3, 1.4], vertical_alignment="bottom")
    daily = s1.slider("How many hours can you study per day?", 1.0, 10.0, float(user.get("daily_hours") or 3), 0.5,
                      format="%.1f h/day", help="Taken from your profile; adjust it to test different scenarios.")
    capacity = daily * 7
    if daily != float(user.get("daily_hours") or 3):
        if s2.button(f"Save {daily:g} h/day", icon=":material/save:", width="stretch",
                     help="Save as your usual study time. Also used for task risk and the plan warnings."):
            db.set_daily_hours(user["id"], daily)
            st.rerun()

load = weekly_load(items, {a["id"]: a["mine"] for a in items})  # group work: only my steps
peaks = find_peaks(load, capacity)

with st.container(border=True):
    html(f"<div class='stm-section'><span>Planned hours per week</span>"
         f"<span class='stm-muted'>capacity {capacity:g} h / week</span></div>")
    by = load.groupby(["week", "assignment"], as_index=False)["hours"].sum()
    by["Week"] = by["week"].map(week_axis)
    fig = px.bar(by, x="Week", y="hours", color="assignment",
                 color_discrete_map={a["title"]: module_color(a["module"]) for a in items},
                 labels={"hours": "Planned hours", "assignment": "Assignment"})
    fig.add_hline(y=capacity, line_dash="dash", line_color=c["muted"],
                  annotation_text=f"your capacity: {capacity:g} h/week", annotation_position="top left")
    for _, p in peaks[peaks["deadlines"] > 0].iterrows():
        fig.add_annotation(x=week_axis(p["week"]), y=p["hours"], text=f"{p['deadlines']} deadline(s)",
                           showarrow=False, yshift=12, font=dict(size=11))
    show_chart(fig, 400)

over = peaks[peaks["over"] > 0]
if over.empty:
    st.success(f"No overloaded weeks — every week fits within {capacity:g} hours.", icon=":material/check_circle:")
    st.stop()

with st.container(border=True):
    html(f"<div class='stm-section'><span>{icon('warning', risk_color('High'))} Overloaded weeks</span>"
         f"{chip(str(len(over)), risk_color('High'))}</div>")
    rows = ""
    for _, p in over.iterrows():
        rows += (f"<div class='stm-row'><span><b>{week_name(p['week'])}</b> · {p['hours']:g} h planned"
                 + (f" · {p['deadlines']} deadline(s)" if p["deadlines"] else "") + "</span>"
                 f"<span style='color:{risk_color('High')};font-weight:600;white-space:nowrap'>{p['over']:g} h over"
                 f"</span></div>")
    html(rows)
    if (over["week"] == week_start(clock.today())).any():
        st.caption(":material/info: This week includes steps that are already late, so it can't be fixed by moving "
                   "work earlier — tackle the late steps first (see My tasks).")

moves = suggestions(load, capacity)
with st.container(border=True):
    html("<div class='stm-section'><span>Suggestions</span></div>")
    if not moves:
        st.warning("There is no free time in earlier weeks to move work into. Options: start right away, increase "
                   "your daily study time, or ask for help / reduce the scope of the lightest assignment.",
                   icon=":material/lightbulb:")
        st.stop()
    st.caption("The lightest assignment in each overloaded week is brought forward into the latest earlier week "
               "that still has spare time.")
    module_of = {a["title"]: a["module"] for a in items}
    for i, m in enumerate(moves):
        c1, c2 = st.columns([6, 1], vertical_alignment="center")
        c1.markdown(f"{module_badge(module_of.get(m['assignment']))} <b>Start “{esc(m['subtask'])}” earlier</b> "
                    f"<span class='stm-muted'>· {esc(m['assignment'])}, {m['hours']:g} h</span><br>"
                    f"<span style='font-size:0.85rem'>Finish by <b>{m['to_date']:%a %d %b}</b> instead of the week of "
                    f"{m['from_week']:%d %b}.</span> <span class='stm-muted'>{m['reason']}</span>",
                    unsafe_allow_html=True)
        if c2.button("Apply", icon=":material/check:", key=f"mv_{i}", width="stretch"):
            db.update_subtask_due(m["subtask_id"], m["to_date"])
            st.rerun()
    if st.button("Apply all suggestions", icon=":material/done_all:", type="primary"):
        for m in moves:
            db.update_subtask_due(m["subtask_id"], m["to_date"])
        st.rerun()
