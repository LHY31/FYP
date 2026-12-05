"""core/templates.py: template plans, role assignment (also with duplicate role names), per-member steps,
splitting long steps (never the submission step), dependencies."""
import pytest

from core import templates as tp


def test_every_template_builds_steps_with_hours():
    for name in tp.TEMPLATES:
        steps = tp.build_from_template(name, 30)
        assert steps and all(s["title"] and s["est_hours"] >= 0.5 for s in steps)
        assert sum(s["est_hours"] for s in steps) == pytest.approx(30, abs=len(steps) * 0.5)


def test_match_template():
    assert tp.match_template("Build a library management system in Java") == "Programming / system project"
    assert tp.match_template("Group presentation slides") == "Presentation"


def test_assign_roles_fair_and_by_skill():
    # same pipeline as New assignment: split long steps first, then share them out
    steps = tp.order_by_phase(tp.split_long_steps(tp.build_from_template("Programming / system project", 40)))
    out = tp.assign_roles([dict(s) for s in steps], ["Project Manager", "Developer", "Tester"])
    assert all(s["role"] in ("Project Manager", "Developer", "Tester") for s in out)
    load = {}
    for s in out:
        load[s["role"]] = load.get(s["role"], 0) + s["est_hours"]
    assert len(load) == 3 and max(load.values()) <= 2.5 * min(load.values())
    assert any(s["role"] == "Tester" and "test" in s["title"].lower() for s in out)


def test_assign_roles_with_duplicate_team_member_names():
    """New assignment numbers duplicate rows ('Team Member 1', 'Team Member 2', ...); every member gets work."""
    roles = ["Leader"] + [f"Team Member {i}" for i in range(1, 7)]               # 7 members
    steps = [{"title": f"Task {i}", "est_hours": 3} for i in range(21)]
    out = tp.assign_roles(steps, roles)
    assert {s["role"] for s in out} == set(roles)


def test_keeps_roles_already_given():
    steps = [{"title": "Write tests", "est_hours": 2, "role": "Developer"}]
    assert tp.assign_roles(steps, ["Developer", "Tester"])[0]["role"] == "Developer"


def test_suggest_roles_extra_members():
    assert tp.suggest_roles("Presentation", 6) == ["Leader", "Researcher", "Designer", "Presenter", "Member 5",
                                                   "Member 6"]


def test_per_member_steps_from_each_member_clause():
    roles = ["Leader", "Team Member 1", "Team Member 2"]
    text = "Each member must design one constraint, one stored procedure and one trigger."
    steps = [{"title": "Implementation: stored procedures", "est_hours": 9, "component": "Stored procedures",
              "phase": "Implementation"},
             {"title": "Submit the assignment", "est_hours": 0.5, "kind": "submit"}]
    out = tp.per_member_rubric(steps, roles, text)
    member_steps = [s for s in out if s.get("role")]
    assert len(member_steps) == 3 and {s["role"] for s in member_steps} == set(roles)
    assert out[-1]["kind"] == "submit"


def test_split_long_steps_but_never_the_submission():
    steps = [{"title": "Write the report", "est_hours": 14},
             {"title": "Submit the final report", "est_hours": 8, "kind": "submit"},
             {"title": "Run the Turnitin check", "est_hours": 7, "kind": "turnitin"}]
    out = tp.split_long_steps(steps)
    parts = [s for s in out if s["title"].startswith("Write the report")]
    assert len(parts) == 3 and all(s["est_hours"] <= tp.MAX_STEP_HOURS for s in parts)
    assert sum(s["est_hours"] for s in parts) == 14
    assert any(s["title"] == "Submit the final report" and s["est_hours"] == tp.MAX_SUBMIT_HOURS for s in out)
    assert any(s["title"] == "Run the Turnitin check" and s["est_hours"] == 7 for s in out)


def test_phases():
    assert tp.guess_phase("Design the ERD") == "Design"
    assert tp.guess_phase("Research the topic") == "Design"             # research belongs to the design phase
    assert tp.guess_phase("Read the brief") == "Prepare"
    assert tp.normalise_phase("implementation") == "Implementation"
    ordered = tp.order_by_phase([{"title": "b", "phase": "Implementation"}, {"title": "a", "phase": "Prepare"}])
    assert [s["phase"] for s in ordered] == ["Prepare", "Implementation"]


def test_marking_components_from_rubric():
    text = "Marking scheme\nIntroduction 10%\nLiterature review 30%\nMethodology 20%\nResults 40%\nTotal 100%"
    comps = tp.find_marking_components(text)
    assert [c["name"] for c in comps][:4] == ["Introduction", "Literature review", "Methodology", "Results"]
    plan = tp.build_from_rubric(comps, 40)
    assert plan[-1]["kind"] == "submit"


# ---------------- BUG-05: the submission step stays short ----------------
@pytest.mark.parametrize("name", list(tp.TEMPLATES))
@pytest.mark.parametrize("hours", [10, 120, 300])
def test_submission_step_is_short_and_total_is_kept(name, hours):
    steps = tp.build_from_template(name, hours)
    assert all(s["est_hours"] <= tp.MAX_SUBMIT_HOURS for s in steps if tp.is_submission(s))
    assert sum(s["est_hours"] for s in steps) == pytest.approx(hours, abs=len(steps) * 0.5)


def test_ai_submission_step_is_capped():
    out = tp.split_long_steps([{"title": "Write", "est_hours": 5}, {"title": "Submit the report", "est_hours": 10}])
    assert next(s for s in out if s["title"] == "Submit the report")["est_hours"] == tp.MAX_SUBMIT_HOURS
    assert not tp.is_submission({"title": "Run the Turnitin check", "kind": "turnitin"})


# ---------------- BUG-06: every member gets work ----------------
def test_group_hours_scale_with_members():
    assert tp.group_hours(10, 1) == tp.group_hours(10, 2) == 10
    assert tp.group_hours(10, 4) == 20 and tp.group_hours(10, 10) == 50
    assert sum(s["est_hours"] for s in tp.build_from_template("General assignment", None, 10)) == pytest.approx(50, abs=3)
    assert sum(s["est_hours"] for s in tp.build_from_template("General assignment", 12, 10)) == pytest.approx(12, abs=3)


@pytest.mark.parametrize("name", list(tp.TEMPLATES))
@pytest.mark.parametrize("n", [5, 7, 10, 12])
def test_every_member_gets_work_with_a_template(name, n):
    roles = [f"Member {i}" for i in range(1, n + 1)]
    steps = tp.assign_roles(tp.infer_dependencies(tp.order_by_phase(tp.split_long_steps(
        tp.build_from_template(name, None, n)))), roles)
    assert {s["role"] for s in steps} == set(roles)
    titles = [s["title"] for s in steps]
    assert len(titles) == len(set(titles))                              # no duplicate step names
    assert all(t in titles for s in steps for t in s.get("after") or [])  # no broken dependencies


def test_split_for_an_idle_member_keeps_hours_and_never_moves_submit():
    steps = tp.give_everyone_work([{"title": "Write the report", "est_hours": 4, "role": "A"},
                                   {"title": "Submit", "est_hours": 0.5, "role": "A"}], ["A", "B", "C"])
    assert {s["role"] for s in steps} == {"A", "B", "C"}
    assert sum(s["est_hours"] for s in steps) == 4.5
    assert next(s for s in steps if s["title"] == "Submit")["role"] == "A"
