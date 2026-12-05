from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core import clock, collab, db, semester, turnitin
from core.llm import break_down_step, llm_available
from core.scheduler import moved_summary, work_end
from core.templates import guess_phase
from core.ui import (assignment_semester, due_label, estimated_chip, is_estimated, esc, bar, chip, colors, current_user, days_text, empty_state, html, icon, load_overview,
                     member_chips, module_badge, neutral_chip, onboarding_nudge, page_header, risk_color, risk_pill, start_of)

user = current_user()
c = colors()
page_header("My tasks", "Ranked by priority — deadline risk plus how close the deadline is. Update each step's status as you work.",
            action=("New assignment", "views/new_assignment.py", ":material/add:"))
if msg := st.session_state.pop("flash", None):
    st.success(msg, icon=":material/check_circle:")
if msg := st.session_state.pop("flash_err", None):
    st.error(msg, icon=":material/error:")
onboarding_nudge(user)
today = clock.today()
open_cards = st.session_state.setdefault("mt_open", {})

items = load_overview(user)
if not items:
    empty_state("checklist", "Nothing to do yet",
                "Add an assignment and its steps will appear here as a checklist.",
                ("Add your first assignment", "views/new_assignment.py", ":material/add:"))
    st.stop()

# ---------------- filter pills (replace the old "show completed" switch) ----------------
active = [a for a in items if a["risk"]["level"] != "Done"]
FILTERS = {
    "all": ("All", lambda a: a["risk"]["level"] != "Done"),
    "high": ("High risk", lambda a: a["risk"]["level"] == "High"),
    "week": ("Due in 7 days", lambda a: a["risk"]["level"] != "Done" and a["risk"]["days_left"] <= 7),
    "group": ("Group work", lambda a: a["risk"]["level"] != "Done" and a["is_group"]),
    "done": ("Completed", lambda a: a["risk"]["level"] == "Done"),
}
counts = {k: sum(1 for a in items if f(a)) for k, (_, f) in FILTERS.items()}
choice = st.pills("Filter", list(FILTERS), default="all", key="mt_filter", label_visibility="collapsed",
                  format_func=lambda k: f"{FILTERS[k][0]} · {counts[k]}" if counts[k] else FILTERS[k][0]) or "all"
scope = st.segmented_control("Steps", ["mine", "team"], default="mine", key="mt_scope", required=True,
                              format_func=lambda k: "Mine" if k == "mine" else "Whole team",
                              label_visibility="collapsed") or "mine"
shown = [a for a in items if FILTERS[choice][1](a)]
if not shown:
    html("<div class='stm-muted' style='padding:18px 4px'>No assignments match this filter.</div>")


STATUS_COLOR = {"todo": c["muted"], "in_progress": c["primary"], "review": risk_color("Medium"),
                "done": risk_color("Low"), "blocked": risk_color("High"), "waiting": c["muted"]}
STATUS_ICON = {"todo": "radio_button_unchecked", "in_progress": "timelapse", "review": "adjust",
               "done": "check_circle", "blocked": "warning", "waiting": "lock"}
STATUS_TEXT = {**collab.STATUSES, "waiting": "Waiting"}


def shown_status(s: dict, subs: list[dict], a: dict) -> str:
    """The list shows 'waiting' (lock) for a step that is not started and still waits for a prerequisite."""
    if s["status"] == "todo" and collab.waiting_for(s, subs, a, a["roles"]):
        return "waiting"
    return s["status"]


def avatar(username: str, role: str | None) -> str:
    tip = esc(username + (f" · {role}" if role else ""))
    return (f"<span class='stm-avatar stm-avatar-sm' title='{tip}'>{esc((username or '?')[:1].upper())}</span>")


def open_step(sid: int):
    st.session_state["open_step"] = sid


def step_row(a: dict, s: dict, subs: list[dict]):
    """One compact line: status icon + title (click = details) · owner avatar · due chip."""
    shown = shown_status(s, subs, a)
    owner = collab.owner_of_step(s, a, a["roles"])
    with st.container(horizontal=True, key=f"row_{shown}_{s['id']}", vertical_alignment="center", gap="small"):
        st.button(s["title"], icon=f":material/{STATUS_ICON[shown]}:", key=f"step_{shown}_{s['id']}",
                  type="tertiary", width="stretch", on_click=open_step, args=(s["id"],))
        extra = ""
        if s.get("kind") == "turnitin":
            last = turnitin.latest(a["id"], s["id"])
            if last:
                extra = tii_chip(last["similarity"], turnitin.target_of(a)) + " "
        st.markdown(extra + avatar(owner, s.get("role")) + due_chip(s), unsafe_allow_html=True, width="content")


