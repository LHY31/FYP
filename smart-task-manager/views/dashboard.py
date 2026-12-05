from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from core import clock, collab, meetings, semester
from core.ui import (icon, due_label, estimated_chip, is_estimated, user_semester, esc, bar, chip, colors, current_user, empty_state, html, load_overview, module_badge, module_code,
                     module_color, module_index, onboarding_nudge, page_header, risk_color, risk_pill, show_chart,
                     start_of)

user = current_user()
c = colors()
today = clock.today()
daily = float(user.get("daily_hours") or 3)
sem = user_semester(user)

items = load_overview(user)
active = [a for a in items if a["risk"]["level"] != "Done"]

# ---------------- header ----------------
hour = clock.now().hour
greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
name = user["username"].replace("_", " ").title()
my_steps = [(a, s) for a in items for s in a["mine"]]
todo = [(a, s) for a, s in my_steps if s["status"] != "done" and a["risk"]["level"] != "Done"]  # submitted = done
due_today = [(a, s) for a, s in todo if s["planned_due"] == today.isoformat()]
late = sorted([(a, s) for a, s in todo if s["planned_due"] < today.isoformat() and a["risk"]["level"] != "Done"],
              key=lambda x: x[1]["planned_due"])

summary = ""
if items:
    summary = (f"You have <b>{len(due_today)} step{'s' if len(due_today) != 1 else ''}</b> planned today "
               f"({sum(s['est_hours'] for _, s in due_today):g} h)")
    summary += (f" and <b style='color:{risk_color('High')}'>{len(late)} late step{'s' if len(late) != 1 else ''}</b>"
                " to catch up on." if late else ". Nothing is late — nice work.")
page_header(f"{greeting}, {esc(name)}", summary,
            action=("New assignment", "views/new_assignment.py", ":material/add:"),
            kicker=f"{today:%A, %d %B}" + (f" · {semester.now_text(today, sem)}" if sem.known else ""))
if not sem.known:      # one line: without a semester start, week-based deadlines can only be estimated
    st.page_link("views/onboarding.py", icon=":material/calendar_month:",
                 label="Add your semester start in My profile to see teaching weeks and get accurate deadlines")

if msg := st.session_state.pop("flash", None):
    st.success(msg, icon=":material/check_circle:")
onboarding_nudge(user)

if not items:
    empty_state("task_alt", "No assignments yet",
                "Add your first assignment — upload the brief and the plan is made for you.",
                ("Add your first assignment", "views/new_assignment.py", ":material/add:"))
    st.stop()

if (late or due_today) and "reminded" not in st.session_state:          # one pop-up per sign-in
    st.session_state["reminded"] = True
    st.toast(f"{len(late)} late step(s), {len(due_today)} due today" if late
             else f"{len(due_today)} step(s) due today", icon=":material/notifications:")

# ---------------- 4 metric cards ----------------
week_start = today - timedelta(days=today.weekday())
week_end = week_start + timedelta(days=6)
in_week = [s for _, s in my_steps if week_start.isoformat() <= s["planned_due"] <= week_end.isoformat()]
week_h = sum(s["est_hours"] for s in in_week)
capacity = daily * 7
done_n = sum(1 for _, s in my_steps if s["status"] == "done")
high = [a for a in active if a["risk"]["level"] == "High"]
next_deadline = min((a["risk"]["days_left"] for a in active), default=None)

m = st.columns(4)
with m[0].container(border=True):
    st.metric("Active assignments", len(active))
    if next_deadline is None:
        nd = "All done"
    elif next_deadline > 1:
        nxt = min(active, key=lambda a: a["deadline"])
        nd = (f"Next: {due_label(nxt, user)}" if sem.known or nxt.get("semester_start")
              else f"Next deadline in {next_deadline} days")
    else:
        nd = "Next deadline " + ("today" if next_deadline == 0 else "tomorrow" if next_deadline == 1 else "has passed")
    html(f"<div class='stm-muted stm-ellipsis'>{nd}</div>")
with m[1].container(border=True):
    st.metric("Steps completed", f"{done_n} / {len(my_steps)}")
    html(bar(done_n / len(my_steps) if my_steps else 0))
with m[2].container(border=True):
    st.metric("Planned this week", f"{week_h:g} h")
    over = week_h - capacity
    html(f"<div class='stm-muted stm-ellipsis'>Capacity {capacity:g} h"
         + (f" · <b style='color:{risk_color('High')}'>{over:g} h over</b>" if over > 0 else " · fits") + "</div>")
with m[3].container(border=True):
    st.metric("High-risk assignments", len(high))
    html(f"<div class='stm-muted stm-ellipsis'>{esc(high[0]['title']) if high else 'None right now'}</div>")

# ---------------- this week strip ----------------
offset = st.session_state.setdefault("week_offset", 0)
ws = week_start + timedelta(weeks=offset)
we = ws + timedelta(days=6)
week_meetings = {}
for m in meetings.meetings_for_user(user, ws, we):
    week_meetings.setdefault(m["start_at"][:10], []).append(m)


