from datetime import date

import pandas as pd
import streamlit as st

from core import clock, collab, db, semester
from core.llm import break_down_step, llm_available
from core.scheduler import schedule
from core.templates import guess_phase
from core.ui import (assignment_semester, due_label, estimated_chip, is_estimated, esc, bar, chip, colors, current_user, days_text, empty_state, html, icon, load_overview,
                     module_badge, neutral_chip, onboarding_nudge, page_header, risk_color, risk_pill, start_of)

user = current_user()
c = colors()
page_header("My tasks", "Ranked by priority — deadline risk plus how close the deadline is. Update each step's status as you work.",
            action=("New assignment", "views/new_assignment.py", ":material/add:"))
if msg := st.session_state.pop("flash", None):
    st.success(msg, icon=":material/check_circle:")
if msg := st.session_state.pop("flash_err", None):
    st.error(msg, icon=":material/error:")
onboarding_nudge(user)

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
        st.markdown(avatar(owner, s.get("role")) + due_chip(s), unsafe_allow_html=True, width="content")


def close_step():
    for k in ("open_step", "dlg_block", "dlg_changes"):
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

    # ---- details
    due = date.fromisoformat(s["planned_due"])
    rows = [("What 'done' looks like", esc(s.get("description") or "—")),
            ("Owner", f"{avatar(owner, s.get('role'))} {esc(owner)}" + (f" · {esc(s['role'])}" if s.get("role") else "")),
            ("Due", f"{esc(semester.deadline_text(due, assignment_semester(a, user)))} {due_chip(s)}"),
            ("Estimated", f"{s['est_hours']:g} h")]
    html("<div style='margin-top:10px'>" + "".join(
        f"<div style='display:flex;gap:12px;padding:5px 0;border-top:1px solid {c['border']};font-size:0.88rem'>"
        f"<span class='stm-muted' style='min-width:150px'>{k}</span><span>{v}</span></div>" for k, v in rows) + "</div>")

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
        if a["is_owner"] and st.button("Edit assignment", icon=":material/edit:", key="dlg_edit"):
            st.session_state[f"editing_{a['id']}"] = True
            st.session_state.setdefault("mt_open", {})[a["id"]] = True
            close_step()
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