def add_step_form(a: dict, phase: str | None):
    """'+ Add step' under a phase: title, owner, hours, depends on — the date is scheduled automatically."""
    with st.popover("Add step", icon=":material/add:", key=f"add_{a['id']}_{phase}", type="tertiary"):
        with st.form(f"addf_{a['id']}_{phase}", clear_on_submit=True, border=False):
            title = st.text_input("Step", placeholder="e.g. Write the test cases")
            roles = [r["name"] for r in a["roles"]]
            mine_role = next(iter(sorted(a["my_roles"])), None)
            role = st.selectbox("Who", roles, index=roles.index(mine_role) if mine_role in roles else 0,
                                format_func=lambda n: f"{n} · {collab.member_map(a['roles']).get(n) or 'open'}") \
                if roles else None
            hours = st.number_input("Hours", 0.5, 40.0, 2.0, 0.5)
            after = st.multiselect("Depends on", [x["title"] for x in sort_steps(a["subtasks"])],
                                   placeholder="Steps that must be done first")
            if st.form_submit_button("Add", icon=":material/add_task:", type="primary"):
                if not title.strip():
                    st.error("Give the step a name.")
                    return
                by_title = {x["title"]: x for x in a["subtasks"]}
                deps = [by_title[t] for t in after if t in by_title]
                daily = float(user.get("daily_hours") or 3)
                days = max(1, -(-int(hours * 2) // int(daily * 2)))          # ceil(hours / daily)
                in_phase = [x for x in a["subtasks"] if (x.get("phase") or None) == phase]
                if deps:
                    due = max(date.fromisoformat(x["planned_due"]) for x in deps) + timedelta(days=days)
                elif in_phase:
                    due = max(date.fromisoformat(x["planned_due"]) for x in in_phase)
                else:
                    due = today + timedelta(days=days)
                due = min(max(due, today), work_end(max(start_of(a), today), date.fromisoformat(a["deadline"])))
                sid = db.add_step(a["id"], title.strip(), hours, due, role, phase)
                db.set_dependencies(sid, [x["id"] for x in deps])
                moved = db.enforce_dependencies(a["id"])
                collab.log(a["id"], user, f"added the step “{title.strip()}”")
                new = next(x for x in db.list_subtasks(a["id"]) if x["id"] == sid)
                st.session_state["flash"] = (f"Added “{title.strip()}” — finish by "
                                             f"{date.fromisoformat(new['planned_due']):%a %d %b}."
                                             + (f" {moved}." if moved else ""))
                st.rerun()


def tii_chip(similarity: float, target: float) -> str:
    return chip(f"{similarity:g}%", risk_color("Low") if similarity <= target else risk_color("Medium"))


def turnitin_panel(a: dict, s: dict, can_edit: bool):
    """The Turnitin checkpoint: link to APU LMS, record similarity / AI-writing % / note / date, show results."""
    target = turnitin.target_of(a)
    st.link_button("Open Turnitin (APU LMS)", turnitin.turnitin_url(a), icon=":material/open_in_new:", type="primary")
    st.caption("Log in to APU LMS, upload your draft, then record the result here.")
    last = turnitin.latest(a["id"], s["id"])
    if last and last["similarity"] > target:
        st.warning(f"Latest similarity {last['similarity']:g}% is above the target of {target:g}%. Revise the "
                   "flagged parts and check again.", icon=":material/warning:")
    elif last:
        st.success(f"Latest similarity {last['similarity']:g}% — within the target of {target:g}%.",
                   icon=":material/check_circle:")
    if can_edit:
        with st.form(f"tii_{s['id']}", clear_on_submit=True, border=True):
            f1, f2, f3 = st.columns(3)
            sim = f1.number_input("Similarity %", 0.0, 100.0, None, 1.0, placeholder="e.g. 14")
            ai = f2.number_input("AI-writing % (optional)", 0.0, 100.0, None, 1.0, placeholder="optional")
            when = f3.date_input("Checked on", today, max_value=today)
            note = st.text_input("Note (optional)", placeholder="e.g. quotes from the brief are matched")
            if st.form_submit_button("Record result", icon=":material/fact_check:"):
                if sim is None:
                    st.error("Enter the similarity %.")
                else:
                    try:
                        turnitin.record(a["id"], s["id"], user, sim, ai, note, when)
                        collab.log(a["id"], user, f"recorded a Turnitin result: {sim:g}%"
                                   + (f" (AI-writing {ai:g}%)" if ai is not None else ""))
                        if sim > target:
                            collab.notify(collab.leader_of(a), "team", f"Turnitin {sim:g}% is above the target "
                                          f"{target:g}% ({a['title']})", a["id"], s["id"], actor=user)
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))
    rows = turnitin.results(a["id"], s["id"])
    if rows:
        html("".join(f"<div class='stm-row' style='font-size:0.84rem'><span>"
                     f"{tii_chip(r['similarity'], target)} "
                     + (f"AI {r['ai_percent']:g}% · " if r.get("ai_percent") is not None else "")
                     + f"{esc(r.get('note') or '')}</span><span class='stm-muted'>{esc(r.get('username') or '')} · "
                     f"{date.fromisoformat(r['checked_on']):%d %b}</span></div>" for r in rows))


