from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core import db
from core.llm import analyse_guideline, decompose, extract_pdf_text, llm_available
from core.scheduler import schedule
from core.templates import TEMPLATES, assign_roles, build_from_template, match_template, suggest_roles
from core.ui import current_user

user = current_user()
st.title("➕ New Assignment")
st.write("Upload the assignment guideline and the form fills itself in — or just type a title and a deadline. "
         "The system splits the work into steps with mini-deadlines, and for group work shares the jobs out.")

DEADLINE_PRESETS = {"1 week": 7, "2 weeks": 14, "3 weeks": 21, "1 month": 30}
st.session_state.setdefault("na_deadline", date.today() + timedelta(days=14))


def apply_preset():
    choice = st.session_state.get("na_preset")
    if choice:
        st.session_state["na_deadline"] = max(st.session_state["na_start"], date.today()) + \
            timedelta(days=DEADLINE_PRESETS[choice])


# ---------------- 0. guideline PDF -> fill in the form ----------------
guideline = st.file_uploader("📄 Assignment guideline (PDF, optional)", type=["pdf"], key="na_pdf_upload",
                             help="The system reads it, fills in the form below and plans the steps from "
                                  "its real requirements.")
if guideline is None:
    st.session_state.pop("na_pdf", None)
elif st.session_state.get("na_pdf", {}).get("id") != guideline.file_id:
    try:
        pdf_text = extract_pdf_text(guideline)
    except ValueError as e:
        st.error(f"{e}. Please type the details in the form instead.")
        pdf_text = None
    if pdf_text:
        with st.spinner("Reading the guideline…"):
            facts, how = analyse_guideline(pdf_text, guideline.name)
        st.session_state["na_pdf"] = {"id": guideline.file_id, "name": guideline.name, "text": pdf_text,
                                      "facts": facts, "how": how}
        # pre-fill the form (the widgets below pick these values up)
        if facts["title"]:
            st.session_state["na_title"] = facts["title"]
        if facts["module"]:
            st.session_state["na_module"] = facts["module"]
        if facts["summary"]:
            st.session_state["na_desc"] = facts["summary"]
        if facts["total_hours"]:
            st.session_state["na_hours"] = int(min(max(round(facts["total_hours"] / 5) * 5, 0), 300))
        st.session_state["na_group"] = bool(facts["is_group"])
        try:
            d = date.fromisoformat(facts["deadline"])
            if d > max(st.session_state.get("na_start", date.today()), date.today()):
                st.session_state["na_deadline"] = d
        except ValueError:
            pass

pdf = st.session_state.get("na_pdf")
if pdf:
    f = pdf["facts"]
    found = [x for x in [f"title **{f['title']}**" if f["title"] else "",
                         f"module **{f['module']}**" if f["module"] else "",
                         f"deadline **{date.fromisoformat(f['deadline']):%d %b %Y}**" if f["deadline"] else "",
                         ("**group** work" + (f" ({f['group_size']} per group)" if f["group_size"] else ""))
                         if f["is_group"] else "**individual** work",
                         f"about **{f['total_hours']:g} h**" if f["total_hours"] else ""] if x]
    st.success(f"Read **{pdf['name']}** ({'AI' if pdf['how'] == 'llm' else 'pattern matching'}): "
               + ", ".join(found) + ". Check the form below and change anything that is wrong.", icon="📄")
    if not f["deadline"]:
        st.caption("⚠️ No deadline found in the guideline — please set it below.")

# ---------------- 1. the basics ----------------
title = st.text_input("Assignment title *", placeholder="e.g. Mobile app group project", key="na_title")
c1, c2, c3 = st.columns([1, 1, 2])
start_date = c1.date_input("Assignment date (start)", value=date.today(), key="na_start",
                           help="The day you get the assignment / start working on it.")
deadline = c2.date_input("Deadline *", min_value=date.today(), key="na_deadline")
c3.pills("Quick deadline", list(DEADLINE_PRESETS), key="na_preset", on_change=apply_preset,
         help="Sets the deadline counted from the assignment date.")
description = st.text_area("Description (optional — filled in from the guideline, helps the plan fit better)",
                           height=120, key="na_desc",
                           placeholder="e.g. 'Build a library system with a database and web front end.'")

