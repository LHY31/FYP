"""Team page: group progress, members, problems and the activity feed.

The leader (creator) manages the group; members see a read-only version. PRIVACY: only step-level progress,
lateness and workload are shown — never another member's ML risk or profile answers.
"""
from datetime import date

import pandas as pd
import streamlit as st

from core import clock, collab, db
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
    html("".join(f"<div class='stm-row'><span><b>{esc(e['username'] or 'someone')}</b> {esc(e['body'])}</span>"
                 f"<span class='stm-muted' style='white-space:nowrap'>{e['created_at'][5:16].replace('T', ' ')}</span>"
                 f"</div>" for e in feed))
if not is_leader:
    st.caption(f"Read-only: only the leader ({a['owner']}) can manage members and reassign steps. You can comment.")