def submit_panel(a: dict):
    """The final submission step: it can't be Done until the Turnitin result is within the target."""
    why = turnitin.submit_blocked(a)
    if a.get("turnitin_override"):
        st.info(f"Turnitin checkpoint overridden: {a['turnitin_override']}", icon=":material/info:")
    elif why:
        st.warning(why, icon=":material/lock:")
        if user["username"] == collab.leader_of(a):
            with st.popover("Override (leader)", icon=":material/gavel:"):
                reason = st.text_input("Reason", key=f"ovr_{a['id']}",
                                       placeholder="e.g. lecturer confirmed the matches are the template")
                if st.button("Allow submission", key=f"ovr_go_{a['id']}", type="primary"):
                    try:
                        turnitin.override(a, user, reason)
                        collab.log(a["id"], user, f"overrode the Turnitin checkpoint — {reason.strip()}")
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))
    else:
        st.success("Turnitin checkpoint passed — ready to submit.", icon=":material/verified:")


def close_step():
    for k in ("open_step", "dlg_block", "dlg_changes", "dlg_edit"):
        st.session_state.pop(k, None)


@st.dialog("Step details", width="large", on_dismiss=close_step)
def step_dialog(a: dict, s: dict):
    sid, status = s["id"], s["status"]
    subs = a["subtasks"]
    owner = collab.owner_of_step(s, a, a["roles"])
    is_leader = user["username"] == collab.leader_of(a)
    is_reviewer = user["username"] == collab.reviewer_of(a)
    can_edit = not a["is_group"] or user["username"] in (owner, collab.leader_of(a), collab.reviewer_of(a))
    shown = shown_status(s, subs, a)

    html(f"<div style='font-size:1.15rem;font-weight:700;line-height:1.3'>{esc(s['title'])}</div>"
         f"<div style='margin:6px 0 2px'>{chip(icon(STATUS_ICON[shown], size='1em') + ' ' + STATUS_TEXT[shown], STATUS_COLOR[shown])} "
         + (neutral_chip(s['phase']) if s.get("phase") else "") + "</div>")
    if status == "blocked":
        st.error(f"Blocked: {s.get('blocked_reason') or ''}", icon=":material/warning:")

    def go(new, reason=None):
        try:
            final = collab.set_status(sid, new, user, reason)
            if final != new:
                st.session_state["flash"] = "Sent to the reviewer — it becomes Done when they approve it."
        except ValueError as e:
            st.session_state["flash_err"] = str(e)
        st.session_state.pop("dlg_block", None)
        st.rerun()

    # ---- status actions
    if can_edit and status != "done":
        with st.container(horizontal=True, gap="small"):
            if status in ("todo", "blocked") and st.button("Start", icon=":material/play_arrow:", key="dlg_start",
                                                           type="primary"):
                go("in_progress")
            if status in ("todo", "in_progress", "blocked"):
                if a["is_group"] and not is_reviewer:
                    if st.button("Submit for review", icon=":material/rate_review:", key="dlg_review",
                                 type="primary" if status == "in_progress" else "secondary"):
                        go("review")
                elif st.button("Mark done", icon=":material/check:", key="dlg_done",
                               type="primary" if status == "in_progress" else "secondary"):
                    go("done")
            if status != "blocked" and st.button("Mark blocked", icon=":material/warning:", key="dlg_block_btn"):
                st.session_state["dlg_block"] = sid
                st.rerun()
        if st.session_state.get("dlg_block") == sid:
            reason = st.text_input("Why is it blocked?", key="dlg_reason", placeholder="e.g. waiting for the ERD")
            if st.button("Save as blocked", key="dlg_block_ok", type="primary"):
                if reason.strip():
                    go("blocked", reason)
                st.error("Say why the step is blocked.")
    elif can_edit and status == "done" and st.button("Reopen", icon=":material/undo:", key="dlg_reopen"):
        go("in_progress")
    if status == "review" and is_reviewer:
        with st.container(horizontal=True, gap="small"):
            if st.button("Approve", icon=":material/check:", key="dlg_ok", type="primary"):
                collab.approve(sid, user)
                st.rerun()
            if st.button("Request changes", icon=":material/undo:", key="dlg_chg"):
                st.session_state["dlg_changes"] = sid
                st.rerun()
        if st.session_state.get("dlg_changes") == sid:
            note = st.text_area("What should change?", key="dlg_note")
            if st.button("Send back", key="dlg_chg_go", type="primary"):
                try:
                    collab.request_changes(sid, user, note)
                    st.session_state.pop("dlg_changes", None)
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

    # ---- edit mode: title, description, owner, hours, finish-by date, depends on
    may_edit_step = a["is_owner"] or s.get("role") in a["my_roles"] or not a["is_group"]
    if st.session_state.get("dlg_edit") == sid:
        deadline = date.fromisoformat(a["deadline"])
        blocked_ids = descendants(sid, subs) | {sid}
        options = {x["id"]: x["title"] for x in sort_steps(subs) if x["id"] not in blocked_ids}
        with st.form(f"dlg_edit_form_{sid}", border=False):
            e_title = st.text_input("Title", s["title"])
            e_desc = st.text_area("What 'done' looks like", s.get("description") or "", height=80)
            roles = [r["name"] for r in a["roles"]]
            e1, e2, e3 = st.columns([2, 1, 1.4]) if roles else (None, *st.columns(2))
            e_role = e1.selectbox("Owner", roles, index=roles.index(s["role"]) if s.get("role") in roles else 0,
                                  format_func=lambda n: f"{n} · {collab.member_map(a['roles']).get(n) or 'open'}") \
                if roles else None
            e_hours = e2.number_input("Hours", 0.5, 80.0, float(s["est_hours"]), 0.5)
            e_due = e3.date_input("Finish by", date.fromisoformat(s["planned_due"]), max_value=deadline)
            e_deps = st.multiselect("Depends on", list(options), default=[d for d in collab.dep_ids(s) if d in options],
                                    format_func=options.get)
            f1, f2 = st.columns(2)
            save = f1.form_submit_button("Save step", icon=":material/save:", type="primary", width="stretch")
            cancel = f2.form_submit_button("Cancel", width="stretch")
        if cancel:
            st.session_state.pop("dlg_edit", None)
            st.rerun()
        if save:
            by_id = {x["id"]: x for x in subs}
            latest = max((date.fromisoformat(by_id[d]["planned_due"]) for d in e_deps), default=None)
            if not e_title.strip():
                st.error("The step needs a title.")
            elif latest and e_due <= latest:
                st.error(f"Finish by must be after {latest:%a %d %b} — the last step it depends on is due then.")
            elif e_due > deadline:
                st.error(f"Finish by must be on or before the deadline ({deadline:%a %d %b}).")
            else:
                db.update_step(sid, e_title.strip(), e_desc.strip(), e_role, e_hours, e_due, list(e_deps))
                moved = db.enforce_dependencies(a["id"])             # steps that wait for this one move with it
                collab.log(a["id"], user, f"edited the step “{e_title.strip()}”")
                st.session_state.pop("dlg_edit", None)
                st.session_state["flash"] = f"Saved “{e_title.strip()}”." + (f" {moved}." if moved else "")
                st.rerun()
        return

    # ---- details
    due = date.fromisoformat(s["planned_due"])
    rows = [("What 'done' looks like", esc(s.get("description") or "—")),
            ("Owner", f"{avatar(owner, s.get('role'))} {esc(owner)}" + (f" · {esc(s['role'])}" if s.get("role") else "")),
            ("Due", f"{esc(semester.deadline_text(due, assignment_semester(a, user)))} {due_chip(s)}"),
            ("Estimated", f"{s['est_hours']:g} h")]
    html("<div style='margin-top:10px'>" + "".join(
        f"<div style='display:flex;gap:12px;padding:5px 0;border-top:1px solid {c['border']};font-size:0.88rem'>"
        f"<span class='stm-muted' style='min-width:150px'>{k}</span><span>{v}</span></div>" for k, v in rows) + "</div>")

    if s.get("kind") == "turnitin":
        turnitin_panel(a, s, can_edit)
    elif s.get("kind") == "submit":
        submit_panel(a)

    by_id = {x["id"]: x for x in subs}

    def dep_line(x):
        st_ = shown_status(x, subs, a)
        return (f"<div style='padding:3px 0;font-size:0.86rem'>{icon(STATUS_ICON[st_], STATUS_COLOR[st_], '1em')} "
                f"{esc(x['title'])} <span class='stm-muted'>· {esc(STATUS_TEXT[st_])} · "
                f"{esc(collab.owner_of_step(x, a, a['roles']))}</span></div>")

    deps = [by_id[d] for d in collab.dep_ids(s) if d in by_id]
    unlocks = [x for x in subs if sid in collab.dep_ids(x)]
    d1, d2 = st.columns(2)
    d1.markdown("**Depends on**<br>" + ("".join(dep_line(x) for x in deps) or
                                         "<span class='stm-muted'>Nothing — can start any time</span>"),
                unsafe_allow_html=True)
    d2.markdown("**Unlocks**<br>" + ("".join(dep_line(x) for x in unlocks) or
                                      "<span class='stm-muted'>No step waits for this one</span>"),
                unsafe_allow_html=True)

    # ---- comments
    st.markdown("**Comments**")
    comments_thread(s, title=False)

    # ---- more actions
    with st.container(horizontal=True, gap="small"):
        if (a["is_owner"] or s.get("role") in a["my_roles"]) and status != "done" and s["est_hours"] >= 1 and \
                st.button("Break down further", icon=":material/call_split:", key="dlg_split"):
            with st.spinner("AI is splitting the step — this usually takes under a minute" if llm_available()
                            else "Splitting the step…"):
                new, how, err = break_down_step(s, a["title"], a.get("description") or "")
            db.replace_subtask(sid, new)
            collab.log(a["id"], user, f"split “{s['title']}” into {len(new)} steps")
            st.session_state["flash"] = (f"Split “{s['title']}” into {len(new)} steps"
                                         + (f" (AI · {how})." if how != "rules" else
                                            f" of equal size (AI unavailable{': ' + err if err else ''})."))
            close_step()
            st.rerun()
        if may_edit_step and st.button("Edit step", icon=":material/edit:", key="dlg_edit_btn", type="primary"):
            st.session_state["dlg_edit"] = sid
            st.rerun()
        if a["is_owner"] and st.button("Edit assignment", icon=":material/edit_note:", key="dlg_edit_a"):
            close_step()
            st.session_state["edit_aid"] = a["id"]
            st.rerun()
    if a["is_group"] and is_leader and a["roles"]:
        names = [r["name"] for r in a["roles"]]
        r1, r2 = st.columns([3, 1], vertical_alignment="bottom")
        to = r1.selectbox("Reassign to", names, index=names.index(s["role"]) if s.get("role") in names else 0,
                          key="dlg_role", format_func=lambda n: f"{n} · {collab.member_map(a['roles']).get(n) or 'open'}")
        if r2.button("Reassign", icon=":material/swap_horiz:", key="dlg_reassign", width="stretch",
                     disabled=to == s.get("role")):
            collab.reassign_step(sid, to, user)
            st.rerun()


