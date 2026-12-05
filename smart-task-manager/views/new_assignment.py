from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core import clock, collab, db, meetings, semester, turnitin
from core.llm import (GUIDELINE_TYPES, analyse_guideline, break_down_step, decompose, extract_guideline_text,
                      llm_available)
from core.scheduler import schedule
from core.templates import (TEMPLATES, assign_roles, build_from_template, find_marking_components, find_member_sections,
                            infer_dependencies, match_template, order_by_phase, plan_from_guideline, split_long_steps,
                            suggest_roles)
from core.ui import esc, member_chips, risk_color, user_semester, bar, chip, colors, current_user, html, icon, module_badge, page_header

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
             f"<div style='font-weight:700;font-size:1.1rem;margin-top:6px'>Saved “{esc(saved['title'])}”</div>"
             f"<div class='stm-muted' style='margin-top:4px'>{esc(saved['detail'])}</div></div>")
        if code := st.session_state.get("saved_code"):
            html(f"<div style='text-align:center;margin:10px 0 4px'><span class='stm-muted'>Join code for your "
                 f"teammates</span><br><span style='font-size:1.7rem;font-weight:750;letter-spacing:.2em'>"
                 f"{esc(code)}</span><br><span class='stm-muted' style='font-size:0.8rem'>They use Join a group in "
                 f"the sidebar and pick an open role. The code and a share link are also on the Team page.</span>"
                 f"</div>")
        _, m1, m2, _ = st.columns([1, 1.2, 1.2, 1])
        if m1.button("Open My tasks", icon=":material/checklist:", type="primary", width="stretch"):
            st.session_state.pop("saved_info", None)
            st.session_state.pop("saved_code", None)
            st.switch_page("views/my_tasks.py")
        if m2.button("Add another", icon=":material/add:", width="stretch"):
            st.session_state.pop("saved_info", None)
            st.session_state.pop("saved_code", None)
            st.rerun()
        st.write("")
    st.stop()

DEADLINE_PRESETS = {"1 week": 7, "2 weeks": 14, "3 weeks": 21, "1 month": 30}
st.session_state.setdefault("na_deadline", clock.today() + timedelta(days=14))


def apply_preset():
    choice = st.session_state.get("na_preset")
    if choice:
        st.session_state["na_deadline"] = max(st.session_state["na_start"], clock.today()) + \
            timedelta(days=DEADLINE_PRESETS[choice])
        deadline_edited()


sem = user_semester(user)
AMBER = risk_color("Medium")


def deadline_edited():
    """The student changed the deadline themselves: it is no longer an estimate."""
    if "na_dl" in st.session_state:
        st.session_state["na_dl"]["edited"] = True


def deadline_status(dl: dict | None) -> tuple[str, str, bool] | None:
    """(chip text, colour, needs confirming) for where the deadline came from."""
    if not dl:
        return None
    if dl.get("edited"):
        return "Set by you", c["muted"], False
    if dl.get("passed"):
        return (f"The brief's date ({date.fromisoformat(dl['passed']):%d %b %Y}) has passed — please set it",
                AMBER, not dl.get("confirmed"))
    if dl["source"] == "stated":
        return "From the brief", c["primary"], False
    if dl["source"] == "teaching_week":
        return f"From Week {dl['week']}", c["primary"], False
    if dl.get("confirmed"):
        return "Estimated · confirmed by you", c["muted"], False
    if dl.get("unresolved"):
        return (f"Week {dl['week']} in the brief — add your semester start in My profile to use it; "
                "estimated for now, please confirm", AMBER, True)
    if sem.known:
        return f"Estimated — end of Week {sem.weeks}, please confirm", AMBER, True
    return "Estimated — no date in the brief, please confirm", AMBER, True


def saved_source(dl: dict | None) -> str:
    """deadline_source stored on the assignment (only 'default' is shown as 'estimated' later)."""
    if not dl or dl.get("edited"):
        return "manual"
    if dl.get("passed") or dl["source"] == "default":
        return "confirmed" if dl.get("confirmed") else "default"
    return dl["source"]


