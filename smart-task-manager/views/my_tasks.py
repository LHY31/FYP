from datetime import date

import streamlit as st

from core import db
from core.ui import badge, current_user, days_text, load_overview, onboarding_nudge

user = current_user()
st.title("✅ My Tasks")
if msg := st.session_state.pop("flash", None):
    st.success(msg)
onboarding_nudge(user)

items = load_overview(user)
if not items:
    st.info("No assignments yet. Add one in **New Assignment**.")
    if st.button("➕ Add an assignment", type="primary"):
        st.switch_page("views/new_assignment.py")
    st.stop()

show_done = st.toggle("Show completed assignments", value=False)
st.caption("Ranked by priority — a mix of predicted deadline risk and how close the deadline is. Tick steps as you finish them.")


def toggle(sid):
    db.set_subtask_status(sid, st.session_state[f"chk_{sid}"])


today = date.today()
rank = 0
for a in items:
    r = a["risk"]
    if r["level"] == "Done" and not show_done:
        continue
    rank += 1
    subs = a["subtasks"]
    done = sum(1 for s in subs if s["status"] == "done")
    header = f"#{rank}  {a['title']}  ·  {days_text(r['days_left'])}  ·  {done}/{len(subs)} steps"
    with st.expander(header, expanded=(rank <= 2)):
        c1, c2 = st.columns([3, 1])
        with c1:
            st.markdown(badge(r["level"]) + (f"&nbsp; <small>{a['module']}</small>" if a["module"] else "")
                        + ("&nbsp; <small>👥 group</small>" if a["is_group"] else ""), unsafe_allow_html=True)
            st.progress(r["progress"], text=f"{r['progress']:.0%} complete · {r['remaining_h']:g} h left")
        with c2:
            st.caption(f"Deadline: {date.fromisoformat(a['deadline']):%a %d %b %Y}")
            if r["level"] != "Done":
                st.caption(f"Priority score: {a['priority']:.2f}")

        if r["level"] in ("High", "Medium"):
            reasons = []
            if r["behind"]:
                reasons.append(f"{r['behind']} step(s) are past their mini-deadline")
            if r["urgency"] >= 0.5:
                reasons.append(f"{r['remaining_h']:g} h of work left vs about "
                               f"{max(r['days_left'], 0) * (user.get('daily_hours') or 3):g} h of study time")
            if r["student"] >= 0.5:
                reasons.append("your study-habit profile suggests a higher risk of delay")
            if reasons:
                st.markdown("**Why:** " + "; ".join(reasons) + ".")

        for s in subs:
            due = date.fromisoformat(s["planned_due"])
            late = s["status"] != "done" and due < today
            label = f"{s['title']}  —  {s['est_hours']:g} h · by {due:%d %b}" + ("  ⚠️ late" if late else "")
            if s.get("role"):
                label += f"  · 👤 {s['role']}"
            st.checkbox(label, value=s["status"] == "done", key=f"chk_{s['id']}",
                        on_change=toggle, args=(s["id"],), help=s.get("description") or None)

        with st.popover("🗑️ Delete assignment"):
            st.write("This permanently deletes the assignment and its steps.")
            if st.button("Yes, delete", key=f"del_{a['id']}", type="primary"):
                db.delete_assignment(a["id"])
                st.rerun()