def comments_thread(s: dict, title: bool = True):
    """Comments under a step: @username mentions notify that member; links are fine, no file uploads."""
    if title:
        st.markdown(f"**{s['title']}**")
    for cm in collab.list_comments(s["id"]):
        st.caption(f"{cm['username']} · {cm['created_at'][:16].replace('T', ' ')}")
        st.markdown(cm["body"])                       # markdown: links work, raw HTML is not rendered
    if not collab.list_comments(s["id"]):
        st.caption("No comments yet.")
    with st.form(f"cm_{s['id']}", clear_on_submit=True, border=False):
        body = st.text_area("Add a comment", placeholder="Type @username to notify a teammate. Links are fine.",
                            label_visibility="collapsed")
        if st.form_submit_button("Post", icon=":material/send:"):
            try:
                collab.add_comment(s["id"], user, body)
                st.rerun()
            except ValueError as e:
                st.error(str(e))


PHASE_ORDER = ["Prepare", "Design", "Implementation", "Documentation & presentation"]


def sort_steps(steps: list[dict]) -> list[dict]:
    """Phase order first, then finish-by date (then the plan order)."""
    seen = list(dict.fromkeys(x.get("phase") or "Other" for x in steps))
    order = PHASE_ORDER + [p for p in seen if p not in PHASE_ORDER]
    return sorted(steps, key=lambda x: (order.index(x.get("phase") or "Other"), x["planned_due"], x["seq"]))


