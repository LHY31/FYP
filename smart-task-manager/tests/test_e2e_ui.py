"""End-to-end UI tests: the real app (app.py + every page) driven headless with Streamlit AppTest, on a temporary
database filled by scripts/seed_demo.py (users demo = leader, alex and sam = members, password demo1234)."""
import io
import runpy
from datetime import timedelta
from pathlib import Path

import pytest

from conftest import ROOT, app_test, make_group, make_user, page_text
from core import clock, collab, db, meetings, turnitin

T = clock.today()
PAGES = ["dashboard", "new_assignment", "my_tasks", "team", "workload", "history", "onboarding", "feedback"]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def seeded():
    runpy.run_path(str(ROOT / "scripts" / "seed_demo.py"), run_name="__main__")
    return {n: db.get_user_by_name(n) for n in ("demo", "alex", "sam")}


def no_errors(at):
    errs = [str(e.value)[:300] for e in at.exception]
    assert not errs, errs
    return at


def btn(at, label=None, key=None):
    for b in at.button:
        if (key and b.key == key) or (label and b.label == label):
            return b
    raise AssertionError(f"button {label or key} not found: {[b.label for b in at.button]}")


# ---------------- every page, three kinds of user ----------------
@pytest.mark.parametrize("who", ["demo", "alex", "new"])
@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens(seeded, who, page):
    user = seeded.get(who) or make_user("brandnew")
    no_errors(app_test(user, page))


def test_signed_out_shows_sign_in_and_create_account():
    at = no_errors(app_test())
    assert [t.label for t in at.tabs][:2] == ["Sign in", "Create account"]


# ---------------- accounts ----------------
def _register(at, name, pw, pw2=None):
    at.text_input(key="rg_user").input(name)
    at.text_input(key="rg_pw").input(pw)
    at.text_input(key="rg_pw2").input(pw2 or pw)
    btn(at, "Create account").click().run()
    return at


def _sign_in(at, name, pw):
    at.text_input(key="li_user").input(name)
    at.text_input(key="li_pw").input(pw)
    btn(at, "Sign in").click().run()
    return at


def test_register_sign_in_wrong_password_duplicate(seeded):
    at = no_errors(_register(app_test(), "New_Student", "goodpass1"))
    u = db.get_user_by_name("new_student")
    assert u and at.session_state["user_id"] == u["id"] and "My profile" in page_text(at)
    at = _register(app_test(), "DEMO", "goodpass1")
    assert any("This username is taken" in e.value for e in at.error)
    at = _register(app_test(), "x", "goodpass1")
    assert any("3–30 characters" in e.value for e in at.error)
    at = _register(app_test(), "shortpw", "abc")
    assert any("at least 8" in e.value for e in at.error) and not db.username_taken("shortpw")
    at = _sign_in(app_test(), "demo", "wrongpass")
    assert any(e.value == "Wrong password." for e in at.error) and "user_id" not in at.session_state
    at = _sign_in(app_test(), "nobody", "whatever1")
    assert any("No account with this username" in e.value for e in at.error) and not db.username_taken("nobody")
    at = no_errors(_sign_in(app_test(), "demo", "demo1234"))
    assert at.session_state["user_id"] == seeded["demo"]["id"]


def test_onboarding_questionnaire_shows_risk():
    u = make_user("quizzer")
    at = no_errors(app_test(u, "onboarding"))
    for s in at.slider:
        if "procrastinat" in s.label.lower():
            s.set_value(10)
    btn(at, "Save and predict my risk").click().run()
    no_errors(at)
    u = db.get_user(u["id"])
    assert u["risk_level"] in ("High", "Medium", "Low")
    assert f"{u['risk_level']} risk" in page_text(at)


# ---------------- new assignment ----------------
def _new_assignment(at, title, days=20, template=True):
    at.text_input(key="na_title").input(title)
    at.date_input(key="na_deadline").set_value(T + timedelta(days=days))
    if template:
        at.radio[0].set_value("Use a template")
    return at


def test_create_individual_assignment_from_template():
    u = make_user("solo")
    at = _new_assignment(no_errors(app_test(u, "new_assignment")), "Essay on renewable energy")
    btn(at, "Preview plan first").click().run()
    no_errors(at)
    assert "From a template" in page_text(at)                     # the page says which source built the plan
    btn(at, "Save assignment").click().run()
    no_errors(at)
    a = db.list_assignments(u["id"])[0]
    steps = db.list_subtasks(a["id"])
    assert a["title"] == "Essay on renewable energy" and a["source"] == "template" and len(steps) >= 4
    assert all(s["planned_due"] <= a["deadline"] for s in steps)


