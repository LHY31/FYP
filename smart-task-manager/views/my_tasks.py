from datetime import date

import pandas as pd
import streamlit as st

from core import clock, db
from core.llm import break_down_step, llm_available
from core.scheduler import schedule
from core.templates import guess_phase
from core.ui import (due_label, estimated_chip, is_estimated, esc, bar, chip, colors, current_user, days_text, empty_state, html, icon, load_overview,
                     module_badge, neutral_chip, onboarding_nudge, page_header, risk_color, risk_pill, start_of)

user = current_user()
c = colors()
page_header("My tasks", "Ranked by priority — deadline risk plus how close the deadline is. Tick steps as you finish them.",
            action=("New assignment", "views/new_assignment.py", ":material/add:"))
if msg := st.session_state.pop("flash", None):
    st.success(msg, icon=":material/check_circle:")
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
shown = [a for a in items if FILTERS[choice][1](a)]
if not shown:
    html("<div class='stm-muted' style='padding:18px 4px'>No assignments match this filter.</div>")


def toggle(sid):
    db.set_subtask_status(sid, st.session_state[f"chk_{sid}"])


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
        df = pd.DataFrame([{"id": s["id"], "done": s["status"] == "done", "title": s["title"],
                            "description": s.get("description") or "", "est_hours": s["est_hours"],
                            "planned_due": date.fromisoformat(s["planned_due"]), "role": s.get("role"),
                            "phase": s.get("phase")}
                           for s in a["subtasks"]])
        config = {
            "id": None,
            "done": st.column_config.CheckboxColumn("Done", width="small"),
            "title": st.column_config.TextColumn("Step", required=True, width="medium"),
            "description": st.column_config.TextColumn("What 'done' looks like", width="large"),
            "est_hours": st.column_config.NumberColumn("Hours", min_value=0.5, max_value=80, step=0.5, required=True),
            "planned_due": st.column_config.DateColumn("Finish by", format="ddd DD MMM"),
            "role": (st.column_config.SelectboxColumn("Role", options=roles) if roles else None),
            "phase": st.column_config.TextColumn("Phase", width="small"),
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
                         "status": "done" if bool(val(r, "done", False)) else "todo",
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
    if due == today:
        return chip("Today", c["primary"])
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

        right_text = (f"Your part: {done} of {len(mine)} steps · {r['remaining_h']:g} h left" if partial
                      else f"{r['remaining_h']:g} h left")
        html(f"<div style='display:flex;justify-content:space-between;font-size:0.8rem;margin:2px 0 5px'>"
             f"<span><b>{r['progress']:.0%}</b> complete</span><span class='stm-muted'>{right_text}</span></div>"
             + bar(r["progress"], height=6))
        extra = [f"Started {start_of(a):%d %b}"]
        if r["level"] != "Done":
            extra.append(f"priority score {a['priority']:.2f}")
        if partial:
            team_h = sum(s["est_hours"] for s in subs) or 1
            extra.append(f"whole team {sum(s['est_hours'] for s in subs if s['status'] == 'done') / team_h:.0%} done")
        if a["my_roles"]:
            extra.append("your role: " + ", ".join(sorted(a["my_roles"])))
        html(f"<div class='stm-muted' style='font-size:0.75rem;margin-top:6px'>{' · '.join(extra)}</div>")
        if why := why_line(a):
            html(f"<div class='stm-why' style='margin-top:8px'>{icon('info', size='1em')} {why}</div>")

        if st.session_state.get(f"editing_{a['id']}"):
            edit_form(a)
            continue

        grouped = any(s.get("phase") for s in subs)
        last_phase = None
        for s in subs:
            if grouped and (s.get("phase") or "Other") != last_phase:      # phase as a group header
                last_phase = s.get("phase") or "Other"
                in_phase = [x for x in subs if (x.get("phase") or "Other") == last_phase]
                html(f"<div class='stm-phase'><span>{esc(last_phase)}</span><span class='stm-muted'>"
                     f"{sum(x['status'] == 'done' for x in in_phase)} of {len(in_phase)} done</span></div>")
            col_cb, col_role, col_h, col_due, col_split = st.columns([6, 2.4, 0.7, 1.5, 0.45],
                                                                     vertical_alignment="center")
            is_done = s["status"] == "done"
            col_cb.checkbox(f"~~{s['title']}~~" if is_done else s["title"], value=is_done, key=f"chk_{s['id']}",
                            on_change=toggle, args=(s["id"],), help=s.get("description") or None)
            if s.get("role"):
                who = "you" if s["role"] in a["my_roles"] else (member_of.get(s["role"]) or "unassigned")
                short_role = s["role"].split(" — ")[0] if len(s["role"]) > 22 else s["role"]
                col_role.markdown(neutral_chip(f"{short_role} · {who}"), unsafe_allow_html=True)
            col_h.markdown(f"<div class='stm-muted' style='text-align:right'>{s['est_hours']:g} h</div>",
                           unsafe_allow_html=True)
            col_due.markdown(f"<div style='text-align:right'>{due_chip(s)}</div>", unsafe_allow_html=True)
            # the creator can split any step; a teammate can split the steps of their own role
            if (a["is_owner"] or s.get("role") in a["my_roles"]) and not is_done and s["est_hours"] >= 1 and \
                    col_split.button("", icon=":material/call_split:", key=f"split_{s['id']}", type="tertiary",
                                     help="Break down further — split this step into 2–6 smaller steps "
                                          "(same role, same total hours)"):
                with st.spinner("AI is splitting the step — this usually takes under a minute" if llm_available()
                                else "Splitting the step…"):
                    new, how, err = break_down_step(s, a["title"], a.get("description") or "")
                db.replace_subtask(s["id"], new)
                st.session_state["flash"] = (f"Split “{s['title']}” into {len(new)} steps"
                                             + (f" (AI · {how})." if how != "rules" else
                                                f" of equal size (AI unavailable{': ' + err if err else ''})."))
                st.rerun()

        if not a["is_owner"]:
            html(f"<div class='stm-muted' style='font-size:0.75rem;margin-top:4px'>Only {esc(a['owner'])} (who created "
                 "it) can edit or delete this assignment. Anyone in the team can tick steps and split the steps of their "
                 "own role.</div>")