def toggle(sid, key):
    """Tick = Done (in group work a member's tick sends the step to the reviewer); untick = back to To do."""
    try:
        final = collab.set_status(sid, "done" if st.session_state[key] else "todo", user)
        if final == "review":
            st.session_state["flash"] = "Sent to the reviewer — it becomes Done when they approve it."
    except ValueError as e:
        st.session_state["flash"] = str(e)


with st.container(border=True):
    h1, h2 = st.columns([3, 1.3], vertical_alignment="center")
    when = "This week" if offset == 0 else "Next week" if offset == 1 else "Last week" if offset == -1 else ""
    span = f"{ws.day}–{we.day} {we:%b}" if ws.month == we.month else f"{ws.day} {ws:%b} – {we.day} {we:%b}"
    if sem.known:              # "Week 9 · 16–22 Nov"
        title, sub = f"{semester.week_text(ws, sem)} · {span}", f"{when + ' · ' if when else ''}tick a step to mark it done"
    else:
        title, sub = when or "Week", f"{ws:%d %b} – {we:%d %b %Y} · tick a step to mark it done"
    h1.markdown(f"<div class='stm-section' style='margin:0'>{title}</div><div class='stm-muted'>{sub}</div>",
                unsafe_allow_html=True)
    # a horizontal container keeps ‹ Today › on one row, also at phone width
    with h2.container(horizontal=True, horizontal_alignment="right", gap="small"):
        if st.button("", icon=":material/chevron_left:", key="wk_prev", help="Previous week"):
            st.session_state["week_offset"] -= 1
            st.rerun()
        if st.button("Today", key="wk_today", disabled=offset == 0):
            st.session_state["week_offset"] = 0
            st.rerun()
        if st.button("", icon=":material/chevron_right:", key="wk_next", help="Next week"):
            st.session_state["week_offset"] += 1
            st.rerun()

    by_day = {}
    for a, s in my_steps:
        by_day.setdefault(s["planned_due"], []).append((a, s))
    cols = st.columns(7, gap="small")
    for i, col in enumerate(cols):
        d = ws + timedelta(days=i)
        steps = sorted(by_day.get(d.isoformat(), []), key=lambda x: x[1]["status"] == "done")
        hours = sum(s["est_hours"] for _, s in steps if s["status"] != "done")
        is_today = d == today
        with col.container(border=True, key=f"day-{'today-' if is_today else ''}{d.isoformat()}"):
            label_color = c["primary"] if is_today else c["muted"]
            day_label = "TODAY" if is_today else d.strftime("%a").upper()
            html(f"<div class='stm-dayhead'><span style='color:{label_color}'>{day_label}</span>"
                 f"<span>{hours:g} h</span></div>"
                 f"<div style='font-size:1.25rem;font-weight:700;line-height:1.2'>{d.day}</div>")
            if hours > daily:
                html(chip(f"Busy · {hours - daily:g} h over", risk_color("Medium"), size="0.64rem"))
            for m in week_meetings.get(d.isoformat(), []):        # group meetings of this day
                tentative = m["status"] == "tentative"            # tentative = dashed, confirmed = solid
                html(f"<div title='{esc(m['assignment_title'])} · {'tentative' if tentative else 'confirmed'}' "
                     f"style='font-size:0.72rem;line-height:1.3;border:1px {'dashed' if tentative else 'solid'} "
                     f"{c['primary']};border-left-width:3px;padding:3px 6px;margin:2px 0;border-radius:4px;"
                     f"background:{c['primary']}{'08' if tentative else '14'}'>{icon('groups', c['primary'], '1em')} "
                     f"<b>{m['start_at'][11:16]}</b> {esc(m['title'])}{' (tentative)' if tentative else ''}</div>")
            for a, s in steps:
                done = s["status"] == "done"
                with st.container(key=f"mod{module_index(a['module'])}-{s['id']}"):
                    tag = {"review": " · in review", "blocked": " · blocked", "in_progress": " · started"}
                    html(f"<div title='{esc(a['title'])}' style='font-size:0.66rem;font-weight:700;"
                         f"color:{module_color(a['module'])}'>"
                         f"{esc(module_code(a['module']) or a['title'][:10])} · {s['est_hours']:g} h"
                         f"{tag.get(s['status'], '')}</div>")
                    key = f"wk_{s['id']}"
                    st.checkbox(f"~~{s['title']}~~" if done else s["title"], value=done, key=key,
                                on_change=toggle, args=(s["id"], key))

