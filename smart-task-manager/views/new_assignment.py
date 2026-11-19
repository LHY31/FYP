from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core import db
from core.llm import analyse_guideline, decompose, extract_pdf_text, llm_available
from core.scheduler import schedule
from core.templates import (TEMPLATES, assign_roles, build_from_template, find_marking_components, match_template,
                            plan_from_guideline, suggest_roles)
from core.ui import bar, chip, colors, current_user, html, icon, module_badge, neutral_chip, page_header

user = current_user()
c = colors()
draft = st.session_state.get("draft")
saved = st.session_state.get("saved_info")
step = 3 if saved else 2 if draft else 1


def stepper(current: int):
    parts = []
    for i, label in enumerate(["Details", "Review plan", "Saved"], start=1):
        if i < current or (i == 3 and current == 3):
            dot = (f"<span class='stm-step' style='background:{c['primary']};color:#fff;border-color:{c['primary']}'>"
                   f"{icon('check', size='0.95rem')}</span>")
            txt = c["text"]
        elif i == current:
            dot = f"<span class='stm-step' style='color:{c['primary']};border-color:{c['primary']}'>{i}</span>"
            txt = c["text"]
        else:
            dot, txt = f"<span class='stm-step'>{i}</span>", c["muted"]
        parts.append(f"<span style='display:inline-flex;align-items:center;gap:7px;color:{txt};font-weight:600;"
                     f"font-size:0.85rem'>{dot}{label}</span>")
        if i < 3:
            line = c["primary"] if i < current else c["border"]
            parts.append(f"<span style='flex:0 1 60px;height:2px;background:{line};border-radius:2px'></span>")
    html(f"<div style='display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:4px 0 14px'>{''.join(parts)}</div>")


SUBTITLES = {1: "Upload the guideline or type a title and deadline — the plan is made for you.",
             2: "Check the plan, change anything that doesn't fit, then save.",
             3: "Your assignment is saved."}
page_header("New assignment", SUBTITLES[step])
stepper(step)

if saved:
    with st.container(border=True):
        html(f"<div style='text-align:center;padding:22px 8px 4px'>{icon('task_alt', c['primary'], '2.4rem')}"
             f"<div style='font-weight:700;font-size:1.1rem;margin-top:6px'>Saved “{saved['title']}”</div>"
             f"<div class='stm-muted' style='margin-top:4px'>{saved['detail']}</div></div>")
        _, m1, m2, _ = st.columns([1, 1.2, 1.2, 1])
        if m1.button("Open My tasks", icon=":material/checklist:", type="primary", use_container_width=True):
            st.session_state.pop("saved_info", None)
            st.switch_page("views/my_tasks.py")
        if m2.button("Add another", icon=":material/add:", use_container_width=True):
            st.session_state.pop("saved_info", None)
            st.rerun()
        st.write("")
    st.stop()

DEADLINE_PRESETS = {"1 week": 7, "2 weeks": 14, "3 weeks": 21, "1 month": 30}
st.session_state.setdefault("na_deadline", date.today() + timedelta(days=14))


def apply_preset():
    choice = st.session_state.get("na_preset")
    if choice:
        st.session_state["na_deadline"] = max(st.session_state["na_start"], date.today()) + \
            timedelta(days=DEADLINE_PRESETS[choice])


# Step 1 inputs. During step 2 they stay rendered (so nothing typed is lost) but are hidden with CSS;
# "Back to details" shows them again.
if draft:
    html("<style>.st-key-nadetails {display: none;}</style>")
