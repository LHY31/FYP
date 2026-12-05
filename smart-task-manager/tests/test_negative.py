"""Negative and edge-case tests: bad form input, odd text, injection attempts, bad files, wrong permissions."""
import io
import re
import time
from datetime import timedelta
from pathlib import Path

import pytest

from conftest import app_test, make_group, make_user, page_text
from core import clock, collab, db, llm
from core.scheduler import schedule
from core.ui import load_overview

T = clock.today()
FIX = Path(__file__).parent / "fixtures"


def no_errors(at):
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    return at


def new_form(user, title="", days=14, start=None, hours=None, group=False, mates=()):
    at = no_errors(app_test(user, "new_assignment"))
    at.text_input(key="na_title").input(title)
    if start is not None:
        at.date_input(key="na_start").set_value(start)
    at.date_input(key="na_deadline").set_value(T + timedelta(days=days))
    if hours is not None:
        at.number_input(key="na_hours").set_value(hours)
    if group:
        at.toggle(key="na_group").set_value(True).run()
        if mates:
            at.multiselect(key="na_members").set_value(list(mates)).run()
    at.radio[0].set_value("Use a template")
    return at


def create(at):
    next(b for b in at.button if b.label == "Create & save").click().run()
    return no_errors(at)


# ---------------- form input ----------------
def test_empty_title_is_refused():
    u = make_user("e1")
    at = create(new_form(u, "   "))
    assert any("give the assignment a title" in e.value for e in at.error) and not db.list_assignments(u["id"])


def test_deadline_before_start_is_refused():
    u = make_user("e2")
    at = create(new_form(u, "Backwards", days=3, start=T + timedelta(days=10)))
    assert any("must be before the deadline" in e.value for e in at.error) and not db.list_assignments(u["id"])


def test_deadline_today_needs_an_earlier_start():
    """Start defaults to today, so a same-day deadline is refused until the start date is moved back (by design:
    start must be before the deadline). Recorded as a usability note."""
    u = make_user("e3")
    at = create(new_form(u, "Due today", days=0))
    assert any("must be before the deadline" in e.value for e in at.error)
    at = create(new_form(u, "Due today", days=0, start=T - timedelta(days=1)))
    a = db.list_assignments(u["id"])[0]
    assert all(s["planned_due"] == T.isoformat() for s in db.list_subtasks(a["id"]))


@pytest.mark.parametrize("hours", [0, 300])
def test_zero_and_300_hours(hours):
    u = make_user(f"h{hours}")
    create(new_form(u, f"Hours {hours}", days=30, hours=hours))
    a = db.list_assignments(u["id"])[0]
    steps = db.list_subtasks(a["id"])
    work = [s for s in steps if not re.search(r"(?i)submi", s["title"])]
    assert steps and all(0.5 <= s["est_hours"] <= 6 for s in work)             # long steps are split
    if hours == 300:
        assert sum(s["est_hours"] for s in steps) == pytest.approx(300, abs=len(steps))


@pytest.mark.xfail(strict=True, reason="BUG-05 (open): the submission step takes its share of the total hours "
                                       "(15 h of 300 h) and is never split")
def test_submit_step_stays_small_with_300_hours():
    u = make_user("h300b")
    create(new_form(u, "Hours 300 submit", days=30, hours=300))
    steps = db.list_subtasks(db.list_assignments(u["id"])[0]["id"])
    assert all(s["est_hours"] <= 6 for s in steps)


def test_group_with_one_member():
    u = make_user("onlyme")
    create(new_form(u, "Solo group", days=20, group=True))
    a = db.list_assignments(u["id"])[0]
    assert a["is_group"] and len(db.list_roles(a["id"])) >= 1


def test_group_with_ten_members_saves_ten_roles():
    big = make_user("bigboss0")
    create(new_form(big, "Big group", days=30, group=True, mates=[f"p{i}" for i in range(9)]))
    a = db.list_assignments(big["id"])[0]
    assert len(db.list_roles(a["id"])) == 10