# ---------------- 2. group work (only when switched on) ----------------
is_group = st.toggle("👥 Group assignment", key="na_group")
role_rows = []
detected = match_template(f"{title} {description}")
if is_group:
    with st.container(border=True):
        teammates = st.multiselect(
            "Teammates (their usernames)", db.past_teammates(user["id"]), key="na_members",
            accept_new_options=True, placeholder="Pick or type a username, then press Enter",
            help="They will see this assignment on their own dashboard after you save it.")
        people = [user["username"]] + [m.strip().lower() for m in teammates
                                       if m.strip() and m.strip().lower() != user["username"]]
        size = (pdf["facts"]["group_size"] if pdf else 0) or 0
        n = max(len(people), size, 2)
        pdf_roles = pdf["facts"]["roles"] if pdf else []
        suggested = (pdf_roles + suggest_roles(detected, n)[len(pdf_roles):])[:n] if pdf_roles \
            else suggest_roles(detected, n)
        if size and len(people) < size:
            st.caption(f"The guideline says groups of **{size}** — add {size - len(people)} more teammate(s).")
        st.caption(f"Roles suggested {'from the guideline' if pdf_roles else f'for a **{detected.lower()}**'} — "
                   "click a cell to rename a role or change who does it. Add a row for an extra role.")
        team = st.data_editor(
            pd.DataFrame({"role": suggested,
                          "member": people + [""] * (len(suggested) - len(people))}),
            column_config={"role": st.column_config.TextColumn("Role", required=True),
                           "member": st.column_config.TextColumn("Who (username)")},
            num_rows="dynamic", hide_index=True, use_container_width=True,
            key=f"na_team_{'_'.join(people)}_{detected}_{n}_{len(pdf_roles)}")
        for r in team.to_dict("records"):
            name = str(r.get("role") or "").strip()
            if name and name.lower() not in {x["name"].lower() for x in role_rows}:
                member = r.get("member")
                role_rows.append({"name": name, "member": member.strip().lower() if isinstance(member, str) else ""})

# ---------------- 3. optional extras ----------------
with st.expander("More options (module, hours, AI or template)"):
    o1, o2 = st.columns(2)
    module = o1.text_input("Module", placeholder="e.g. DMTA", key="na_module")
    hours = o2.number_input("Expected total hours (0 = let the system estimate)", 0, 300, step=5, key="na_hours")
    method_opts = ["AI breakdown (recommended)", "Use a template"]
    method = st.radio("How should the plan be created?", method_opts, horizontal=True,
                      index=0 if llm_available() else 1)
    AUTO = "Auto — pick from my title / description"
    tmpl = st.selectbox("Template (only used for 'Use a template')", [AUTO] + list(TEMPLATES.keys()))

b1, b2 = st.columns(2)
quick = b1.button("⚡ Create & save", type="primary", use_container_width=True,
                  help="Builds the plan and saves it straight away. You can still edit it later in My Tasks.")
preview_btn = b2.button("👀 Preview first", use_container_width=True, help="Check and edit the steps before saving.")


def build_draft():
    """Validate the inputs and build the plan. Returns the draft dict, or None after showing an error."""
    global title
    pdf_text = pdf["text"] if pdf else None
    if pdf and not title.strip():
        title = pdf["name"].rsplit(".", 1)[0].replace("_", " ")
    if not title.strip():
        st.error("Please give the assignment a title.")
        return None
    if start_date >= deadline:
        st.error("The assignment date must be before the deadline.")
        return None
    roles = [r["name"] for r in role_rows]
    with st.spinner("Breaking your assignment into steps…"):
        if method.startswith("AI"):
            subs, source, err = decompose(title, description or title, deadline.isoformat(), roles or None,
                                          hours or None, pdf_text)
            used = detected
        else:
            used = detected if tmpl == AUTO else tmpl
            subs = assign_roles(build_from_template(used, hours or None), roles)
            source, err = "template", None
    saved_desc = description.strip()
    if pdf_text:
        saved_desc = (saved_desc + "\n\n" if saved_desc else "") + f"[Guideline PDF: {pdf['name']}]"
    return {"title": title.strip(), "module": module.strip(), "deadline": deadline,
            "start": max(start_date, date.today()), "start_date": start_date, "role_rows": role_rows,
            "description": saved_desc, "is_group": is_group, "roles": roles,
            "subtasks": subs, "source": source, "error": err, "template": used}


def reset_inputs():
    for k in [k for k in st.session_state if k.startswith(("na_", "reuse_"))]:
        del st.session_state[k]


if quick:
    d = build_draft()
    if d:
        planned = schedule(d["subtasks"], d["deadline"], start=d["start"])
        db.create_assignment(user["id"], d["title"], d["description"], d["module"], d["deadline"], d["is_group"],
                             d["source"], planned, d["role_rows"], start_date=d["start_date"])
        shared = [r["member"] for r in d["role_rows"] if r["member"] and r["member"] != user["username"]]
        st.session_state["flash"] = (f"Saved '{d['title']}' with {len(planned)} steps"
                                     + (f", shared with {', '.join(shared)}" if shared else "")
                                     + (" (template used — AI was unavailable)" if d["error"] and
                                        method.startswith("AI") else "") + ".")
        st.session_state.pop("draft", None)
        reset_inputs()
        st.switch_page("views/my_tasks.py")