# Step 1 inputs. During step 2 they stay rendered (so nothing typed is lost) but are hidden with CSS;
# "Back to details" shows them again.
if draft:
    html("<style>.st-key-nadetails {display: none;}</style>")
with st.container(key="nadetails"):
    # ---------------- 0. guideline (PDF or Word) -> fill in the form ----------------
    with st.container(border=True):
        html(f"<div class='stm-section'><span>{icon('description', colors()['primary'])} Guideline</span></div>")
        guideline = st.file_uploader("Assignment guideline (PDF or Word, optional)", type=GUIDELINE_TYPES,
                                     key="na_pdf_upload",
                                     help="The system reads it, fills in the form below and plans the steps from "
                                          "its real requirements.")
        if guideline is None:
            st.session_state.pop("na_pdf", None)
            st.session_state.pop("na_dl", None)
        elif st.session_state.get("na_pdf", {}).get("id") != guideline.file_id:
            try:
                pdf_text = extract_guideline_text(guideline)
            except ValueError as e:
                st.error(f"{e}. Please type the details in the form instead.")
                pdf_text = None
            if pdf_text:
                with st.spinner("AI is reading your guideline — this usually takes under a minute"
                                if llm_available() else "Reading the guideline…"):
                    facts, how = analyse_guideline(pdf_text, guideline.name, sem)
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
                d = date.fromisoformat(facts["deadline"])
                dl = {"source": facts["deadline_source"], "week": facts.get("deadline_week"),
                      "unresolved": facts.get("deadline_week_unresolved", False), "confirmed": False, "edited": False}
                if d > max(st.session_state.get("na_start", clock.today()), clock.today()):
                    st.session_state["na_deadline"] = d
                else:                                   # the date in the brief is already over
                    dl["passed"] = d.isoformat()
                st.session_state["na_dl"] = dl

        pdf = st.session_state.get("na_pdf")
        if pdf:
            f = pdf["facts"]
            found = [x for x in [f"title **{f['title']}**" if f["title"] else "",
                                 f"module **{f['module']}**" if f["module"] else "",
                                 (f"deadline **{semester.deadline_text(date.fromisoformat(f['deadline']), sem, True)}**"
                                  if f["deadline_source"] != "default" else
                                  f"deadline **Week {f['deadline_week']}** (no semester start yet, estimated below)"
                                  if f.get("deadline_week_unresolved") else "no deadline (estimated below)"),
                                 ("**group** work" + (f" ({f.get('group_size_text') or f['group_size']} per group)"
                                                      if f["group_size"] else ""))
                                 if f["is_group"] else "**individual** work",
                                 f"about **{f['total_hours']:g} h**" if f["total_hours"] else ""] if x]
            how = f"AI · {f['model']}" if pdf["how"] == "llm" and f.get("model") else \
                "AI" if pdf["how"] == "llm" else "pattern matching"
            st.success(f"Read **{pdf['name']}** ({how}): "
                       + ", ".join(found) + ". Check the form below and change anything that is wrong.", icon=":material/description:")
            if f.get("llm_error"):
                st.caption(f":material/info: AI was unavailable ({f['llm_error']}), so the guideline was read by "
                           "pattern matching.")

    # ---------------- 1. the basics ----------------
    with st.container(border=True):
        html(f"<div class='stm-section'><span>{icon('edit_note', colors()['primary'])} Basics</span></div>")
        title = st.text_input("Assignment title *", placeholder="e.g. Mobile app group project", key="na_title")
        c1, c2, c3 = st.columns([1, 1, 2])
        start_date = c1.date_input("Assignment date (start)", value=clock.today(), key="na_start",
                                   help="The day you get the assignment / start working on it.")
        deadline = c2.date_input("Deadline *", min_value=clock.today(), key="na_deadline", on_change=deadline_edited)
        status = deadline_status(st.session_state.get("na_dl"))
        week_txt = semester.week_text(deadline, sem)
        if status or week_txt:
            c2.markdown((chip(esc(status[0]), status[1]) + " " if status else "")
                        + (f"<span class='stm-muted' style='font-size:0.78rem'>{week_txt}</span>" if week_txt else ""),
                        unsafe_allow_html=True)
        if status and status[2]:
            html(f"<style>.st-key-na_deadline [data-testid='stDateInputField'] {{outline:2px solid {AMBER};"
                 f"outline-offset:1px;border-radius:8px;}}</style>")
            if c2.button("Confirm this deadline", icon=":material/check:", key="na_dl_ok", type="tertiary"):
                st.session_state["na_dl"]["confirmed"] = True
                st.rerun()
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
                size_text = (pdf["facts"].get("group_size_text") if pdf else "") or str(size)
                if size and len(people) < size:
                    st.caption(f"The guideline says groups of **{size_text}** — {n} roles are suggested. Add "
                               f"{size - len(people)} more teammate(s), or delete a role if your group is smaller.")
                st.caption(f"Roles suggested {'from the guideline' if pdf_roles else f'for a **{detected.lower()}**'} — "
                           "click a cell to rename a role or change who does it. Add a row for an extra role.")
                team = st.data_editor(
                    pd.DataFrame({"role": suggested,
                                  "member": people + [""] * (len(suggested) - len(people))}),
                    column_config={"role": st.column_config.TextColumn("Role", required=True),
                                   "member": st.column_config.TextColumn("Who (username)")},
                    num_rows="dynamic", hide_index=True, width="stretch",
                    key=f"na_team_{'_'.join(people)}_{detected}_{n}_{len(pdf_roles)}")
                # Every row is one person's role. Duplicate role names (e.g. six "Team Member" rows) used to be
                # dropped, so all their work went to the first one; number them instead: "Team Member 1", "… 2".
                for r in team.to_dict("records"):
                    name = str(r.get("role") or "").strip()
                    member = r.get("member")
                    member = member.strip().lower() if isinstance(member, str) else ""
                    if name or member:
                        role_rows.append({"name": name or "Member", "member": member})
                chips = member_chips([r["member"] for r in role_rows if r["member"] != user["username"]])
                if chips:
                    html(chips)
                totals = {}
                for r in role_rows:
                    totals[r["name"].lower()] = totals.get(r["name"].lower(), 0) + 1
                seen = {}
                for r in role_rows:
                    key = r["name"].lower()
                    if totals[key] > 1:
                        seen[key] = seen.get(key, 0) + 1
                        r["name"] = f"{r['name']} {seen[key]}"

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
    quick = b1.button("Create & save", icon=":material/bolt:", type="primary", width="stretch",
                      help="Builds the plan and saves it straight away. You can still edit it later in My tasks.")
    preview_btn = b2.button("Preview plan first", icon=":material/visibility:", width="stretch",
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
    model = None
    ai = method.startswith("AI") and llm_available()
    with st.spinner(("AI is reading your guideline — this usually takes under a minute" if pdf_text else
                     "AI is planning your assignment — this usually takes under a minute") if ai
                    else "Breaking your assignment into steps…"):
        if method.startswith("AI"):
            subs, source, err, model = decompose(title, description or title, deadline.isoformat(), roles or None,
                                          hours or None, pdf_text)
            used = detected
        elif tmpl == AUTO:                  # a marking scheme in the PDF beats the generic template
            used = detected
            subs, source, _ = plan_from_guideline(pdf_text, used, hours or None, roles)
            subs, err = assign_roles(subs, roles), None
        else:
            used = tmpl
            subs = assign_roles(infer_dependencies(order_by_phase(split_long_steps(build_from_template(used, hours or None, len(roles))))),
                                roles)
            source, err = "template", None
    # Turnitin checkpoint before the submission step (target from the guideline, else 20%)
    tii_target = turnitin.target_from_text(pdf_text) or turnitin.DEFAULT_TARGET
    brief = f"{pdf_text or ''}\n{description or ''}"
    if turnitin.checkpoint_applies(title, brief, used):          # only when something written is submitted
        subs = turnitin.add_checkpoint(subs, roles, brief, tii_target)
    saved_desc = description.strip()
    if pdf_text:
        saved_desc = (saved_desc + "\n\n" if saved_desc else "") + f"[Guideline: {pdf['name']}]"
    return {"title": title.strip(), "module": module.strip(), "deadline": deadline,
            "start": max(start_date, clock.today()), "start_date": start_date, "role_rows": role_rows,
            "description": saved_desc, "is_group": is_group, "roles": roles,
            "subtasks": subs, "source": source, "error": err, "model": model, "template": used,
            "components": (len(find_member_sections(pdf_text)) if source == "members" else
                           len(find_marking_components(pdf_text)) if source == "rubric" and pdf_text else 0),
            "pdf_name": pdf["name"] if pdf else None,
            "pdf_facts": pdf["facts"] if pdf else None, "pdf_how": pdf["how"] if pdf else None,
            "dl": dict(st.session_state["na_dl"]) if pdf and st.session_state.get("na_dl") else None,
            "marking": find_marking_components(pdf_text) if pdf_text else [], "turnitin_target": tii_target}


def saved_detail(d: dict, n_steps: int) -> str:
    shared = [r["member"] for r in d["role_rows"] if r["member"] and r["member"] != user["username"]]
    return (f"{n_steps} steps with mini-deadlines up to {d['deadline']:%d %b}"
            + (f", shared with {', '.join(shared)}" if shared else "")
            + (f" — built from the {d['components']} marking components in your guideline" if d["source"] == "rubric" else "")
            + (f" — built from the {d['components']} member sections in your guideline" if d["source"] == "members" else "")
            + ".")


def reset_inputs():
    for k in [k for k in st.session_state if k.startswith(("na_", "reuse_"))]:
        del st.session_state[k]


if quick:
    d = build_draft()
    if d:
        planned = schedule(d["subtasks"], d["deadline"], start=d["start"])
        new_id = db.create_assignment(user["id"], d["title"], d["description"], d["module"], d["deadline"], d["is_group"],
                             d["source"], planned, d["role_rows"], start_date=d["start_date"],
                             deadline_source=saved_source(d.get("dl")), turnitin_target=d.get("turnitin_target"))
        if d["is_group"]:
            collab.announce_new_assignment(new_id, user)
            meetings.plan_meetings(db.get_assignment(new_id))      # tentative kick-off, phase reviews, final check
            st.session_state["saved_code"] = db.ensure_join_code(new_id)
        st.session_state.pop("draft", None)
        reset_inputs()
        st.session_state["saved_info"] = {"title": d["title"], "detail": saved_detail(d, len(planned))
                                          + (f" AI was unavailable ({d['error']}), so a rule-based plan was used."
                                             if d["error"] and method.startswith("AI") else "")
                                          + (" The deadline was estimated — check it in My tasks."
                                             if saved_source(d.get("dl")) == "default" else "")}
        st.rerun()
if preview_btn:
    d = build_draft()
    if d:
        st.session_state["draft"] = d
        st.rerun()                                  # re-run so the step indicator shows "Review plan"

draft = st.session_state.get("draft")
if draft:
    SOURCE_PILL = {"llm": ("Planned by AI", "auto_awesome"), "rubric": ("From the marking scheme", "fact_check"),
                   "members": ("From the member tasks in the brief", "groups"),
                   "template": ("From a template", "view_list"), "reused": ("Copied from a previous plan", "replay")}
    # big plans (group work / many steps) get the full page width so long step names fit; the guideline facts
    # and team workload move into a row above the plan
    wide = bool(draft["roles"]) or len(draft["subtasks"]) > 15
    if wide:
        left, team_slot = st.columns(2, gap="medium")
        right = st.container()
    else:
        left, right = st.columns([1, 2.35], gap="medium")
        team_slot = left

    # ---------- right: the plan ----------
    with right.container(border=True):
        label, ic = SOURCE_PILL.get(draft["source"], SOURCE_PILL["template"])
        if draft["source"] == "llm" and draft.get("model"):
            label += f" · {draft['model']}"
        html(f"<div class='stm-section'><span>Your plan — {esc(draft['title'])}</span>"
             f"{chip(icon(ic, size='0.9em') + ' ' + label, c['primary'])}</div>")
        if draft["source"] == "reused":
            st.caption(f"Copied from **{draft['reused_from']}** — set the new title and dates, and change any step "
                       "that is different this time.")
            r1, r2, r3 = st.columns([2, 1, 1])
            draft["title"] = r1.text_input("New title", draft["title"], key="reuse_title").strip() or draft["title"]
            new_start = r2.date_input("Assignment date", draft["start_date"], key="reuse_start")
            new_deadline = r3.date_input("Deadline", draft["deadline"], min_value=clock.today(), key="reuse_deadline")
            if new_start >= new_deadline:
                st.error("The assignment date must be before the deadline.")
            else:
                draft.update(start_date=new_start, start=max(new_start, clock.today()), deadline=new_deadline)
        elif draft["source"] == "rubric":
            st.caption(f"One step per marking component found in **{draft['pdf_name']}**, hours shared by marks."
                       + (f" AI was unavailable ({draft['error']}), so the marking scheme was used."
                          if draft["error"] else ""))
        elif draft["source"] == "members":
            st.caption(f"Built from the **{draft['components']} member sections** and the \"each member must\" tasks "
                       f"in **{draft['pdf_name']}**: one role per member, steps grouped by phase, none longer than 6 h."
                       + (f" AI was unavailable ({draft['error']})." if draft["error"] else ""))
        elif draft["source"] == "template":
            st.caption(f"Built from the **{draft['template']}** template."
                       + (f" AI was unavailable ({draft['error']})." if draft["error"] else ""))
        else:
            st.caption("Check the steps and change anything that doesn't fit.")

        if note := draft.pop("bd_note", None):
            st.success(note, icon=":material/call_split:")
        metric_slot = st.container()
        ver = draft.get("ver", 0)
        cols = ["title", "est_hours"] + (["role"] if draft["roles"] else []) + ["after", "description"]
        base = order_by_phase([dict(s) for s in draft["subtasks"]])
        for s_ in base:                                   # 'after' = titles of the steps this one waits for
            s_["after"] = [t for t in (s_.get("after") or []) if isinstance(t, str)]
        config = {
            "title": st.column_config.TextColumn("Step", required=True, width=330 if wide else 230),
            "description": st.column_config.TextColumn("What 'done' looks like", width=170 if wide else 150),
            "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True,
                                                       width=65 if wide else 60),
            "after": st.column_config.MultiselectColumn(
                "After", options=list(dict.fromkeys(s_["title"] for s_ in base)), width=160 if wide else 130,
                help="Steps that must be Done before this one can start (hand-offs). The owner is notified when "
                     "they are."),
        }
        if draft["roles"]:
            config["role"] = st.column_config.SelectboxColumn("Who", options=draft["roles"], required=True,
                                                              width=140)
        # one table per phase, with the phase as a group header
        phases = list(dict.fromkeys(s["phase"] for s in base))
        parts = []
        for i, ph in enumerate(phases):
            header = st.empty()
            rows = [s for s in base if s["phase"] == ph]
            ed = st.data_editor(pd.DataFrame(rows).reindex(columns=cols), column_config=config, num_rows="dynamic",
                                width="stretch", hide_index=True, key=f"editor_{ver}_{i}",
                                height=38 + 35 * (len(rows) + 1))          # every row visible, no inner scrolling
            ed = ed.dropna(subset=["title", "est_hours"])
            ed = ed[ed["title"].astype(str).str.strip() != ""].assign(phase=ph)
            header.markdown(f"<div class='stm-phase'><span>{esc(ph)}</span><span class='stm-muted'>{len(ed)} steps · "
                            f"{float(ed['est_hours'].sum()):g} h</span></div>", unsafe_allow_html=True)
            parts.append(ed)
        edited = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cols + ["phase"])
        st.caption("Click a cell to change it · add a step in the empty last row of a phase · select a row and press "
                   "Delete to remove it.")

        def _clean(r: dict) -> dict:
            out = {}
            for k, v in r.items():
                if hasattr(v, "tolist"):                  # list cells can come back as numpy arrays
                    v = v.tolist()
                out[k] = None if not isinstance(v, (list, dict)) and pd.isna(v) else v
            return out

        recs = [_clean(r) for r in edited.to_dict("records")]
        kind_of = {x["title"]: x.get("kind") for x in draft["subtasks"] if x.get("kind")}
        for r in recs:                                   # the table has no 'kind' column: keep Turnitin / submit marks
            if r["title"] in kind_of:
                r["kind"] = kind_of[r["title"]]
        for r in recs:
            r["description"] = r.get("description") or ""
            r["after"] = [t for t in (r.get("after") or []) if isinstance(t, str)]

        planned = []
        if edited.empty:
            st.error("Add at least one step.")
        else:
            bd1, bd2 = st.columns([2.5, 1.5], vertical_alignment="bottom")
            pick = bd1.selectbox("Break a step into smaller ones", range(len(recs)), key=f"bd_pick_{ver}",
                                 format_func=lambda i: f"{recs[i]['title']} · {recs[i]['est_hours']:g} h",
                                 help="Splits the step into 2–6 smaller steps with the same role and phase; the "
                                      "hours stay the same in total.")
            if bd2.button("Break down further", icon=":material/call_split:", width="stretch",
                          disabled=recs[pick]["est_hours"] < 1, key=f"bd_go_{ver}"):
                with st.spinner("AI is splitting the step — this usually takes under a minute" if llm_available()
                                else "Splitting the step…"):
                    new, how, err = break_down_step(recs[pick], draft["title"], draft.get("description") or "")
                old_title = recs[pick]["title"]
                for k, part in enumerate(new):            # keep the hand-offs: part 1 waits like the old step,
                    part["after"] = list(recs[pick].get("after") or []) if k == 0 else [new[k - 1]["title"]]
                for r in recs:                            # and whoever waited for it now waits for the last part
                    r["after"] = [new[-1]["title"] if t == old_title else t for t in (r.get("after") or [])]
                draft["subtasks"] = recs[:pick] + new + recs[pick + 1:]
                draft["ver"] = ver + 1
                draft["bd_note"] = (f"Split “{recs[pick]['title']}” into {len(new)} steps"
                                    + (f" (AI · {how})." if how != "rules" else
                                       f" of equal size (AI unavailable{': ' + err if err else ''})."))
                st.rerun()

            planned = schedule(recs, draft["deadline"], start=draft["start"])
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
            show = ["planned_due", "phase", "title", "est_hours"] + (["role"] if draft["roles"] else [])
            st.markdown("**Schedule** <span class='stm-muted'>— a buffer is kept before the real deadline</span>",
                        unsafe_allow_html=True)
            st.dataframe(preview[show].rename(columns={"planned_due": "Finish by", "phase": "Phase", "title": "Step",
                                                       "est_hours": "Hours", "role": "Who"}),
                         hide_index=True, width="stretch", height=min(36 + 35 * len(preview), 430),
                         column_config={"Finish by": st.column_config.TextColumn(width=90),
                                        "Phase": st.column_config.TextColumn(width=110),
                                        "Step": st.column_config.TextColumn(width="large" if wide else "medium"),
                                        "Hours": st.column_config.NumberColumn(width=55),
                                        "Who": st.column_config.TextColumn(width=120)})

        b1, b2 = st.columns(2)
        if b1.button("Back to details", icon=":material/arrow_back:", width="stretch"):
            del st.session_state["draft"]
            for k in [k for k in st.session_state if k.startswith("reuse_")]:
                del st.session_state[k]
            st.rerun()
        if b2.button("Save assignment", icon=":material/save:", type="primary", width="stretch",
                     disabled=not planned):
            new_id = db.create_assignment(user["id"], draft["title"], draft["description"], draft["module"],
                                 draft["deadline"], draft["is_group"], draft["source"], planned,
                                 draft["role_rows"], start_date=draft["start_date"],
                                 deadline_source=saved_source(draft.get("dl")),
                                 turnitin_target=draft.get("turnitin_target"))
            if draft["is_group"]:
                collab.announce_new_assignment(new_id, user)
                meetings.plan_meetings(db.get_assignment(new_id))      # tentative kick-off, phase reviews, final check
                st.session_state["saved_code"] = db.ensure_join_code(new_id)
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
                 f"border-radius:10px;margin-bottom:8px'>{icon('picture_as_pdf' if draft['pdf_name'].lower().endswith('.pdf') else 'article', c['muted'])}"
                 f"<div><div style='font-weight:600;font-size:0.82rem'>{esc(draft['pdf_name'])}</div>"
                 f"<div class='stm-muted' style='font-size:0.72rem'>read by "
                 f"{('AI · ' + ((draft['pdf_facts'] or {}).get('model') or '')).rstrip(' ·') if draft['pdf_how'] == 'llm' else 'pattern matching'}"
                 f"</div></div></div>")
        else:
            html("<div class='stm-section'><span>Assignment</span></div>")
        kind = ("Group of " + str(len(draft["role_rows"]))) if draft["is_group"] else "Individual"
        dl_status = deadline_status(draft.get("dl"))
        def _wrap_chip(text, colour):       # long chip texts wrap inside the narrow card
            return chip(esc(text), colour).replace("style='", "style='white-space:normal;line-height:1.4;", 1)

        facts_rows = [("Title", esc(draft["title"])), ("Module", module_badge(draft["module"]) or "—"),
                      ("Start", f"{draft['start_date']:%a %d %b %Y}"), ("Deadline", semester.deadline_text(draft["deadline"], sem, True)
                       + (f"<div style='margin-top:4px'>{_wrap_chip(dl_status[0], dl_status[1])}</div>"
                          if dl_status else "")),
                      ("Type", kind)]
        html("".join(f"<div style='display:flex;gap:10px;font-size:0.8rem;padding:3px 0'>"
                     f"<span class='stm-muted' style='min-width:64px'>{k}</span><span style='font-weight:600'>{v}</span></div>"
                     for k, v in facts_rows))
        if dl_status and dl_status[2]:          # an estimate nobody has checked yet: confirm it or change it here
            def _review_deadline():
                d = st.session_state["draft"]
                d["deadline"] = st.session_state["rv_deadline"]
                d["dl"]["edited"] = True

            html(f"<style>.st-key-rv_deadline [data-testid='stDateInputField'] {{outline:2px solid {AMBER};outline-offset:1px;"
                 f"border-radius:8px;}}</style>")
            st.date_input("Check the deadline", draft["deadline"], min_value=clock.today(), key="rv_deadline",
                          on_change=_review_deadline)
            if st.button("Confirm this deadline", icon=":material/check:", key="rv_dl_ok", width="stretch"):
                draft["dl"]["confirmed"] = True
                st.rerun()
        if draft.get("marking"):
            top = max(x["marks"] for x in draft["marking"])
            html("<div style='font-weight:650;font-size:0.82rem;margin:10px 0 4px'>Marking scheme</div>"
                 + "".join(f"<div style='display:grid;grid-template-columns:1fr 70px 26px;gap:8px;align-items:center;"
                           f"font-size:0.75rem;padding:2px 0'><span class='stm-ellipsis'>{esc(x['name'])}</span>"
                           f"{bar(x['marks'] / top)}<span class='stm-muted' style='text-align:right'>{x['marks']:g}</span></div>"
                           for x in draft["marking"]))

    if draft["role_rows"] and planned:
        with team_slot.container(border=True):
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
                         f"<span><b>{esc(r['name'])}</b> <span class='stm-muted'>· {esc(who)}</span></span>"
                         f"<span style='font-weight:600;white-space:nowrap'>{hours_by_role[r['name']]:g} h</span></div>"
                         + bar(hours_by_role[r["name"]] / top))
            vals = list(hours_by_role.values())
            avg = sum(vals) / len(vals)
            balanced = avg == 0 or (max(vals) - min(vals)) <= 0.35 * avg
            rows += (f"<div style='font-size:0.75rem;margin-top:10px;color:{c['primary'] if balanced else c['muted']}'>"
                     + (f"{icon('check_circle', size='1em')} Balanced — about {avg:.0f} h each." if balanced
                        else f"{icon('info', size='1em')} Uneven — change the “Who” column to share the work out.")
                     + "</div>")
            html(rows)
        members = [r["member"] for r in draft["role_rows"] if r["member"] and r["member"] != user["username"]]
        unknown = [m for m in members if m not in db.existing_usernames(members)]
        chips = member_chips(unknown)                       # only the ones without an account here
        if chips:
            with team_slot:
                html(chips)