def edit_form(a):
    """Edit title / module / dates / team / steps of a saved assignment (creator only)."""
    roles = [r["name"] for r in a["roles"]]
    with st.form(f"edit_{a['id']}"):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        title = c1.text_input("Title", a["title"])
        module = c2.text_input("Module", a["module"] or "")
        start_date = c3.date_input("Assignment date", start_of(a))
        old_deadline = date.fromisoformat(a["deadline"])
        deadline = c4.date_input("Deadline", old_deadline, min_value=min(old_deadline, clock.today()))
        if a["is_group"]:
            st.markdown("**:material/group: Team** — rename roles, add rows, or put a member's username next to a role")
            team = st.data_editor(
                pd.DataFrame([{"old": r["name"], "role": r["name"], "member": r["member"] or ""} for r in a["roles"]],
                             columns=["old", "role", "member"]),
                column_config={"old": None, "role": st.column_config.TextColumn("Role name", required=True),
                               "member": st.column_config.TextColumn("Member username")},
                num_rows="dynamic", hide_index=True, width="stretch", key=f"team_{a['id']}")
            st.caption("New role names can be picked for steps after you save once.")
        title_of = {s["id"]: s["title"] for s in a["subtasks"]}
        df = pd.DataFrame([{"id": s["id"], "status": s["status"], "title": s["title"],
                            "description": s.get("description") or "", "est_hours": s["est_hours"],
                            "planned_due": date.fromisoformat(s["planned_due"]), "role": s.get("role"),
                            "phase": s.get("phase"),
                            "after": [title_of[d] for d in collab.dep_ids(s) if d in title_of]}
                           for s in a["subtasks"]])
        config = {
            "id": None,
            "status": st.column_config.SelectboxColumn("Status", options=list(collab.STATUSES), disabled=True,
                                                       width="small", help="Change the status in the step list"),
            "title": st.column_config.TextColumn("Step", required=True, width="medium"),
            "description": st.column_config.TextColumn("What 'done' looks like", width="large"),
            "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True),
            "planned_due": st.column_config.DateColumn("Finish by", format="ddd DD MMM"),
            "role": (st.column_config.SelectboxColumn("Role", options=roles) if roles else None),
            "phase": st.column_config.TextColumn("Phase", width="small"),
            "after": st.column_config.MultiselectColumn("After (waits for)", options=list(title_of.values()),
                                                        width="medium"),
        }
        edited = st.data_editor(df, column_config=config, num_rows="dynamic", hide_index=True,
                                width="stretch", key=f"ed_{a['id']}")
        resched = st.checkbox("Recalculate the mini-deadlines of unfinished steps (recommended if you changed the "
                              "deadline or the hours)", value=True)
        st.caption("Add a step in the empty last row; select a row and press Delete to remove it.")
        b1, b2 = st.columns(2)
        save = b1.form_submit_button("Save changes", icon=":material/save:", type="primary", width="stretch")
        cancel = b2.form_submit_button("Cancel", width="stretch")

    if cancel:
        st.session_state[f"editing_{a['id']}"] = False
        st.rerun()
    if save:
        edited = edited.dropna(subset=["title", "est_hours"])
        edited = edited[edited["title"].astype(str).str.strip() != ""]
        if not title.strip() or edited.empty:
            st.error("The assignment needs a title and at least one step.")
            return
        if start_date >= deadline:
            st.error("The assignment date must be before the deadline.")
            return
        def val(r, k, default=None):
            v = r.get(k)
            return default if v is None or (not isinstance(v, (list, dict)) and pd.isna(v)) else v

        rows = []
        for r in edited.to_dict("records"):
            due = val(r, "planned_due")
            rows.append({"id": int(val(r, "id")) if val(r, "id") is not None else None,
                         "title": str(r["title"]).strip(), "description": val(r, "description", ""),
                         "est_hours": float(r["est_hours"]), "role": val(r, "role"), "phase": val(r, "phase"),
                         "status": val(r, "status", "todo") or "todo",
                         "after": list(r.get("after")) if isinstance(r.get("after"), (list, tuple)) or
                         hasattr(r.get("after"), "tolist") else [],
                         # new rows without a date default to the deadline
                         "planned_due": pd.Timestamp(due).date() if due is not None else deadline})
        if a["is_group"]:
            new_roles, renamed = [], {}
            for t in team.to_dict("records"):
                name = str(val(t, "role", "")).strip()
                if not name or name.lower() in {x["name"].lower() for x in new_roles}:
                    continue
                new_roles.append({"name": name, "member": str(val(t, "member", "")).strip().lower()})
                if val(t, "old") and t["old"] != name:
                    renamed[t["old"]] = name
            for r in rows:                              # keep steps attached to a renamed role
                r["role"] = renamed.get(r["role"], r["role"])
            db.replace_roles(a["id"], new_roles)
        if any(r["phase"] for r in rows):            # a step added here gets a phase like the others
            for r in rows:
                r["phase"] = r["phase"] or guess_phase(r["title"], r["description"] or "")
        todo = [r for r in rows if r["status"] != "done"]
        if resched and todo:
            for r, p in zip(todo, schedule(todo, deadline, start=max(start_date, clock.today()))):
                r["planned_due"] = p["planned_due"]
        db.update_assignment(a["id"], title.strip(), module.strip(), deadline, rows, start_date=start_date,
                             deadline_source="manual" if deadline != old_deadline else None)
        st.session_state[f"editing_{a['id']}"] = False
        st.session_state["flash"] = f"Updated '{title.strip()}'."
        st.rerun()


today = clock.today()
open_cards = st.session_state.setdefault("mt_open", {})