# ---------------- needs attention + upcoming deadlines ----------------
left, right = st.columns(2, gap="medium")
with left.container(border=True):
    section_right = chip(f"{len(late)} late", risk_color("High")) if late else ""
    html(f"<div class='stm-section'><span>Needs attention</span>{section_right}</div>")
    if not late:
        html("<div class='stm-muted' style='padding:10px 0'>Nothing is late — you're on track.</div>")
    rows = ""
    for a, s in late[:6]:
        days = (today - date.fromisoformat(s["planned_due"])).days
        rows += (f"<div class='stm-row'><div style='display:flex;gap:10px;align-items:flex-start'>"
                 f"<div style='min-width:52px'>{module_badge(a['module'])}</div>"
                 f"<div><div style='font-weight:600;font-size:0.88rem'>{esc(s['title'])}</div>"
                 f"<div class='stm-muted' style='font-size:0.75rem'>{esc(a['title'])} · {s['est_hours']:g} h</div></div></div>"
                 f"<div style='color:{risk_color('High')};font-size:0.75rem;font-weight:600;white-space:nowrap'>"
                 f"{days} day{'s' if days != 1 else ''} late</div></div>")
    if rows:
        html(rows)
    if len(late) > 6:
        html(f"<div class='stm-muted'>+ {len(late) - 6} more</div>")
    st.page_link("views/my_tasks.py", label="Open My tasks", icon=":material/arrow_forward:")

with right.container(border=True):
    html("<div class='stm-section'><span>Upcoming deadlines</span></div>")
    rows = ""
    for a in sorted(active, key=lambda x: x["deadline"])[:5]:
        r = a["risk"]
        rows += (f"<div class='stm-row' style='display:block'>"
                 f"<div style='display:flex;justify-content:space-between;align-items:center;gap:8px'>"
                 f"<div style='display:flex;gap:8px;align-items:center;min-width:0'>{module_badge(a['module'])}"
                 f"<span style='font-weight:600;font-size:0.88rem;overflow:hidden;text-overflow:ellipsis;"
                 f"white-space:nowrap'>{esc(a['title'])}</span></div>{risk_pill(r['level'])}</div>"
                 f"<div style='display:flex;gap:12px;align-items:center;margin-top:7px'>"
                 f"<div style='flex:1'>{bar(r['progress'])}</div>"
                 f"<div class='stm-muted' style='font-size:0.75rem;white-space:nowrap'>{r['progress']:.0%} · "
                 f"{due_label(a, user)}{' ' + estimated_chip() if is_estimated(a) else ''}</div></div></div>")
    html(rows or "<div class='stm-muted'>No upcoming deadlines.</div>")

# ---------------- charts (kept from the earlier dashboard) ----------------
with st.expander("Charts — risk overview, deadline timeline and progress", icon=":material/insights:"):
    if active:
        cl, cr = st.columns([2, 3], gap="large")
        with cl:
            st.markdown("**Risk overview**")
            counts = pd.Series([a["risk"]["level"] for a in active]).value_counts().reindex(
                ["High", "Medium", "Low"], fill_value=0)
            fig = px.bar(x=counts.index, y=counts.values, color=counts.index,
                         color_discrete_map={k: risk_color(k) for k in counts.index},
                         labels={"x": "", "y": "Assignments"})
            fig.update_layout(showlegend=False)
            fig.update_yaxes(dtick=1)
            show_chart(fig, 260)
        with cr:
            st.markdown("**Progress by assignment**")
            prog = pd.DataFrame([{"Assignment": a["title"], "Done": a["risk"]["progress"] * 100,
                                  "Deadline": a["deadline"]} for a in items]).sort_values("Deadline")
            fig = px.bar(prog, x="Done", y="Assignment", orientation="h", range_x=[0, 100], color="Assignment",
                         color_discrete_map={a["title"]: module_color(a["module"]) for a in items},
                         labels={"Done": "% of hours completed", "Assignment": ""})
            fig.update_layout(showlegend=False)
            fig.update_yaxes(autorange="reversed")
            show_chart(fig, 60 + 36 * len(prog))
        st.markdown("**Deadline timeline**")
        tl = pd.DataFrame([{"Assignment": a["title"], "Start": start_of(a), "Deadline": date.fromisoformat(a["deadline"]),
                            "Risk": a["risk"]["level"], "Progress": f"{a['risk']['progress']:.0%}"} for a in active])
        tl.loc[tl["Start"] >= tl["Deadline"], "Start"] = tl["Deadline"] - timedelta(days=1)
        fig = px.timeline(tl, x_start="Start", x_end="Deadline", y="Assignment", color="Risk",
                          color_discrete_map={k: risk_color(k) for k in ("High", "Medium", "Low")},
                          hover_data=["Progress"])
        fig.add_vline(x=pd.Timestamp(today).timestamp() * 1000, line_dash="dash", line_color=c["primary"])
        fig.add_annotation(x=pd.Timestamp(today), y=1, yref="paper", yanchor="bottom", text="<b>Today</b>",
                           showarrow=False, font=dict(color=c["primary"], size=12))
        fig.update_yaxes(autorange="reversed", title="")
        show_chart(fig, 90 + 42 * len(tl))
    else:
        st.caption("All assignments are complete.")
