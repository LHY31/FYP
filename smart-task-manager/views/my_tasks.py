from datetime import date

import pandas as pd
import streamlit as st

from core import db
from core.scheduler import schedule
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


def edit_form(a):
    """Edit title / module / deadline / steps of a saved assignment."""
    roles = [r["name"] for r in db.list_roles(a["id"])]
    with st.form(f"edit_{a['id']}"):
        c1, c2, c3 = st.columns([2, 1, 1])
        title = c1.text_input("Title", a["title"])
        module = c2.text_input("Module", a["module"] or "")
        old_deadline = date.fromisoformat(a["deadline"])
        deadline = c3.date_input("Deadline", old_deadline, min_value=min(old_deadline, date.today()))
        df = pd.DataFrame([{"id": s["id"], "done": s["status"] == "done", "title": s["title"],
                            "description": s.get("description") or "", "est_hours": s["est_hours"],
                            "planned_due": date.fromisoformat(s["planned_due"]), "role": s.get("role")}
                           for s in a["subtasks"]])
        config = {
            "id": None,
            "done": st.column_config.CheckboxColumn("Done", width="small"),
            "title": st.column_config.TextColumn("Step", required=True, width="medium"),
            "description": st.column_config.TextColumn("What 'done' looks like", width="large"),
            "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True),
            "planned_due": st.column_config.DateColumn("Finish by", format="ddd DD MMM"),
            "role": (st.column_config.SelectboxColumn("Role", options=roles) if roles else None),
        }
        edited = st.data_editor(df, column_config=config, num_rows="dynamic", hide_index=True,
                                use_container_width=True, key=f"ed_{a['id']}")
        resched = st.checkbox("Recalculate the mini-deadlines of unfinished steps (recommended if you changed the "
                              "deadline or the hours)", value=True)
        st.caption("Add a step in the empty last row; select a row and press Delete to remove it.")
        b1, b2 = st.columns(2)
        save = b1.form_submit_button("💾 Save changes", type="primary", use_container_width=True)
        cancel = b2.form_submit_button("Cancel", use_container_width=True)

    if cancel:
        st.session_state[f"editing_{a['id']}"] = False
        st.rerun()
    if save:
        edited = edited.dropna(subset=["title", "est_hours"])
        edited = edited[edited["title"].astype(str).str.strip() != ""]
        if not title.strip() or edited.empty:
            st.error("The assignment needs a title and at least one step.")
            return
        def val(r, k, default=None):
            v = r.get(k)
            return default if v is None or (not isinstance(v, (list, dict)) and pd.isna(v)) else v

        rows = []
        for r in edited.to_dict("records"):
            due = val(r, "planned_due")
            rows.append({"id": int(val(r, "id")) if val(r, "id") is not None else None,
                         "title": str(r["title"]).strip(), "description": val(r, "description", ""),
                         "est_hours": float(r["est_hours"]), "role": val(r, "role"),
                         "status": "done" if bool(val(r, "done", False)) else "todo",
                         # new rows without a date default to the deadline
                         "planned_due": pd.Timestamp(due).date() if due is not None else deadline})
        todo = [r for r in rows if r["status"] != "done"]
        if resched and todo:
            for r, p in zip(todo, schedule(todo, deadline)):
                r["planned_due"] = p["planned_due"]
        db.update_assignment(a["id"], title.strip(), module.strip(), deadline, rows)
        st.session_state[f"editing_{a['id']}"] = False
        st.session_state["flash"] = f"Updated '{title.strip()}'."
        st.rerun()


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

        if st.session_state.get(f"editing_{a['id']}"):
            edit_form(a)
            continue

        for s in subs:
            due = date.fromisoformat(s["planned_due"])
            late = s["status"] != "done" and due < today
            label = f"{s['title']}  —  {s['est_hours']:g} h · by {due:%d %b}" + ("  ⚠️ late" if late else "")
            if s.get("role"):
                label += f"  · 👤 {s['role']}"
            st.checkbox(label, value=s["status"] == "done", key=f"chk_{s['id']}",
                        on_change=toggle, args=(s["id"],), help=s.get("description") or None)

        e1, e2, _ = st.columns([1, 1, 3])
        if e1.button("✏️ Edit", key=f"edit_btn_{a['id']}", use_container_width=True):
            st.session_state[f"editing_{a['id']}"] = True
            st.rerun()
        with e2.popover("🗑️ Delete", use_container_width=True):
            st.write("This permanently deletes the assignment and its steps.")
            if st.button("Yes, delete", key=f"del_{a['id']}", type="primary"):
                db.delete_assignment(a["id"])
                st.rerun()