if preview_btn:
    d = build_draft()
    if d:
        st.session_state["draft"] = d

draft = st.session_state.get("draft")
if draft:
    st.divider()
    st.subheader(f"Review the plan — {draft['title']}")
    if draft["source"] == "reused":
        st.info(f"Plan copied from your previous assignment **{draft['reused_from']}**. Set the new title and "
                "dates, and change any step or hours that are different this time.", icon="♻️")
        r1, r2, r3 = st.columns([2, 1, 1])
        draft["title"] = r1.text_input("New title", draft["title"], key="reuse_title").strip() or draft["title"]
        new_start = r2.date_input("Assignment date", draft["start_date"], key="reuse_start")
        new_deadline = r3.date_input("Deadline", draft["deadline"], min_value=date.today(), key="reuse_deadline")
        if new_start >= new_deadline:
            st.error("The assignment date must be before the deadline.")
        else:
            draft.update(start_date=new_start, start=max(new_start, date.today()), deadline=new_deadline)
    elif draft["source"] == "llm":
        st.success("Plan generated by AI. Check it and edit anything that doesn't fit.", icon="🤖")
    elif draft["error"]:
        st.warning(f"AI breakdown was unavailable, so the **{draft['template']}** template was used instead. "
                   f"You can still edit every step.  \n_Reason: {draft['error']}_", icon="🧩")
    else:
        st.info(f"Plan created from the **{draft['template']}** template.", icon="🧩")

    cols = ["title", "description", "est_hours"] + (["role"] if draft["roles"] else [])
    df = pd.DataFrame(draft["subtasks"])[cols]
    config = {
        "title": st.column_config.TextColumn("Step", required=True, width="medium"),
        "description": st.column_config.TextColumn("What 'done' looks like", width="large"),
        "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True),
    }
    if draft["roles"]:
        config["role"] = st.column_config.SelectboxColumn("Role", options=draft["roles"], required=True)
    if draft["role_rows"]:
        members = [r["member"] for r in draft["role_rows"] if r["member"]]
        unknown = sorted(set(members) - db.existing_usernames(members))
        st.markdown("**Team:** " + " · ".join(f"{r['name']} → {('👤 ' + r['member']) if r['member'] else '_no member_'}"
                                              for r in draft["role_rows"]))
        if unknown:
            st.caption(f"ℹ️ {', '.join(unknown)} {'has' if len(unknown) == 1 else 'have'} not signed in yet. "
                       "They will see this assignment once they sign in with that username.")
    edited = st.data_editor(df, column_config=config, num_rows="dynamic", use_container_width=True,
                            hide_index=True, key="editor")
    edited = edited.dropna(subset=["title", "est_hours"])
    edited = edited[edited["title"].astype(str).str.strip() != ""]

    if edited.empty:
        st.error("Add at least one step.")
    else:
        planned = schedule(edited.to_dict("records"), draft["deadline"], start=draft["start"])
        preview = pd.DataFrame(planned)
        preview["planned_due"] = pd.to_datetime(preview["planned_due"]).dt.strftime("%a %d %b")
        total = edited["est_hours"].sum()
        days = (draft["deadline"] - draft["start"]).days
        m1, m2, m3 = st.columns(3)
        m1.metric("Steps", len(edited))
        m2.metric("Total hours", f"{total:g}")
        m3.metric("Working days", days, help=f"From {draft['start']:%d %b} to the deadline")
        if days > 0 and total / days > (user.get("daily_hours") or 3):
            st.warning(f"This needs about {total / days:.1f} h/day, more than your usual "
                       f"{user.get('daily_hours') or 3:g} h/day of study. Start soon or reduce the scope.")
        st.markdown("**Suggested schedule** (a buffer is kept before the real deadline)")
        show = ["planned_due", "title", "est_hours"] + (["role"] if draft["roles"] else [])
        st.dataframe(preview[show].rename(columns={"planned_due": "Finish by", "title": "Step",
                                                   "est_hours": "Hours", "role": "Role"}),
                     hide_index=True, use_container_width=True)

        b1, b2 = st.columns([1, 1])
        if b1.button("💾 Save assignment", type="primary", use_container_width=True):
            db.create_assignment(user["id"], draft["title"], draft["description"], draft["module"],
                                 draft["deadline"], draft["is_group"], draft["source"], planned,
                                 draft["role_rows"], start_date=draft["start_date"])
            del st.session_state["draft"]
            reset_inputs()
            st.session_state["flash"] = f"Saved '{draft['title']}' with {len(planned)} steps."
            st.switch_page("views/my_tasks.py")
        if b2.button("Discard", use_container_width=True):
            del st.session_state["draft"]
            for k in [k for k in st.session_state if k.startswith("reuse_")]:
                del st.session_state[k]
            st.rerun()
