"""Team page: group progress, members, problems and the activity feed.

The leader (creator) manages the group; members see a read-only version. PRIVACY: only step-level progress,
lateness and workload are shown — never another member's ML risk or profile answers.
"""
from datetime import date, datetime, time as dtime, timedelta

import pandas as pd
import streamlit as st

from core import clock, collab, db, meetings, reports, turnitin
from core.ui import (bar, chip, colors, current_user, due_label, empty_state, esc, html, icon, module_badge,
                     page_header, risk_color)

user = current_user()
c = colors()
page_header("Team", "Your group assignments: who is doing what, what is stuck, and what happened lately.")
if msg := st.session_state.pop("team_flash", None):
    st.success(msg, icon=":material/check_circle:")

groups = [a for a in db.list_assignments(user["id"]) if a["is_group"]]
if not groups:
    empty_state("groups", "No group work yet",
                "Create a group assignment, or join one with the code your leader gives you (sidebar → Join a group).",
                ("New assignment", "views/new_assignment.py", ":material/add:"))
    st.stop()

labels = {a["id"]: f"{a['title']} · " + ("you lead" if a["owner"] == user["username"] else f"led by {a['owner']}")
          for a in groups}
aid = st.selectbox("Group assignment", list(labels), format_func=labels.get, key="team_pick",
                   label_visibility="collapsed")
a = next(x for x in groups if x["id"] == aid)
is_leader = a["owner"] == user["username"]
ov = collab.team_overview(a)
today = clock.today()
people = meetings.members_of(a)
if user["username"] in people and not meetings.availability(user):
    with st.container(horizontal=True, vertical_alignment="center", key="avail_banner"):
        st.warning("Add your free times so meetings fit you.", icon=":material/event_available:", width="stretch")
        st.page_link("views/onboarding.py", label="Add free times", icon=":material/arrow_forward:")

# ---------------- progress vs time ----------------
with st.container(border=True):
    status = (chip("On track", risk_color("Low")) if ov["on_track"] else chip("Behind", risk_color("High")))
    html(f"<div class='stm-section'><span>{module_badge(a['module'])} {esc(a['title'])}</span>{status}</div>"
         f"<div class='stm-muted' style='font-size:0.82rem'>Leader {esc(a['owner'])} · reviewer "
         f"{esc(collab.reviewer_of(a))} · due {esc(due_label(a, user))}</div>")
    p1, p2 = st.columns(2)
    p1.markdown(f"<div style='font-size:0.8rem;margin-top:8px'>Work done <b>{ov['progress']:.0%}</b></div>"
                + bar(ov["progress"], height=8), unsafe_allow_html=True)
    p2.markdown(f"<div style='font-size:0.8rem;margin-top:8px'>Time used <b>{ov['elapsed']:.0%}</b></div>"
                + bar(ov["elapsed"], c["muted"], height=8), unsafe_allow_html=True)
    st.caption("On track = the share of planned hours that is done is not more than 10 points behind the share "
               "of time that has passed.")
    tii = turnitin.status(a)
    if tii["over"]:
        s_, r_ = tii["over"][0]
        st.warning(f"Turnitin: the latest similarity is {r_['similarity']:g}% (target {tii['target']:g}%) on "
                   f"“{s_['title']}”. The submission step stays locked until it is within the target.",
                   icon=":material/warning:")
    elif tii["checks"] and tii["missing"] and date.fromisoformat(a["deadline"]) - today <= timedelta(days=5):
        st.info(f"Turnitin check not recorded yet (target {tii['target']:g}%).", icon=":material/fact_check:")