def _upload(at, name, mime):
    at.file_uploader(key="na_pdf_upload").set_value((name, (FIX / name).read_bytes(), mime))
    at.run()
    return no_errors(at)


def test_group_assignment_with_7_members_from_pdf():
    lead = make_user("leader7")
    at = _upload(no_errors(app_test(lead, "new_assignment")), "dbs_brief.pdf", "application/pdf")
    text = page_text(at)
    assert "Read **dbs_brief.pdf** (pattern matching)" in text and "5–7 per group" in text
    assert at.toggle(key="na_group").value is True
    mates = [f"mate{i}" for i in range(1, 7)]
    at.multiselect(key="na_members").set_value(mates).run()
    no_errors(at)
    assert page_text(at).count("not registered yet") >= 6          # grey chip for usernames without an account
    at.radio[0].set_value("Use a template")
    btn(at, "Create & save").click().run()
    no_errors(at)
    a = db.list_assignments(lead["id"])[0]
    roles = db.list_roles(a["id"])
    steps = db.list_subtasks(a["id"])
    assert len(roles) == 7 and {r["member"] for r in roles} == {"leader7", *mates}
    assert {s["role"] for s in steps} == {r["name"] for r in roles}                 # everyone has work
    assert any(s.get("kind") == "turnitin" for s in steps) and a["turnitin_target"] == 20
    assert a["deadline"] == "2026-12-18"
    assert meetings.list_meetings(a["id"], ("tentative",))                          # meetings planned on save