def descendants(sid: int, steps: list[dict]) -> set:
    """Steps that (directly or indirectly) wait for this one — they can't become its prerequisites (no cycles)."""
    out, todo = set(), [sid]
    while todo:
        cur = todo.pop()
        for x in steps:
            if cur in collab.dep_ids(x) and x["id"] not in out:
                out.add(x["id"])
                todo.append(x["id"])
    return out


def close_edit():
    st.session_state.pop("edit_aid", None)


@st.dialog("Edit assignment", width="large", on_dismiss=close_edit)
def edit_dialog(a: dict):
    """Details and team. Steps are edited one at a time in their own dialog; the bulk table is 'Advanced'."""
    aid = a["id"]
    st.caption("Steps are edited one at a time — click a step.")
    tabs = st.tabs(["Details"] + (["Team"] if a["is_group"] else []))
    with tabs[0], st.form(f"ed_details_{aid}", border=False):
        title = st.text_input("Title", a["title"])
        module = st.text_input("Module", a["module"] or "")
        d1, d2 = st.columns(2)
        start_date = d1.date_input("Assignment date (start)", start_of(a))
        old_deadline = date.fromisoformat(a["deadline"])
        deadline = d2.date_input("Deadline", old_deadline, min_value=min(old_deadline, today),
                                 help="Changing it recalculates the mini-deadlines of the unfinished steps.")
        d2.caption(semester.deadline_text(deadline, assignment_semester(a, user)))
        tii_url = st.text_input("Turnitin submission link (optional)", a.get("turnitin_url") or "",
                                placeholder=turnitin.DEFAULT_URL,
                                help="For modules with their own Turnitin area. Empty = the default APU LMS link.")
        if st.form_submit_button("Save details", icon=":material/save:", type="primary"):
            if not title.strip():
                st.error("The assignment needs a title.")
            elif start_date >= deadline:
                st.error("The assignment date must be before the deadline.")
            else:
                db.update_details(aid, title.strip(), module.strip(), start_date, deadline,
                                  "manual" if deadline != old_deadline else None, turnitin_url=tii_url)
                moved = db.reschedule_open_steps(aid) if (deadline != old_deadline or start_date != start_of(a)) else ""
                st.session_state["flash"] = f"Saved '{title.strip()}'." + (f" {moved}." if moved else "")
                close_edit()
                st.rerun()
    if a["is_group"]:
        with tabs[1]:
            st.caption("Rename a role, put a member's username next to it, add a row for a new member, or select a "
                       "row and press Delete to remove it. Steps stay with their role.")
            team = st.data_editor(
                pd.DataFrame([{"old": r["name"], "role": r["name"], "member": r["member"] or ""} for r in a["roles"]],
                             columns=["old", "role", "member"]),
                column_config={"old": None, "role": st.column_config.TextColumn("Role", required=True),
                               "member": st.column_config.TextColumn("Member (username)")},
                num_rows="dynamic", hide_index=True, width="stretch", key=f"ed_team_{aid}")
            chips = member_chips([m.strip().lower() for m in team["member"].tolist()
                                  if isinstance(m, str) and m.strip() and m.strip().lower() != user["username"]])
            if chips:
                html(chips)
            if st.button("Save team", icon=":material/group:", type="primary", key=f"ed_team_save_{aid}"):
                new_roles, renamed = [], {}
                for t in team.to_dict("records"):
                    name = str(t.get("role") or "").strip()
                    if not name or name.lower() in {x["name"].lower() for x in new_roles}:
                        continue
                    member = t.get("member")
                    new_roles.append({"name": name, "member": member.strip().lower() if isinstance(member, str) else ""})
                    if isinstance(t.get("old"), str) and t["old"] != name:
                        renamed[t["old"]] = name
                db.replace_roles(aid, new_roles)
                for old, new in renamed.items():                    # keep steps attached to a renamed role
                    db.rename_role_in_steps(aid, old, new)
                before = {r["name"]: r["member"] for r in a["roles"]}
                for r in new_roles:                                 # tell people who got a role
                    if r["member"] and before.get(renamed.get(r["name"], r["name"])) != r["member"] and \
                            before.get(r["name"]) != r["member"]:
                        collab.notify(r["member"], "assigned", f"You are now {r['name']} in “{a['title']}”", aid,
                                      actor=user)
                collab.log(aid, user, "updated the team")
                st.session_state["flash"] = "Team saved."
                close_edit()
                st.rerun()

    with st.expander("Advanced: edit all steps as a table", icon=":material/table:"):
        roles = [r["name"] for r in a["roles"]]
        steps = sort_steps(a["subtasks"])
        df = pd.DataFrame([{"id": x["id"], "title": x["title"], "role": x.get("role"), "est_hours": x["est_hours"],
                            "planned_due": date.fromisoformat(x["planned_due"])} for x in steps],
                          columns=["id", "title", "role", "est_hours", "planned_due"])
        edited = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch", key=f"ed_bulk_{aid}",
                                column_config={
                                    "id": None,
                                    "title": st.column_config.TextColumn("Step", required=True, width="large"),
                                    "role": (st.column_config.SelectboxColumn("Who", options=roles) if roles
                                             else None),
                                    "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80,
                                                                               step=0.5, required=True),
                                    "planned_due": st.column_config.DateColumn("Finish by", format="ddd DD MMM")})
        if st.button("Save the table", icon=":material/save:", key=f"ed_bulk_save_{aid}"):
            by_id = {x["id"]: x for x in a["subtasks"]}
            rows, hours_changed = [], False
            for r in edited.dropna(subset=["title", "est_hours"]).to_dict("records"):
                old = by_id.get(int(r["id"])) if r.get("id") == r.get("id") and r.get("id") is not None else None
                due = r.get("planned_due")
                due = pd.Timestamp(due).date() if due is not None and due == due else date.fromisoformat(a["deadline"])
                role = r.get("role") if isinstance(r.get("role"), str) else None
                hours_changed |= old is None or float(old["est_hours"]) != float(r["est_hours"])
                rows.append({"id": old["id"] if old else None, "title": str(r["title"]).strip(),
                             "description": (old or {}).get("description") or "", "est_hours": float(r["est_hours"]),
                             "role": role, "status": (old or {}).get("status") or "todo",
                             "phase": (old or {}).get("phase") or guess_phase(str(r["title"])), "planned_due": due})
            if not rows:
                st.error("Keep at least one step.")
            else:
                removed = len(by_id) - sum(1 for r in rows if r["id"])
                before = {x["id"]: x["planned_due"] for x in a["subtasks"] if x["status"] != "done"}
                db.update_assignment(aid, a["title"], a["module"] or "", date.fromisoformat(a["deadline"]), rows)
                if hours_changed or removed:
                    db.reschedule_open_steps(aid)
                else:
                    db.enforce_dependencies(aid)
                after = {x["id"]: x["planned_due"] for x in db.list_subtasks(aid) if x["status"] != "done"}
                moved = moved_summary({k: v for k, v in before.items() if k in after}, after)
                st.session_state["flash"] = "Steps saved." + (f" {moved}." if moved else "")
                close_edit()
                st.rerun()