@pytest.mark.xfail(strict=True, reason="BUG-06 (open): a template plan has 5-8 steps, so with 10 members some "
                                       "members get no step (plans from a guideline are fine)")
def test_group_with_ten_members_everyone_gets_work():
    big = make_user("bigboss")
    create(new_form(big, "Big group", days=30, group=True, mates=[f"p{i}" for i in range(9)]))
    a = db.list_assignments(big["id"])[0]
    roles = db.list_roles(a["id"])
    assert len(roles) == 10 and {s["role"] for s in db.list_subtasks(a["id"])} == {r["name"] for r in roles}


@pytest.mark.parametrize("title", ["数据库系统作业 🚀📚 期末报告", "A" * 300, "' OR 1=1 --", "Robert'); DROP TABLE users;--",
                                   "<script>alert('x')</script><b>bold</b>", "Ünïcödé & ampersand < > \" '"])
def test_odd_titles_are_saved_as_text_and_shown_escaped(title):
    u = make_user("odd")
    create(new_form(u, title, days=20))
    a = db.list_assignments(u["id"])[0]
    assert a["title"] == title.strip()
    assert db.get_user_by_name("odd") and len(db.list_assignments(u["id"])) == 1       # tables still intact
    for page in ("dashboard", "my_tasks", "workload", "history"):
        html = " ".join(str(m.value) for m in no_errors(app_test(u, page)).markdown)
        assert "<script>alert" not in html                                             # never raw HTML


def test_sql_like_username_and_comment():
    with pytest.raises(ValueError):
        db.register_user("' OR 1=1 --", "password1")
    assert db.get_user_by_name("' OR 1=1 --") is None
    lead = make_user("sqllead")
    aid = make_group(lead, {"Lead": "sqllead"}, [("Step", 1, "Lead", 2, {})])
    sid = db.list_subtasks(aid)[0]["id"]
    collab.add_comment(sid, lead, "'; DELETE FROM subtasks; --")
    assert len(db.list_subtasks(aid)) == 1 and collab.list_comments(sid)[0]["body"].startswith("';")


def test_html_in_comment_is_not_rendered():
    lead = make_user("htmlc")
    aid = make_group(lead, {"Lead": "htmlc"}, [("Step", 1, "Lead", 2, {})])
    sid = db.list_subtasks(aid)[0]["id"]
    collab.add_comment(sid, lead, "<img src=x onerror=alert(1)>hello")
    at = no_errors(app_test(lead, "my_tasks", open_step=sid))
    md = [m for m in at.markdown if "onerror" in str(m.value)]
    assert md and all(not m.allow_html for m in md)              # st.markdown without unsafe_allow_html


def test_empty_comment_refused():
    lead = make_user("emptyc")
    aid = make_group(lead, {"Lead": "emptyc"}, [("Step", 1, "Lead", 2, {})])
    with pytest.raises(ValueError):
        collab.add_comment(db.list_subtasks(aid)[0]["id"], lead, "   ")


# ---------------- files ----------------
def _file(name, data):
    b = io.BytesIO(data)
    b.name = name
    return b


@pytest.mark.parametrize("name,data,msg", [
    ("broken.pdf", b"%PDF-1.4 this is not really a pdf", "Could not read the PDF"),
    ("empty.pdf", b"", "Could not read the PDF"),
    ("random.pdf", bytes(range(256)) * 100, "Could not read the PDF"),
    ("broken.docx", b"PK\x03\x04 not a docx", "Could not read the Word file"),
    ("old.doc", b"\xd0\xcf\x11\xe0", "Old Word files (.doc)"),
])
def test_bad_files_give_a_readable_error(name, data, msg):
    with pytest.raises(ValueError, match=msg.replace("(", r"\(").replace(")", r"\)").replace(".", r"\.")):
        llm.extract_guideline_text(_file(name, data))