def test_docx_guideline_upload():
    u = make_user("worduser")
    at = _upload(no_errors(app_test(u, "new_assignment")), "se_brief.docx",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert "Read **se_brief.docx**" in page_text(at) and "individual" in page_text(at)
    assert "Library Management System" in at.text_input(key="na_title").value
    btn(at, "Preview plan first").click().run()
    no_errors(at)
    assert "From the marking scheme" in page_text(at)


def test_scanned_pdf_shows_clear_error():
    u = make_user("scanner")
    at = _upload(no_errors(app_test(u, "new_assignment")), "scanned_brief.pdf", "application/pdf")
    assert any("No text found in the PDF (it may be a scanned image)" in e.value for e in at.error)


# ---------------- leader / member flows on the seeded group ----------------
def _mad(seeded):
    return next(a for a in db.list_assignments(seeded["demo"]["id"]) if a["title"] == "Mobile app group project")


def test_member_sees_only_their_part_and_can_submit_for_review(seeded):
    a = _mad(seeded)
    alex = seeded["alex"]
    mine = [s for s in db.list_subtasks(a["id"]) if s["role"] == "Developer" and s["status"] == "todo"]
    at = no_errors(app_test(alex, "my_tasks"))
    titles = {b.label for b in at.button}
    others = [s["title"] for s in db.list_subtasks(a["id"]) if s["role"] != "Developer"]
    assert mine[0]["title"] in titles and not any(t in titles for t in others if t not in
                                                   [m["title"] for m in mine])
    at = no_errors(app_test(alex, "my_tasks", open_step=mine[0]["id"]))
    btn(at, key="dlg_review").click().run()
    no_errors(at)
    s = next(x for x in db.list_subtasks(a["id"]) if x["id"] == mine[0]["id"])
    assert s["status"] == "review"                                 # members send work to review, not Done
    assert any("Review requested" in n["body"] for n in collab.list_notifications(seeded["demo"]["id"]))


def test_member_blocks_a_step_and_comments(seeded):
    a = _mad(seeded)
    alex = seeded["alex"]
    sid = next(s["id"] for s in db.list_subtasks(a["id"]) if s["role"] == "Developer" and s["status"] == "todo")
    at = no_errors(app_test(alex, "my_tasks", open_step=sid))
    btn(at, key="dlg_block_btn").click().run()
    at.session_state["open_step"] = sid
    at.text_input(key="dlg_reason").input("Waiting for the API keys")
    btn(at, key="dlg_block_ok").click().run()
    no_errors(at)
    s = next(x for x in db.list_subtasks(a["id"]) if x["id"] == sid)
    assert s["status"] == "blocked" and s["blocked_reason"] == "Waiting for the API keys"
    collab.add_comment(sid, alex, "<script>alert(1)</script> @demo can you help?")
    at = no_errors(app_test(seeded["demo"], "my_tasks", open_step=sid))
    md = [str(m.value) for m in at.markdown]
    assert any("<script>" in v for v in md)                       # shown with st.markdown (no unsafe HTML)
    assert any("mentioned you" in n["body"] or "comment" in n["body"].lower()
               for n in collab.list_notifications(seeded["demo"]["id"]))


def test_member_cannot_edit_other_members_steps(seeded):
    a = _mad(seeded)
    other = next(s for s in db.list_subtasks(a["id"]) if s["role"] == "UI Designer" and s["status"] != "done")
    at = no_errors(app_test(seeded["alex"], "my_tasks", open_step=other["id"], mt_scope="team"))
    keys = {b.key for b in at.button}
    assert not keys & {"dlg_start", "dlg_review", "dlg_done", "dlg_block_btn", "dlg_edit_btn"}
    assert not any((b.key or "").startswith(("edit_btn_", "del_", "all_done_")) and str(a["id"]) in b.key
                   for b in at.button)                              # no Edit / Delete / Mark all for members


def test_leader_edits_step_and_changes_deadline(seeded):
    demo = seeded["demo"]
    a = next(x for x in db.list_assignments(demo["id"]) if not x["is_group"] and
             any(s["status"] != "done" for s in db.list_subtasks(x["id"])))
    sid = next(s["id"] for s in db.list_subtasks(a["id"]) if s["status"] != "done")
    at = no_errors(app_test(demo, "my_tasks", open_step=sid, dlg_edit=sid))
    next(t for t in at.text_input if t.label == "Title").input("Renamed step")
    [n for n in at.number_input if n.label == "Hours"][-1].set_value(4.5)          # the dialog's own field
    next(b for b in at.button if b.label == "Save step").click().run()
    no_errors(at)
    s = next(x for x in db.list_subtasks(a["id"]) if x["id"] == sid)
    assert s["title"] == "Renamed step" and s["est_hours"] == 4.5
    # change the deadline in Edit assignment -> open steps move
    before = {x["id"]: x["planned_due"] for x in db.list_subtasks(a["id"]) if x["status"] != "done"}
    at = no_errors(app_test(demo, "my_tasks", edit_aid=a["id"]))
    new_deadline = T + timedelta(days=40)
    next(d for d in at.date_input if d.label == "Deadline").set_value(new_deadline)
    btn(at, "Save details").click().run()
    no_errors(at)
    after = {x["id"]: x["planned_due"] for x in db.list_subtasks(a["id"]) if x["status"] != "done"}
    assert db.get_assignment(a["id"])["deadline"] == new_deadline.isoformat()
    assert after != before and max(after.values()) <= new_deadline.isoformat()


def test_leader_adds_and_reassigns_a_step(seeded):
    demo = seeded["demo"]
    a = _mad(seeded)
    sid = db.add_step(a["id"], "Write the user manual", 2, T + timedelta(days=5), "Developer", "Documentation & presentation")
    assert any(s["id"] == sid for s in db.list_subtasks(a["id"]))
    collab.reassign_role(a["id"], "Developer", "sam2", demo)
    assert collab.member_map(db.list_roles(a["id"]))["Developer"] == "sam2"
    with pytest.raises(ValueError):
        collab.reassign_role(a["id"], "Developer", "alex", seeded["alex"])      # only the leader can


# ---------------- join with a code ----------------
def test_join_with_code_and_twice_and_invalid(seeded):
    lead = make_user("joinlead")
    aid = make_group(lead, {"Lead": "joinlead", "Tester": ""}, [("Plan", 2, "Lead", 3, {}), ("Test", 3, "Tester", 6, {})])
    code = db.ensure_join_code(aid)
    joiner = make_user("joiner")
    at = no_errors(app_test(joiner, None, pending_join=code))
    at.session_state["pending_join"] = code
    btn(at, "Join").click().run()
    no_errors(at)
    assert collab.member_map(db.list_roles(aid))["Tester"] == "joiner"
    assert any("You joined" in s.value for s in at.success)
    with pytest.raises(ValueError, match="already in this group"):
        collab.join(code, "Tester", joiner)
    assert collab.find_by_code("ZZZZZZ") is None and collab.find_by_code("abc") is None
    at = no_errors(app_test(joiner, None, pending_join="QQQQQQ"))
    assert any("No group assignment has this code" in e.value for e in at.error)


# ---------------- meetings and Turnitin through the Team / My tasks pages ----------------
def test_meeting_rsvp_from_team_page_confirms(seeded):
    a = _mad(seeded)
    db.set_meeting_settings(a["id"], True, 60, "")
    ids = meetings.plan_meetings(db.get_assignment(a["id"]))
    tentative = meetings.list_meetings(a["id"], ("tentative",))
    assert tentative, ids
    m = tentative[0]
    for name in ("demo", "alex"):
        at = no_errors(app_test(seeded[name], "team"))
        btn(at, key=f"mt_y_{m['id']}").click().run()                # the "Going" button on the Team page
        no_errors(at)
    assert meetings.get_meeting(m["id"])["status"] == "confirmed"


def test_turnitin_27_blocks_12_unlocks_and_override(seeded):
    lead = make_user("tlead")
    make_user("tmate")
    aid = make_group(lead, {"Lead": "tlead", "Writer": "tmate"},
                     [("Write the report", 4, "Writer", 4, {}),
                      ("Run the Turnitin check (target ≤ 20%)", 1, "Lead", 7, {"kind": "turnitin"}),
                      ("Submit the assignment", 0.5, "Lead", 10, {"kind": "submit"})])
    by = {s["title"]: s["id"] for s in db.list_subtasks(aid)}
    chk, sub = by["Run the Turnitin check (target ≤ 20%)"], by["Submit the assignment"]
    at = no_errors(app_test(lead, "my_tasks", open_step=chk))
    next(n for n in at.number_input if n.label == "Similarity %").set_value(27)
    btn(at, "Record result").click().run()
    no_errors(at)
    assert turnitin.latest(aid, chk)["similarity"] == 27
    at = no_errors(app_test(lead, "my_tasks", open_step=sub))
    assert any("27%" in w.value for w in at.warning)
    btn(at, key="dlg_done").click().run()
    assert next(s for s in db.list_subtasks(aid) if s["id"] == sub)["status"] != "done"
    turnitin.record(aid, chk, lead, 12, None, "")
    at = no_errors(app_test(lead, "my_tasks", open_step=sub))
    assert any("ready to submit" in s.value for s in at.success)
    # override on a second assignment
    turnitin.record(aid, chk, lead, 30, None, "")
    turnitin.override(db.get_assignment(aid), lead, "Lecturer approved")
    at = no_errors(app_test(lead, "my_tasks", open_step=sub))
    assert any("overridden" in i.value for i in at.info)


# ---------------- whole-team completion, mark all, history, feedback, bell ----------------
def test_mark_all_done_then_not_done_and_group_stays_under_all(seeded):
    demo = seeded["demo"]
    a = _mad(seeded)
    at = no_errors(app_test(demo, "my_tasks"))
    b = next((x for x in at.button if x.key == f"all_done_{a['id']}"), None)
    if b is None:                                           # card folded: open it first
        btn(at, key=f"open_{a['id']}").click().run()
        b = btn(at, key=f"all_done_{a['id']}")
    b.click().run()
    no_errors(at)
    open_ = [s for s in db.list_subtasks(a["id"]) if s["status"] != "done"]
    assert all(s.get("kind") in ("turnitin", "submit") for s in open_)
    item = next(x for x in __import__("core.ui", fromlist=["load_overview"]).load_overview(db.get_user(demo["id"]))
                if x["id"] == a["id"])
    assert item["risk"]["level"] != "Done"                       # submission still open -> not Completed
    btn(at, key=f"all_undo_{a['id']}").click().run()
    no_errors(at)
    assert all(s["status"] != "done" for s in db.list_subtasks(a["id"]))


def test_history_page_lists_finished_work(seeded):
    at = no_errors(app_test(seeded["demo"], "history"))
    finished = [a["title"] for a in db.list_assignments(seeded["demo"]["id"])
                if all(s["status"] == "done" for s in db.list_subtasks(a["id"]))]
    labels = " ".join(e.label for e in at.expander)
    assert finished and all(t in labels for t in finished)


def test_feedback_sus_form_saves_score(seeded):
    u = make_user("susfan")
    at = no_errors(app_test(u, "feedback"))
    for i, r in enumerate([r for r in at.radio if (r.key or "").startswith("sus_q")]):
        r.set_value(5 if i % 2 == 0 else 1)
    btn(at, "Submit feedback").click().run()
    no_errors(at)
    rows = [r for r in db.list_sus() if r["user_id"] == u["id"]]
    assert rows and rows[0]["score"] == 100.0


def test_feedback_incomplete_form_is_refused():
    u = make_user("halfway")
    at = no_errors(app_test(u, "feedback"))
    btn(at, "Submit feedback").click().run()
    assert at.error and not [r for r in db.list_sus() if r["user_id"] == u["id"]]


def test_notification_bell_shows_unread_and_mark_all_read(seeded):
    """The bell is an @st.fragment; its buttons rerun only the fragment in a browser. AppTest replays a click as
    a full rerun (where scope="fragment" is not allowed), so the click itself is done through the same backend
    call the button makes (collab.mark_all_read)."""
    demo = seeded["demo"]
    collab.notify("demo", "team", "Test notification for the bell", None)
    at = no_errors(app_test(demo))
    assert "Test notification for the bell" in page_text(at)
    assert any(x.key == "nt_all" for x in at.button)
    collab.mark_all_read(demo["id"])
    assert collab.unread_count(demo["id"]) == 0
    assert not any(x.key == "nt_all" for x in no_errors(app_test(demo)).button)


_ = io
