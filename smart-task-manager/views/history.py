"""Previous assignments: everything finished, or past its deadline, with how it went."""
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core import clock

from core import turnitin
from core.templates import match_template
from core.ui import esc, due_label, chip, current_user, empty_state, load_overview, module_badge, page_header, risk_color, start_of

user = current_user()
page_header("History", "Your previous assignments — what you finished, whether it was on time, and how long it "
                       "took. Reuse an old plan to start a similar assignment in one click.")

today = clock.today()


def summarise(a: dict) -> dict:
    """Status of one assignment from the user's own steps (their part, for group work)."""
    mine = a["mine"] or a["subtasks"]
    deadline = date.fromisoformat(a["deadline"])
    done = [s for s in mine if s["status"] == "done"]
    # group work is completed only when the whole team is done (same rule as My tasks / Dashboard)
    all_done = a["team"]["complete"] if a["is_group"] else bool(mine) and len(done) == len(mine)
    finished = max((date.fromisoformat(s["completed_at"][:10]) for s in done if s.get("completed_at")), default=None)
    on_time_steps = sum(1 for s in done if s.get("completed_at") and s["completed_at"][:10] <= s["planned_due"])
    if all_done:
        status = "Completed on time" if finished is None or finished <= deadline else "Completed late"
    else:
        status = "Missed (unfinished)"
    return {"status": status, "finished": finished, "deadline": deadline, "done": len(done), "total": len(mine),
            "hours": sum(s["est_hours"] for s in done), "on_time_steps": on_time_steps}


past = []
for a in load_overview(user):
    info = summarise(a)
    if info["status"] != "Missed (unfinished)" or info["deadline"] < today:
        past.append({**a, "info": info})
past.sort(key=lambda a: a["info"]["finished"] or a["info"]["deadline"], reverse=True)

if not past:
    empty_state("history", "No previous assignments yet",
                "Finished assignments, and ones whose deadline has passed, will show up here.",
                ("Open My tasks", "views/my_tasks.py", ":material/checklist:"))
    st.stop()

# ---------------- summary ----------------
completed = [a for a in past if a["info"]["status"].startswith("Completed")]
on_time = [a for a in completed if a["info"]["status"] == "Completed on time"]
steps_done = sum(a["info"]["done"] for a in past)
steps_on_time = sum(a["info"]["on_time_steps"] for a in past)
m1, m2, m3, m4 = (col.container(border=True) for col in st.columns(4))
m1.metric("Completed", f"{len(completed)} / {len(past)}")
m2.metric("Finished on time", f"{len(on_time) / len(completed):.0%}" if completed else "–",
          help="Completed assignments whose last step was ticked on or before the deadline")
m3.metric("Steps on schedule", f"{steps_on_time / steps_done:.0%}" if steps_done else "–",
          help="Steps ticked on or before their mini-deadline")
m4.metric("Hours of work done", f"{sum(a['info']['hours'] for a in past):g} h")

# ---------------- filters ----------------
f1, f2, f3 = st.columns([2, 1, 1])
query = f1.text_input("Search", placeholder="Search by title or description", label_visibility="collapsed")
modules = sorted({a["module"] for a in past if a["module"]})
module = f2.selectbox("Module", ["All modules"] + modules, label_visibility="collapsed")
status = f3.selectbox("Status", ["All", "Completed on time", "Completed late", "Missed (unfinished)"],
                      label_visibility="collapsed")

shown = [a for a in past
         if (not query or query.lower() in f"{a['title']} {a.get('description') or ''}".lower())
         and (module == "All modules" or a["module"] == module)
         and (status == "All" or a["info"]["status"] == status)]
st.caption(f"Showing {len(shown)} of {len(past)} previous assignment(s).")

STATUS_COLOR = {"Completed on time": risk_color("Low"), "Completed late": risk_color("Medium"),
                "Missed (unfinished)": risk_color("High")}
STATUS_ICON = {"Completed on time": ":material/check_circle:", "Completed late": ":material/schedule:",
               "Missed (unfinished)": ":material/cancel:"}


def reuse_steps(a: dict, roles: list[dict]) -> list[dict]:
    steps = [{"title": s["title"], "description": s.get("description") or "", "est_hours": s["est_hours"],
              "phase": s.get("phase"), "kind": s.get("kind"), **({"role": s.get("role")} if roles else {})}
             for s in a["subtasks"]]
    text = a.get("description") or ""
    if turnitin.checkpoint_applies(a["title"], text, match_template(f"{a['title']} {text}")):
        steps = turnitin.add_checkpoint(steps, [r["name"] for r in roles], text, turnitin.target_of(a))
    return steps