# ---------------- members (step-level data only) ----------------
with st.container(border=True):
    html("<div class='stm-section'><span>Members</span>"
         f"<span class='stm-muted'>{sum(1 for m in ov['members'] if m['member'])} of {len(ov['members'])} roles "
         "filled</span></div>")
    rows = [{"Role": m["role"], "Member": m["member"] or "— open —",
             "Steps done": f"{m['done']} / {m['total']}", "Hours done": m["hours_done"], "Hours left": m["hours_left"],
             "Late": m["late"], "Blocked": m["blocked"], "In review": m["in_review"],
             "Last activity": (m["last"] or "")[:16].replace("T", " ") or "—"} for m in ov["members"]]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Hours done": st.column_config.NumberColumn(format="%g h"),
                                "Hours left": st.column_config.NumberColumn(format="%g h")})
    if is_leader:
        with st.expander("Manage members, join code and reviewer", icon=":material/manage_accounts:"):
            code = db.ensure_join_code(a["id"])
            base = (st.context.url or "").split("?")[0] if getattr(st.context, "url", None) else ""
            j1, j2 = st.columns([1, 2])
            j1.markdown(f"Join code<br><span style='font-size:1.6rem;font-weight:750;letter-spacing:.18em'>"
                        f"{esc(code)}</span>", unsafe_allow_html=True)
            j2.text_input("Share this link", f"{base}?join={code}", disabled=True,
                          help="Teammates open it (or type the code under Join a group) and pick an open role.")
            st.write("")
            for m in ov["members"]:
                r1, r2, r3 = st.columns([2, 2, 1], vertical_alignment="bottom")
                r1.markdown(f"**{esc(m['role'])}**", unsafe_allow_html=True)
                new = r2.text_input("Member username", m["member"], key=f"rm_{aid}_{m['role']}",
                                    placeholder="open — or type a username", label_visibility="collapsed")
                if new.strip().lower() != m["member"] and r3.button("Save", key=f"rs_{aid}_{m['role']}",
                                                                   width="stretch"):
                    collab.reassign_role(aid, m["role"], new, user)
                    st.session_state["team_flash"] = f"{m['role']} → {new.strip().lower() or 'open'}."
                    st.rerun()
                elif m["member"] and m["member"] != user["username"] and \
                        r3.button("Remove", key=f"rx_{aid}_{m['role']}", width="stretch"):
                    collab.remove_member(aid, m["role"], user)
                    st.session_state["team_flash"] = f"Removed {m['member']} from {m['role']}."
                    st.rerun()
            people = [a["owner"]] + [m["member"] for m in ov["members"] if m["member"] and m["member"] != a["owner"]]
            cur = collab.reviewer_of(a)
            rv = st.selectbox("Who reviews steps that are Ready for review?", people,
                              index=people.index(cur) if cur in people else 0, key=f"rv_{aid}")
            if rv != cur and st.button("Save reviewer", key=f"rvs_{aid}"):
                collab.set_reviewer(aid, rv, user)
                st.session_state["team_flash"] = f"{rv} now reviews the steps."
                st.rerun()

# ---------------- contribution matrix (leader / reviewer: everyone; members: their own row) ----------------
with st.container(border=True):
    see_all = reports.can_see_all(a, user["username"])
    html("<div class='stm-section'><span>Contribution matrix</span><span class='stm-muted'>"
         + ("from the task records" if see_all else "your own row — the leader sees everyone's") + "</span></div>")
    rows = reports.visible_rows(a, user["username"])
    if rows:
        st.dataframe(pd.DataFrame(reports.table_rows(rows)), hide_index=True, width="stretch")
    else:
        html("<div class='stm-muted'>You don't hold a role in this assignment.</div>")
    st.caption("Hours done = estimated hours of the Done steps. Share = their part of all done hours. On time = "
               "Done on or before the step's finish-by date.")
    if see_all and rows:
        c1, c2 = st.columns(2)
        safe = "".join(ch if ch.isalnum() else "_" for ch in a["title"])[:40]
        c1.download_button("Download CSV", reports.matrix_csv(a, rows), file_name=f"workload_matrix_{safe}.csv",
                           mime="text/csv", icon=":material/download:", width="stretch", key=f"wm_csv_{aid}")
        c2.download_button("Download Word", reports.matrix_docx(a, rows), file_name=f"workload_matrix_{safe}.docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                           icon=":material/description:", width="stretch", key=f"wm_docx_{aid}")

# ---------------- weekly summary to share (leader) ----------------
if is_leader:
    with st.expander("Weekly summary", icon=":material/summarize:"):
        summary = reports.weekly_summary(a)
        st.caption("The past 7 days and the next 7 days — copy it into your group chat (copy button at the top "
                   "right of the box).")
        st.code(summary, language=None, wrap_lines=True)
        if st.button("Post to team activity", icon=":material/campaign:", key=f"ws_post_{aid}"):
            reports.post_summary(a, user, summary)
            st.session_state["team_flash"] = "Weekly summary posted — everyone in the group was notified."
            st.rerun()

# ---------------- blocked and overdue steps ----------------
with st.container(border=True):
    issues = ov["issues"]
    html("<div class='stm-section'><span>Blocked and overdue</span>"
         + (chip(str(len(issues)), risk_color("High")) if issues else "") + "</div>")
    if not issues:
        html("<div class='stm-muted' style='padding:6px 0'>Nothing is blocked or overdue.</div>")
    role_names = [r["name"] for r in ov["roles"]]
    for s in issues:
        owner = collab.owner_of_step(s, a, ov["roles"])
        why = (f"<span style='color:{risk_color('High')}'>{icon('block', size='1em')} Blocked: "
               f"{esc(s.get('blocked_reason') or '')}</span>" if s["status"] == "blocked" else
               f"<span style='color:{risk_color('High')}'>{icon('schedule', size='1em')} "
               f"{(today - date.fromisoformat(s['planned_due'])).days} day(s) late</span>")
        i1, i2, i3 = st.columns([5, 1.3, 1.3], vertical_alignment="center")
        i1.markdown(f"<b>{esc(s['title'])}</b> <span class='stm-muted'>· {esc(s.get('role') or '')} · "
                    f"{esc(owner)}</span><br><span style='font-size:0.8rem'>{why}</span>", unsafe_allow_html=True)
        if is_leader and role_names:
            with i2.popover("Reassign", icon=":material/swap_horiz:", width="stretch"):
                to = st.selectbox("Give it to", role_names, index=role_names.index(s["role"])
                                  if s.get("role") in role_names else 0, key=f"ra_{s['id']}")
                if st.button("Reassign", key=f"rago_{s['id']}", type="primary"):
                    collab.reassign_step(s["id"], to, user)
                    st.session_state["team_flash"] = f"“{s['title']}” → {to}."
                    st.rerun()
        with i3.popover("Comment", icon=":material/chat_bubble_outline:", width="stretch"):
            for cm in collab.list_comments(s["id"])[-5:]:
                st.caption(f"{cm['username']} · {cm['created_at'][:16].replace('T', ' ')}")
                st.markdown(cm["body"])
            with st.form(f"tc_{s['id']}", clear_on_submit=True, border=False):
                body = st.text_area("Comment", placeholder=f"e.g. @{owner} can I help?", label_visibility="collapsed")
                if st.form_submit_button("Post", icon=":material/send:"):
                    try:
                        collab.add_comment(s["id"], user, body)
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))