with st.container(key="nadetails"):
    # ---------------- 0. guideline PDF -> fill in the form ----------------
    with st.container(border=True):
        html(f"<div class='stm-section'><span>{icon('description', colors()['primary'])} Guideline</span></div>")
        guideline = st.file_uploader("Assignment guideline (PDF, optional)", type=["pdf"], key="na_pdf_upload",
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
                       + ", ".join(found) + ". Check the form below and change anything that is wrong.", icon=":material/description:")
            if not f["deadline"]:
                st.caption(":material/warning: No deadline found in the guideline — please set it below.")

    # ---------------- 1. the basics ----------------
    with st.container(border=True):
        html(f"<div class='stm-section'><span>{icon('edit_note', colors()['primary'])} Basics</span></div>")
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
    with st.container(border=True):
        html(f"<div class='stm-section'><span>{icon('group', colors()['primary'])} Group work</span></div>")
        is_group = st.toggle("This is a group assignment", key="na_group",
                                 help="Add teammates and the jobs are shared out between them.")
        role_rows = []
        detected = match_template(f"{title} {description}")
        if is_group:
            with st.container():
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
    with st.expander("More options — module, hours, AI or template", icon=":material/tune:"):
        o1, o2 = st.columns(2)
        module = o1.text_input("Module", placeholder="e.g. DMTA", key="na_module")
        hours = o2.number_input("Expected total hours (0 = let the system estimate)", 0, 300, step=5, key="na_hours")
        method_opts = ["AI breakdown (recommended)", "Use a template"]
        method = st.radio("How should the plan be created?", method_opts, horizontal=True,
                          index=0 if llm_available() else 1)
        AUTO = "Auto — pick from my title / description"
        tmpl = st.selectbox("Template (only used for 'Use a template')", [AUTO] + list(TEMPLATES.keys()))

    b1, b2 = st.columns(2)
    quick = b1.button("Create & save", icon=":material/bolt:", type="primary", use_container_width=True,
                      help="Builds the plan and saves it straight away. You can still edit it later in My tasks.")
    preview_btn = b2.button("Preview plan first", icon=":material/visibility:", use_container_width=True,
                            help="Check and edit the steps before saving.")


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
        elif tmpl == AUTO:                  # a marking scheme in the PDF beats the generic template
            used = detected
            subs, n_components = plan_from_guideline(pdf_text, used, hours or None)
            subs = assign_roles(subs, roles)
            source, err = ("rubric" if n_components else "template"), None
        else:
            used = tmpl
            subs = assign_roles(build_from_template(used, hours or None), roles)
            source, err = "template", None
    saved_desc = description.strip()
    if pdf_text:
        saved_desc = (saved_desc + "\n\n" if saved_desc else "") + f"[Guideline PDF: {pdf['name']}]"
    return {"title": title.strip(), "module": module.strip(), "deadline": deadline,
            "start": max(start_date, date.today()), "start_date": start_date, "role_rows": role_rows,
            "description": saved_desc, "is_group": is_group, "roles": roles,
            "subtasks": subs, "source": source, "error": err, "template": used,
            "components": len(subs) - 2 if source == "rubric" else 0, "pdf_name": pdf["name"] if pdf else None,
            "pdf_facts": pdf["facts"] if pdf else None, "pdf_how": pdf["how"] if pdf else None,
            "marking": find_marking_components(pdf_text) if pdf_text else []}


def saved_detail(d: dict, n_steps: int) -> str:
    shared = [r["member"] for r in d["role_rows"] if r["member"] and r["member"] != user["username"]]
    return (f"{n_steps} steps with mini-deadlines up to {d['deadline']:%d %b}"
            + (f", shared with {', '.join(shared)}" if shared else "")
            + (f" — built from the {d['components']} marking components in your PDF" if d["source"] == "rubric" else "")
            + ".")


def reset_inputs():
    for k in [k for k in st.session_state if k.startswith(("na_", "reuse_"))]:
        del st.session_state[k]


if quick:
    d = build_draft()
    if d:
        planned = schedule(d["subtasks"], d["deadline"], start=d["start"])
        db.create_assignment(user["id"], d["title"], d["description"], d["module"], d["deadline"], d["is_group"],
                             d["source"], planned, d["role_rows"], start_date=d["start_date"])
        st.session_state.pop("draft", None)
        reset_inputs()
        st.session_state["saved_info"] = {"title": d["title"], "detail": saved_detail(d, len(planned))
                                          + (" AI was unavailable, so a rule-based plan was used."
                                             if d["error"] and method.startswith("AI") else "")}
        st.rerun()
if preview_btn:
    d = build_draft()
    if d:
        st.session_state["draft"] = d
        st.rerun()                                  # re-run so the step indicator shows "Review plan"