def reuse_plan(a: dict):
    """Open New Assignment with this plan copied, dates moved to start today with the same length."""
    length = max((date.fromisoformat(a["deadline"]) - start_of(a)).days, 1)
    roles = a["roles"]
    st.session_state["draft"] = {
        "title": a["title"], "module": a["module"] or "", "description": a.get("description") or "",
        "start": today, "start_date": today, "deadline": today + timedelta(days=length),
        "is_group": bool(a["is_group"]), "role_rows": [{"name": r["name"], "member": r["member"] or ""}
                                                       for r in roles],
        "roles": [r["name"] for r in roles],
        "subtasks": reuse_steps(a, roles),
        "turnitin_target": turnitin.target_of(a),
        "source": "reused", "error": None, "reused_from": a["title"],
        "template": match_template(f"{a['title']} {a.get('description') or ''}")}
    st.switch_page("views/new_assignment.py")


for a in shown:
    info = a["info"]
    c = STATUS_COLOR[info["status"]]
    tii = turnitin.latest(a["id"])
    header = (f"{a['title']}  ·  {info['status'].lower()}  ·  due {due_label(a, user, year=True)}"
              + (f"  ·  Turnitin {tii['similarity']:g}%" if tii else "")
              + (f"  ·  {a['module']}" if a["module"] else ""))
    with st.expander(header, icon=STATUS_ICON[info["status"]]):
        tags = [chip(info["status"], c)]
        if a["module"]:
            tags.append(module_badge(a["module"]))
        if a["is_group"]:
            tags.append("Group" + ("" if a["is_owner"] else f" · shared by {esc(a['owner'])}"))
        st.markdown(" &nbsp;·&nbsp; ".join(tags), unsafe_allow_html=True)

        if tii:
            t_ok = tii["similarity"] <= turnitin.target_of(a)
            st.markdown(chip(f"Turnitin similarity {tii['similarity']:g}% (target {turnitin.target_of(a):g}%)"
                             + (f" · AI-writing {tii['ai_percent']:g}%" if tii.get("ai_percent") is not None else "")
                             + f" · checked {date.fromisoformat(tii['checked_on']):%d %b}",
                             risk_color("Low") if t_ok else risk_color("Medium")), unsafe_allow_html=True)
        k1, k2, k3, k4 = (col.container(border=True) for col in st.columns(4))
        k1.metric("Steps done", f"{info['done']}/{info['total']}")
        k2.metric("Hours done", f"{info['hours']:g} h")
        k3.metric("Started", f"{start_of(a):%d %b}")
        if info["finished"]:
            diff = (info["deadline"] - info["finished"]).days
            k4.metric("Finished", f"{info['finished']:%d %b}")
            # plain coloured note instead of a metric delta (a delta arrow reads like "increase")
            note = (f"{diff} day{'s' if diff != 1 else ''} early" if diff > 0 else "on the deadline" if diff == 0
                    else f"{-diff} day{'s' if diff != -1 else ''} late")
            k4.markdown(f"<span style='color:{risk_color('Low') if diff >= 0 else risk_color('High')};"
                        f"font-size:0.9rem;font-weight:600'>{note}</span>", unsafe_allow_html=True)
        else:
            k4.metric("Finished", "–")

        member_of = {r["name"]: r["member"] for r in a["roles"]}
        rows = []
        for s in a["subtasks"]:
            due = date.fromisoformat(s["planned_due"])
            got = date.fromisoformat(s["completed_at"]) if s.get("completed_at") else None
            row = {"Step": s["title"], "Hours": s["est_hours"], "Planned": f"{due:%d %b}",
                   "Done on": f"{got:%d %b}" if got else "not done",
                   "Result": ("on time" if got <= due else f"{(got - due).days} day(s) late") if got else "not done"}
            if a["roles"]:
                who = member_of.get(s.get("role"))
                row["Role"] = (s.get("role") or "") + (f" ({who})" if who else "")
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        if a.get("description"):
            with st.popover("Description", icon=":material/notes:"):
                st.write(a["description"])

        if st.button("Reuse this plan for a new assignment", icon=":material/replay:", key=f"reuse_{a['id']}",
                     help="Copies the steps, hours and team into New Assignment with new dates. "
                          "You can edit everything before saving."):
            reuse_plan(a)