def due_chip(s: dict) -> str:
    due = date.fromisoformat(s["planned_due"])
    if s["status"] == "done":
        when = date.fromisoformat(s["completed_at"]).strftime("%d %b") if s.get("completed_at") else ""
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
    is_open = open_cards.get(a["id"], rank <= 2) or st.session_state.get(f"editing_{a['id']}", False)

    due_text = (f"Due {due_label(a, user)}" + ("" if r["level"] == "Done" else
                                               f" · {days_text(r['days_left']).replace('due ', '')}"))
    chips = (f"<span class='stm-muted' style='font-weight:600'>#{rank}</span> {module_badge(a['module'])} "
             f"{risk_pill(r['level'])} {neutral_chip(due_text)}"
             + (f" {estimated_chip()}" if is_estimated(a) else "")
             + (f" {neutral_chip('Group' + ('' if a['is_owner'] else ' · shared by ' + a['owner']))}"
                if a["is_group"] else ""))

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
                st.session_state[f"editing_{a['id']}"] = True
                st.rerun()
            with b_more.popover("", icon=":material/more_horiz:", width="stretch"):
                st.write("Delete this assignment and its steps"
                         + (" for the whole team?" if a["roles"] and any(x["member"] for x in a["roles"]) else "?"))
                if st.button("Delete", icon=":material/delete:", key=f"del_{a['id']}", type="primary"):
                    db.delete_assignment(a["id"])
                    st.rerun()
        if b_fold.button("", icon=":material/expand_less:", key=f"fold_{a['id']}", type="tertiary",
                         help="Hide steps"):
            open_cards[a["id"]] = False
            st.session_state[f"editing_{a['id']}"] = False
            st.rerun()

        # one short meta line: "Your part: 0 of 6 steps · 14 h left · You: Project Manager"
        meta = (f"{'Your part: ' if a['is_group'] else ''}{done} of {len(mine)} steps · {r['remaining_h']:g} h left"
                + (f" · You: {', '.join(sorted(a['my_roles']))}" if a["my_roles"] else ""))
        html(f"<div style='display:flex;justify-content:space-between;gap:10px;font-size:0.8rem;margin:2px 0 5px'>"
             f"<span><b>{r['progress']:.0%}</b> complete</span><span class='stm-muted stm-ellipsis'>{esc(meta)}</span>"
             f"</div>" + bar(r["progress"], height=6))
        if why := why_line(a):
            html(f"<div class='stm-why' style='margin-top:8px'>{icon('info', size='1em')} {why}</div>")

        if st.session_state.get(f"editing_{a['id']}"):
            edit_form(a)
            continue

        steps_shown = subs if (scope == "team" or not a["is_group"]) else mine
        if not steps_shown:
            html("<div class='stm-muted' style='font-size:0.85rem;padding:6px 0'>No steps of yours here — switch to "
                 "Whole team to see the others.</div>")
        grouped = any(s.get("phase") for s in steps_shown)
        last_phase = None
        for s in steps_shown:
            if grouped and (s.get("phase") or "Other") != last_phase:      # phase as a group header
                last_phase = s.get("phase") or "Other"
                in_phase = [x for x in steps_shown if (x.get("phase") or "Other") == last_phase]
                html(f"<div class='stm-phase'><span>{esc(last_phase)}</span><span class='stm-muted'>"
                     f"{sum(x['status'] == 'done' for x in in_phase)} of {len(in_phase)} done</span></div>")
            step_row(a, s, subs)

        if not a["is_owner"]:
            html(f"<div class='stm-muted' style='font-size:0.75rem;margin-top:4px'>Only {esc(a['owner'])} (who created "
                 "it) can edit or delete this assignment. You can update and split the steps of your own role.</div>")

if sid := st.session_state.get("open_step"):
    found = next(((a, x) for a in items for x in a["subtasks"] if x["id"] == sid), None)
    if found:
        step_dialog(*found)
    else:
        close_step()