draft = st.session_state.get("draft")
if draft:
    SOURCE_PILL = {"llm": ("Planned by AI", "auto_awesome"), "rubric": ("From the marking scheme", "fact_check"),
                   "template": ("From a template", "view_list"), "reused": ("Copied from a previous plan", "replay")}
    left, right = st.columns([1, 2.35], gap="medium")

    # ---------- right: the plan ----------
    with right.container(border=True):
        label, ic = SOURCE_PILL.get(draft["source"], SOURCE_PILL["template"])
        html(f"<div class='stm-section'><span>Your plan — {draft['title']}</span>"
             f"{chip(icon(ic, size='0.9em') + ' ' + label, c['primary'])}</div>")
        if draft["source"] == "reused":
            st.caption(f"Copied from **{draft['reused_from']}** — set the new title and dates, and change any step "
                       "that is different this time.")
            r1, r2, r3 = st.columns([2, 1, 1])
            draft["title"] = r1.text_input("New title", draft["title"], key="reuse_title").strip() or draft["title"]
            new_start = r2.date_input("Assignment date", draft["start_date"], key="reuse_start")
            new_deadline = r3.date_input("Deadline", draft["deadline"], min_value=date.today(), key="reuse_deadline")
            if new_start >= new_deadline:
                st.error("The assignment date must be before the deadline.")
            else:
                draft.update(start_date=new_start, start=max(new_start, date.today()), deadline=new_deadline)
        elif draft["source"] == "rubric":
            st.caption(f"One step per marking component found in **{draft['pdf_name']}**, hours shared by marks."
                       + (f" AI was unavailable ({draft['error']}), so the marking scheme was used."
                          if draft["error"] else ""))
        elif draft["source"] == "template":
            st.caption(f"Built from the **{draft['template']}** template."
                       + (f" AI was unavailable ({draft['error']})." if draft["error"] else ""))
        else:
            st.caption("Check the steps and change anything that doesn't fit.")

        metric_slot = st.container()
        cols = ["title", "description", "est_hours"] + (["role"] if draft["roles"] else [])
        df = pd.DataFrame(draft["subtasks"])[cols]
        config = {
            "title": st.column_config.TextColumn("Step", required=True, width="large"),
            "description": st.column_config.TextColumn("What 'done' looks like", width="medium"),
            "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True,
                                                       width="small"),
        }
        if draft["roles"]:
            config["role"] = st.column_config.SelectboxColumn("Who", options=draft["roles"], required=True,
                                                              width="medium")
        edited = st.data_editor(df, column_config=config, num_rows="dynamic", use_container_width=True,
                                hide_index=True, key="editor")
        edited = edited.dropna(subset=["title", "est_hours"])
        edited = edited[edited["title"].astype(str).str.strip() != ""]
        st.caption("Click a cell to change it · add a step in the empty last row · select a row and press Delete "
                   "to remove it.")

        planned = []
        if edited.empty:
            st.error("Add at least one step.")
        else:
            planned = schedule(edited.to_dict("records"), draft["deadline"], start=draft["start"])
            total = float(edited["est_hours"].sum())
            days = max((draft["deadline"] - draft["start"]).days, 1)
            my_roles = {r["name"] for r in draft["role_rows"] if r["member"] == user["username"]}
            mine_h = float(edited[edited["role"].isin(my_roles)]["est_hours"].sum()) if my_roles and "role" in edited \
                else total
            with metric_slot:
                m = st.columns(4)
                for col, (lab, val) in zip(m, [("Steps", len(edited)), ("Total hours", f"{total:g} h"),
                                               ("Days left", days),
                                               ("Your h / day", f"{mine_h / days:.1f} h")]):
                    with col.container(border=True):
                        st.metric(lab, val)
            daily = user.get("daily_hours") or 3
            if mine_h / days > daily:
                st.warning(f"Your part needs about {mine_h / days:.1f} h/day, more than your usual {daily:g} h/day "
                           "of study. Start soon or reduce the scope.", icon=":material/warning:")
            preview = pd.DataFrame(planned)
            preview["planned_due"] = pd.to_datetime(preview["planned_due"]).dt.strftime("%a %d %b")
            show = ["planned_due", "title", "est_hours"] + (["role"] if draft["roles"] else [])
            st.markdown("**Schedule** <span class='stm-muted'>— a buffer is kept before the real deadline</span>",
                        unsafe_allow_html=True)
            st.dataframe(preview[show].rename(columns={"planned_due": "Finish by", "title": "Step",
                                                       "est_hours": "Hours", "role": "Who"}),
                         hide_index=True, use_container_width=True,
                         column_config={"Finish by": st.column_config.TextColumn(width="small"),
                                        "Step": st.column_config.TextColumn(width="large"),
                                        "Hours": st.column_config.NumberColumn(width="small"),
                                        "Who": st.column_config.TextColumn(width="medium")})

        b1, b2 = st.columns(2)
        if b1.button("Back to details", icon=":material/arrow_back:", use_container_width=True):
            del st.session_state["draft"]
            for k in [k for k in st.session_state if k.startswith("reuse_")]:
                del st.session_state[k]
            st.rerun()
        if b2.button("Save assignment", icon=":material/save:", type="primary", use_container_width=True,
                     disabled=not planned):
            db.create_assignment(user["id"], draft["title"], draft["description"], draft["module"],
                                 draft["deadline"], draft["is_group"], draft["source"], planned,
                                 draft["role_rows"], start_date=draft["start_date"])
            del st.session_state["draft"]
            reset_inputs()
            st.session_state["saved_info"] = {"title": draft["title"], "detail": saved_detail(draft, len(planned))}
            st.rerun()

    # ---------- left: what was read + team workload ----------
    with left.container(border=True):
        f = draft.get("pdf_facts")
        if f:
            html(f"<div class='stm-section'><span>Read from your guideline</span></div>"
                 f"<div style='display:flex;gap:8px;align-items:center;padding:8px 10px;border:1px solid {c['border']};"
                 f"border-radius:10px;margin-bottom:8px'>{icon('picture_as_pdf', c['muted'])}"
                 f"<div><div style='font-weight:600;font-size:0.82rem'>{draft['pdf_name']}</div>"
                 f"<div class='stm-muted' style='font-size:0.72rem'>read by "
                 f"{'AI' if draft['pdf_how'] == 'llm' else 'pattern matching'}</div></div></div>")
        else:
            html("<div class='stm-section'><span>Assignment</span></div>")
        kind = ("Group of " + str(len(draft["role_rows"]))) if draft["is_group"] else "Individual"
        facts_rows = [("Title", draft["title"]), ("Module", module_badge(draft["module"]) or "—"),
                      ("Start", f"{draft['start_date']:%a %d %b %Y}"), ("Deadline", f"{draft['deadline']:%a %d %b %Y}"),
                      ("Type", kind)]
        html("".join(f"<div style='display:flex;gap:10px;font-size:0.8rem;padding:3px 0'>"
                     f"<span class='stm-muted' style='min-width:64px'>{k}</span><span style='font-weight:600'>{v}</span></div>"
                     for k, v in facts_rows))
        if draft.get("marking"):
            top = max(x["marks"] for x in draft["marking"])
            html("<div style='font-weight:650;font-size:0.82rem;margin:10px 0 4px'>Marking scheme</div>"
                 + "".join(f"<div style='display:grid;grid-template-columns:1fr 70px 26px;gap:8px;align-items:center;"
                           f"font-size:0.75rem;padding:2px 0'><span class='stm-ellipsis'>{x['name']}</span>"
                           f"{bar(x['marks'] / top)}<span class='stm-muted' style='text-align:right'>{x['marks']:g}</span></div>"
                           for x in draft["marking"]))

    if draft["role_rows"] and planned:
        with left.container(border=True):
            html("<div class='stm-section'><span>Team workload</span></div>")
            hours_by_role = {r["name"]: 0.0 for r in draft["role_rows"]}
            for row in planned:
                if row.get("role") in hours_by_role:
                    hours_by_role[row["role"]] += float(row["est_hours"])
            top = max(hours_by_role.values()) or 1
            rows = ""
            for r in draft["role_rows"]:
                who = "you" if r["member"] == user["username"] else (r["member"] or "unassigned")
                rows += (f"<div style='font-size:0.78rem;margin:7px 0 3px;display:flex;justify-content:space-between'>"
                         f"<span><b>{r['name']}</b> <span class='stm-muted'>· {who}</span></span>"
                         f"<span style='font-weight:600'>{hours_by_role[r['name']]:g} h</span></div>"
                         + bar(hours_by_role[r["name"]] / top))
            vals = list(hours_by_role.values())
            avg = sum(vals) / len(vals)
            balanced = avg == 0 or (max(vals) - min(vals)) <= 0.35 * avg
            rows += (f"<div style='font-size:0.75rem;margin-top:10px;color:{c['primary'] if balanced else c['muted']}'>"
                     + (f"{icon('check_circle', size='1em')} Balanced — about {avg:.0f} h each." if balanced
                        else f"{icon('info', size='1em')} Uneven — change the “Who” column to share the work out.")
                     + "</div>")
            html(rows)
        members = [r["member"] for r in draft["role_rows"] if r["member"]]
        unknown = sorted(set(members) - db.existing_usernames(members))
        if unknown:
            left.caption(f":material/info: {', '.join(unknown)} {'has' if len(unknown) == 1 else 'have'} not signed "
                         "in yet. They will see this assignment once they sign in with that username.")