# ---------------- activity feed ----------------
with st.container(border=True):
    html("<div class='stm-section'><span>Activity</span><span class='stm-muted'>newest first</span></div>")
    feed = collab.list_activity(aid, 40)
    if not feed:
        html("<div class='stm-muted'>No activity yet.</div>")
    html("".join(f"<div class='stm-row'><span><b>{esc(e['username'] or 'Smart Task Manager')}</b> {esc(e['body'])}</span>"
                 f"<span class='stm-muted' style='white-space:nowrap'>{e['created_at'][5:16].replace('T', ' ')}</span>"
                 f"</div>" for e in feed))
if not is_leader:
    st.caption(f"Read-only: only the leader ({a['owner']}) can manage members and reassign steps. You can comment.")

# ---------------- meetings ----------------
ANSWER = {"going": "Going", "cannot": "Can't make it"}
auto = meetings.auto_on(a)
with st.container(border=True):
    head, act, cfg = st.columns([4, 1.4, 1.4], vertical_alignment="center")
    head.markdown("<div class='stm-section' style='margin:0'><span>Meetings</span>"
                  + chip("automatic" if auto else "manual", c["primary"] if auto else c["muted"]) + "</div>",
                  unsafe_allow_html=True)
    if is_leader and act.button("Plan a meeting", icon=":material/event:", key="mt_new", width="stretch"):
        meetings.create_manual(a, user)
        st.rerun()
    if is_leader:
        with cfg.popover("Settings", icon=":material/tune:", width="stretch"):
            on = st.toggle("Automatic meetings", auto, key=f"mt_auto_{aid}",
                           help="Book a kick-off, a review at the end of each phase and a final check, confirm "
                                "them when enough people are going, and move them when most can't come.")
            mins = st.number_input("Usual length (minutes)", 15, 240, int(a.get("meeting_minutes") or 60), 15,
                                   key=f"mt_mins_{aid}")
            link = st.text_input("Default place or online link", a.get("meeting_link") or "", key=f"mt_link_{aid}",
                                 placeholder="https://meet.google.com/...")
            if st.button("Save settings", key=f"mt_cfg_{aid}", type="primary"):
                db.set_meeting_settings(aid, on, mins, link)
                made = meetings.plan_meetings(a) if on and not auto else []
                st.session_state["team_flash"] = ("Meeting settings saved."
                                                  + (f" {len(made)} tentative meeting(s) planned." if made else ""))
                st.rerun()
    st.caption(("Automatic: a kick-off, a review at the end of each phase and a final check are booked as "
                "tentative; extra meetings are booked when a phase finishes early or work is stuck. A meeting is "
                "confirmed when half the group is going (or 24 h before), and moved when most can't come. "
                if auto else "Manual: meetings are only suggested; the leader picks the time. ")
               + "Times use everyone's free times (My profile), or evenings if nobody set them, and skip days when "
               "a member has another assignment due.")
    all_m = meetings.list_meetings(aid)
    if not all_m:
        html("<div class='stm-muted'>No meetings yet.</div>")

    for m in [x for x in all_m if x["status"] == "suggested"]:
        with st.container(border=True):
            html(f"<div class='stm-section'><span>{icon('event_upcoming', c['primary'])} {esc(m['title'])}</span>"
                 f"{chip('suggested', risk_color('Medium'))}</div><div class='stm-muted' style='font-size:0.82rem'>"
                 f"Why: {esc(m['reason'] or '')}</div>")
            if not is_leader:
                st.caption(f"Waiting for {a['owner']} to pick a time.")
                continue
            slots = meetings.best_slots(a)
            labels = [f"{meetings.slot_label(s)} — {s['score']}/{s['of']} free"
                      + (f": {', '.join(s['free'])}" if s["free"] else "")
                      + (f" · availability not set: {', '.join(s['unknown'])}" if s["unknown"] else "")
                      for s in slots] + ["Another time…"]
            pick = st.radio("Pick a time", range(len(labels)), format_func=lambda i: labels[i], key=f"mt_pick_{m['id']}")
            if pick == len(slots):
                d1, d2 = st.columns(2)
                day = d1.date_input("Date", clock.today(), min_value=clock.today(), key=f"mt_d_{m['id']}")
                at = d2.time_input("Time", dtime(14, 0), key=f"mt_t_{m['id']}")
            else:
                day = date.fromisoformat(slots[pick]["date"])
                at = dtime.fromisoformat(slots[pick]["time"])
            l1, l2 = st.columns([3, 1])
            place = l1.text_input("Place or online link", key=f"mt_loc_{m['id']}",
                                  placeholder="e.g. Library room 3, or https://meet.google.com/...")
            length = l2.number_input("Minutes", 15, 240, 60, 15, key=f"mt_len_{m['id']}")
            agenda = st.text_area("Agenda (generated — edit freely)", meetings.build_agenda(a, m), height=220,
                                  key=f"mt_ag_{m['id']}")
            b1, b2 = st.columns(2)
            if b1.button("Confirm and invite", icon=":material/send:", type="primary", key=f"mt_ok_{m['id']}",
                         width="stretch"):
                meetings.schedule(m["id"], datetime.combine(day, at), length, place, agenda, user)
                st.session_state["team_flash"] = f"“{m['title']}” is on {day:%a %d %b} at {at:%H:%M}. Everyone was invited."
                st.rerun()
            if b2.button("Not needed", key=f"mt_no_{m['id']}", width="stretch"):
                meetings.dismiss(m["id"], user)
                st.rerun()

    timed = [x for x in all_m if x["status"] in meetings.TIMED]
    upcoming = [x for x in timed if x["status"] != "done" and datetime.fromisoformat(x["start_at"]) >= clock.now()]
    for m in sorted(timed, key=lambda x: x["start_at"]):
        start = datetime.fromisoformat(m["start_at"])
        past = start < clock.now()
        answers = meetings.rsvps(m["id"])
        state = "done" if m["status"] == "done" else "confirmed" if meetings.is_confirmed(m) else "tentative"
        label = (f"{m['title']} · {start:%a %d %b, %H:%M} · "
                 + ("done" if state == "done" else "past" if past else state))
        with st.container(key=f"mtg_{state}_{m['id']}"), \
                st.expander(label, icon=":material/event_available:" if state != "tentative" else ":material/event:",
                            expanded=m in upcoming[:2]):
            html(f"<div style='font-size:0.85rem'>{icon('schedule', size='1em')} {start:%A %d %B, %H:%M} · "
                 f"{int(m['duration_min'] or 60)} min"
                 + (f" · {icon('place', size='1em')} {esc(m['location'])}" if m.get("location") else "") + "</div>"
                 + "<div style='font-size:0.82rem;margin-top:6px'>"
                 + " ".join(chip(f"{p} · {ANSWER.get(answers.get(p), 'no answer')}",
                                 risk_color("Low") if answers.get(p) == "going" else
                                 risk_color("High") if answers.get(p) == "cannot" else c["muted"]) for p in people)
                 + "</div>")
            r1, r2, r3 = st.columns(3)
            if not past and user["username"] in people:
                if r1.button("Going", icon=":material/check:", key=f"mt_y_{m['id']}", width="stretch",
                             type="primary" if answers.get(user["username"]) == "going" else "secondary"):
                    meetings.set_rsvp(m["id"], user, "going")
                    st.rerun()
                if r2.button("Can't make it", icon=":material/close:", key=f"mt_n_{m['id']}", width="stretch",
                             type="primary" if answers.get(user["username"]) == "cannot" else "secondary"):
                    meetings.set_rsvp(m["id"], user, "cannot")
                    st.rerun()
            r3.download_button("Add to calendar", meetings.to_ics(m, a), file_name=f"meeting-{m['id']}.ics",
                               mime="text/calendar", icon=":material/calendar_add_on:", key=f"mt_ics_{m['id']}",
                               width="stretch")
            if is_leader and m["status"] != "done" and not past:          # leader: change time / place or cancel
                ch1, ch2 = st.columns(2)
                with ch1.popover("Change time or place", icon=":material/edit_calendar:", width="stretch"):
                    nd = st.date_input("Date", start.date(), min_value=clock.today(), key=f"mt_cd_{m['id']}")
                    nt = st.time_input("Time", start.time(), key=f"mt_ct_{m['id']}")
                    nl = st.number_input("Minutes", 15, 240, int(m["duration_min"] or 60), 15, key=f"mt_cl_{m['id']}")
                    npl = st.text_input("Place or link", m.get("location") or "", key=f"mt_cp_{m['id']}")
                    if st.button("Save and tell everyone", key=f"mt_cs_{m['id']}", type="primary"):
                        meetings.reschedule(m["id"], datetime.combine(nd, nt), nl, npl, user)
                        st.rerun()
                if ch2.button("Cancel meeting", icon=":material/event_busy:", key=f"mt_cx_{m['id']}", width="stretch"):
                    meetings.cancel(m["id"], user)
                    st.rerun()
            if is_leader and m["status"] != "done":
                new_agenda = st.text_area("Agenda", m.get("agenda") or meetings.build_agenda(a, m), height=200,
                                          key=f"mt_age_{m['id']}")
                if new_agenda != (m.get("agenda") or "") and st.button("Save agenda", key=f"mt_ags_{m['id']}"):
                    meetings.update_agenda(m["id"], new_agenda, user)
                    st.rerun()
            else:
                st.markdown(m.get("agenda") or "")
            if past or m["status"] == "done":                       # after the meeting: notes + action items
                st.markdown("**Notes**")
                if is_leader:
                    notes = st.text_area("Notes", m.get("notes") or "", key=f"mt_nt_{m['id']}",
                                         label_visibility="collapsed", placeholder="What was decided?")
                    if st.button("Save notes", key=f"mt_nts_{m['id']}", icon=":material/save:"):
                        meetings.save_notes(m["id"], notes, user)
                        st.rerun()
                else:
                    st.markdown(m.get("notes") or "_No notes yet._")
                st.markdown("**Action items**")
                for it in meetings.list_actions(m["id"]):
                    i1, i2 = st.columns([4, 1.4], vertical_alignment="center")
                    i1.markdown(f"{esc(it['body'])} <span class='stm-muted'>· {esc(it['owner'] or 'team')} · due "
                                f"{date.fromisoformat(it['due']):%d %b}</span>", unsafe_allow_html=True)
                    if it.get("step_id"):
                        i2.caption("Step created")
                    elif is_leader and i2.button("Make it a step", key=f"mt_as_{it['id']}", icon=":material/add_task:",
                                                 width="stretch"):
                        meetings.action_to_step(it["id"], user)
                        st.session_state["team_flash"] = f"“{it['body']}” is now a step for {it['owner'] or 'the team'}."
                        st.rerun()
                if is_leader:
                    with st.form(f"mt_act_{m['id']}", clear_on_submit=True, border=False):
                        f1, f2, f3 = st.columns([3, 1.4, 1.4])
                        body = f1.text_input("Action item", placeholder="e.g. Fix the foreign keys in the tables")
                        who = f2.selectbox("Owner", people)
                        due = f3.date_input("Due", clock.today() + timedelta(days=3), min_value=clock.today())
                        if st.form_submit_button("Add action item", icon=":material/add:"):
                            try:
                                meetings.add_action(m["id"], body, who, due, user)
                                st.rerun()
                            except ValueError as e:
                                st.error(str(e))