def due_chip(s: dict) -> str:
    due = date.fromisoformat(s["planned_due"])
    if s["status"] == "done":
        when = date.fromisoformat(s["completed_at"][:10]).strftime("%d %b") if s.get("completed_at") else ""
        return chip(f"Done {when}".strip(), c["muted"])
    if due < today:
        n = (today - due).days
        return chip(f"{n} day{'s' if n != 1 else ''} late", risk_color("High"))
    if (due - today).days <= 2:                                  # due within 2 days: amber
        return chip("Today" if due == today else "Tomorrow" if (due - today).days == 1 else f"{due:%a %d %b}",
                    risk_color("Medium"))
    return neutral_chip(f"{due:%a %d %b}")


def why_line(a: dict) -> str | None:
    r = a["risk"]
    if r["level"] not in ("High", "Medium"):
        return None
    if r["days_left"] < 0:
        return "the deadline has passed and some of your steps are not done."
    hours_available = max(r["days_left"], 0) * (user.get("daily_hours") or 3)
    text = {
        "student": (f"your study-habit profile — the ML model predicts <b>{user['risk_level']}</b> deadline risk "
                    "for you" if user.get("risk_level")
                    else "no study-habit profile yet, so an average risk is assumed (fill in My profile)"),
        "urgency": f"{r['remaining_h']:g} h of work left vs about {hours_available:g} h of study time",
        "behind": f"{r['behind']} step(s) past their mini-deadline",
    }
    # biggest contributor first; each part is its share of the 0-1 risk score
    ranked = sorted(r["parts"].items(), key=lambda kv: kv[1], reverse=True)
    reasons = [f"{text[k]} (+{v:.2f})" for k, v in ranked if v >= 0.05]
    return f"<b>Why ({r['level']}, score {r['score']:.2f}):</b> " + " · ".join(reasons) + "."