def test_scanned_pdf():
    with pytest.raises(ValueError, match="scanned image"):
        llm.extract_guideline_text(_file("s.pdf", (FIX / "scanned_brief.pdf").read_bytes()))


def test_huge_file_is_handled_quickly():
    """A 25 MB upload: junk bytes fail fast; real text is capped at MAX_BRIEF_CHARS."""
    t0 = time.perf_counter()
    with pytest.raises(ValueError):
        llm.extract_guideline_text(_file("huge.pdf", b"%PDF-1.4\n" + b"0" * 25_000_000))
    assert time.perf_counter() - t0 < 30
    text = ("Each member must write 3 SQL queries. " * 400 + "\n") * 40
    import docx
    d = docx.Document()
    for _ in range(40):
        d.add_paragraph(text[:15000])
    buf = io.BytesIO()
    d.save(buf)
    out = llm.extract_guideline_text(_file("long.docx", buf.getvalue()))
    assert len(out) == llm.MAX_BRIEF_CHARS


def test_broken_pdf_upload_in_the_page():
    u = make_user("brokenup")
    at = no_errors(app_test(u, "new_assignment"))
    at.file_uploader(key="na_pdf_upload").set_value(("broken.pdf", b"%PDF-1.4 nope", "application/pdf"))
    at.run()
    no_errors(at)
    assert any("Could not read the PDF" in e.value and "type the details" in e.value for e in at.error)


# ---------------- permissions ----------------
def test_member_cannot_do_leader_actions():
    lead, mem = make_user("plead"), make_user("pmem")
    aid = make_group(lead, {"Lead": "plead", "Dev": "pmem"}, [("A", 1, "Lead", 2, {}), ("B", 1, "Dev", 3, {})])
    a = db.get_assignment(aid)
    for action in (lambda: collab.remove_member(aid, "Lead", mem), lambda: collab.reassign_role(aid, "Lead", "pmem", mem),
                   lambda: __import__("core.turnitin", fromlist=["x"]).override(a, mem, "because")):
        with pytest.raises(ValueError):
            action()
    # a member's "Done" becomes "Ready for review"
    b = next(s for s in db.list_subtasks(aid) if s["title"] == "B")
    assert collab.set_status(b["id"], "done", mem) == "review"
    # blocked needs a reason
    with pytest.raises(ValueError):
        collab.set_status(b["id"], "blocked", mem, "  ")


def test_member_can_not_open_edit_dialog_of_leaders_assignment():
    lead, mem = make_user("elead"), make_user("emem")
    aid = make_group(lead, {"Lead": "elead", "Dev": "emem"}, [("A", 1, "Lead", 2, {}), ("B", 1, "Dev", 3, {})])
    at = no_errors(app_test(mem, "my_tasks"))
    assert not any((b.key or "") in (f"edit_btn_{aid}", f"del_{aid}", f"all_done_{aid}") for b in at.button)


def test_schedule_with_no_steps_and_past_deadline():
    assert schedule([], T + timedelta(days=5), T) == []
    out = schedule([{"title": "x", "est_hours": 2}], T - timedelta(days=2), T)
    assert out[0]["planned_due"] == T - timedelta(days=2)


def test_other_users_assignments_are_invisible():
    a_user, b_user = make_user("usera"), make_user("userb")
    aid = db.create_assignment(a_user["id"], "Private essay", "", "", T + timedelta(days=9), False, "template",
                               [{"title": "x", "est_hours": 1, "planned_due": T + timedelta(days=2)}])
    assert all(x["id"] != aid for x in load_overview(db.get_user(b_user["id"])))
    # even if the step id is put into the session by hand, the page does not open someone else's step
    sid = db.list_subtasks(aid)[0]["id"]
    at = no_errors(app_test(b_user, "my_tasks", open_step=sid))
    assert "x" not in [b.label for b in at.button] and "Private essay" not in page_text(at)