for rank, a in enumerate(shown, start=1):
    r = a["risk"]
    subs, mine = a["subtasks"], a["mine"]
    done = sum(1 for s in mine if s["status"] == "done")
    member_of = {x["name"]: x["member"] for x in a["roles"]}
    partial = bool(a["my_roles"]) and len(mine) < len(subs)
    deadline = date.fromisoformat(a["deadline"])
    is_open = open_cards.get(a["id"], rank <= 2)

    team_left = f"Team: {a['team']['done']} of {a['team']['total']} steps"
    part_chip = (f"{chip('Your part is done', risk_color('Low'))} {neutral_chip(team_left)}"
                 if a["part_done"] else "")
    tii_over = turnitin.status(a)["over"] if r["level"] != "Done" else []     # amber: above the Turnitin target
    tii_warning = (chip(f"Turnitin {tii_over[0][1]['similarity']:g}% > {turnitin.target_of(a):g}%",
                        risk_color("Medium")) if tii_over else "")
    due_text = (f"Due {due_label(a, user)}" + ("" if r["level"] == "Done" else
                                               f" · {days_text(r['days_left']).replace('due ', '')}"))
    chips = (f"<span class='stm-muted' style='font-weight:600'>#{rank}</span> {module_badge(a['module'])} "
             f"{risk_pill(r['level'])} {neutral_chip(due_text)}"
             + (f" {estimated_chip()}" if is_estimated(a) else "")
             + (f" {tii_warning}" if tii_warning else "")
             + (f" {neutral_chip('Group' + ('' if a['is_owner'] else ' · shared by ' + a['owner']))}"
                if a["is_group"] else "")
             + (f" {part_chip}" if part_chip else ""))

    with st.container(border=True, key=f"acc-{r['level']}-{a['id']}"):
        if not is_open:                                            # compact row
            left, right = st.columns([12, 1], vertical_alignment="center")
            left.markdown(
                f"<div style='display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;justify-content:space-between'>"
                f"<div style='display:flex;gap:8px;align-items:center;flex-wrap:wrap'>"
                f"<span class='stm-muted' style='font-weight:600'>#{rank}</span>{module_badge(a['module'])}"
                f"<span style='font-weight:650'>{esc(a['title'])}</span></div>"
                f"<div style='display:flex;gap:12px;align-items:center'>{risk_pill(r['level'])}"
                f"<span class='stm-muted'>Due {due_label(a, user)}</span>"
                + (f" {estimated_chip()}" if is_estimated(a) else "") +
                f"<div style='width:70px'>{bar(r['progress'])}</div>"
                f"<span class='stm-muted'>{done} / {len(mine)}</span></div></div>", unsafe_allow_html=True)
            if right.button("", icon=":material/expand_more:", key=f"open_{a['id']}", type="tertiary",
                            help="Show steps"):
                open_cards[a["id"]] = True
                st.rerun()
            continue

        top, b_edit, b_more, b_fold = st.columns([8.2, 1.8, 0.9, 0.7], vertical_alignment="top")
        top.markdown(f"<div style='display:flex;gap:6px;align-items:center;flex-wrap:wrap'>{chips}</div>"
                     f"<div style='font-size:1.08rem;font-weight:700;margin-top:6px'>{esc(a['title'])}</div>",
                     unsafe_allow_html=True)
        if a["is_owner"]:
            if b_edit.button("Edit", icon=":material/edit:", key=f"edit_btn_{a['id']}", width="stretch"):
                st.session_state.pop("open_step", None)
                st.session_state["edit_aid"] = a["id"]
                st.rerun()
            with b_more.popover("", icon=":material/more_horiz:", width="stretch"):
                # Testing helper: finish every step at once, but leave the Turnitin check and the submission step
                # open so the Turnitin checkpoint (record a result -> Submit unlocks) can be tried straight away.
                gated = [x for x in subs if x.get("kind") in ("turnitin", "submit")]
                open_ = [x for x in subs if x["status"] != "done" and x.get("kind") not in ("turnitin", "submit")]
                if st.button("Mark all as done", icon=":material/done_all:", key=f"all_done_{a['id']}",
                             width="stretch", disabled=not open_,
                             help="Marks every step done except the Turnitin check and the submission step."):
                    for x in open_:
                        db.set_subtask_status(x["id"], True)
                    collab.log(a["id"], user, f"marked {len(open_)} steps as done")
                    st.session_state["flash"] = (f"Marked {len(open_)} steps as done."
                                                 + (" The Turnitin check and the submission step are still open — "
                                                    "record a Turnitin result to unlock Submit." if gated else ""))
                    st.rerun()
                if st.button("Mark all as not done", icon=":material/remove_done:", key=f"all_undo_{a['id']}",
                             width="stretch", disabled=not any(x["status"] == "done" for x in subs)):
                    for x in subs:
                        if x["status"] == "done":
                            db.set_subtask_status(x["id"], False)
                    collab.log(a["id"], user, "reopened all steps")
                    st.session_state["flash"] = "All steps are open again."
                    st.rerun()
                st.divider()
                st.write("Delete this assignment and its steps"
                         + (" for the whole team?" if a["roles"] and any(x["member"] for x in a["roles"]) else "?"))
                if st.button("Delete", icon=":material/delete:", key=f"del_{a['id']}", type="primary"):
                    db.delete_assignment(a["id"])
                    st.rerun()
        if b_fold.button("", icon=":material/expand_less:", key=f"fold_{a['id']}", type="tertiary",
                         help="Hide steps"):
            open_cards[a["id"]] = False
            st.rerun()

        # one short meta line: "Your part: 0 of 6 steps · 14 h left · You: Project Manager"
        meta = (f"{'Your part: ' if a['is_group'] else ''}{done} of {len(mine)} steps · {r['remaining_h']:g} h left"
                + (f" · You: {', '.join(sorted(a['my_roles']))}" if a["my_roles"] else "")
                + (f" · {team_left}" if a["is_group"] else ""))
        html(f"<div style='display:flex;justify-content:space-between;gap:10px;font-size:0.8rem;margin:2px 0 5px'>"
             f"<span><b>{r['progress']:.0%}</b> complete</span><span class='stm-muted stm-ellipsis'>{esc(meta)}</span>"
             f"</div>" + bar(r["progress"], height=6))
        if why := why_line(a):
            html(f"<div class='stm-why' style='margin-top:8px'>{icon('info', size='1em')} {why}</div>")

        steps_shown = sort_steps(subs if (scope == "team" or not a["is_group"]) else mine)
        if not steps_shown:
            html("<div class='stm-muted' style='font-size:0.85rem;padding:6px 0'>No steps of yours here — switch to "
                 "Whole team to see the others.</div>")
        grouped = any(s.get("phase") for s in steps_shown)
        can_add = a["is_owner"] or bool(a["my_roles"])
        phases = list(dict.fromkeys(s.get("phase") or "Other" for s in steps_shown)) if grouped else [None]
        for ph in phases:
            in_phase = [x for x in steps_shown if not grouped or (x.get("phase") or "Other") == ph]
            if grouped:                                                    # phase as a group header
                html(f"<div class='stm-phase'><span>{esc(ph)}</span><span class='stm-muted'>"
                     f"{sum(x['status'] == 'done' for x in in_phase)} of {len(in_phase)} done</span></div>")
            for s in in_phase:
                step_row(a, s, subs)
            if can_add:
                add_step_form(a, ph if grouped else None)

        if not a["is_owner"]:
            html(f"<div class='stm-muted' style='font-size:0.75rem;margin-top:4px'>Only {esc(a['owner'])} (who created "
                 "it) can edit or delete this assignment. You can update and split the steps of your own role.</div>")

if aid_ := st.session_state.get("edit_aid"):
    a_ = next((a for a in items if a["id"] == aid_ and a["is_owner"]), None)
    if a_:
        edit_dialog(a_)
    else:
        close_edit()
elif sid := st.session_state.get("open_step"):
    found = next(((a, x) for a in items for x in a["subtasks"] if x["id"] == sid), None)
    if found:
        step_dialog(*found)
    else:
        close_step()
