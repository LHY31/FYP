"""AI breakdown with a MOCKED LLM (no network, no API key used): valid / broken JSON, timeout, empty answer,
model fallback order, rule-based fallback, and the source of the plan."""
import json

import openai

try:
    import httpx2 as httpx          # what this openai version uses
except ImportError:                 # older openai versions
    import httpx
import pytest

from core import llm

GOOD = {"subtasks": [{"title": "Read the brief", "description": "", "est_hours": 1, "phase": "Prepare"},
                     {"title": "Design the database", "est_hours": 4, "phase": "Design", "after": [1]},
                     {"title": "Write the report", "est_hours": 5, "phase": "Documentation & presentation",
                      "after": [2]},
                     {"title": "Submit the assignment", "est_hours": 0.5, "phase": "Documentation & presentation",
                      "after": [3]}]}
REQ = httpx.Request("POST", "https://example.invalid/v1/chat/completions")


class FakeClient:
    """Replies per model: a string (the message content) or an Exception to raise."""

    def __init__(self, replies):
        self.replies, self.calls = replies, []
        self.chat = self
        self.completions = self

    def with_options(self, **kw):
        return self

    def create(self, model, messages, temperature, **extra):
        self.calls.append((model, extra))
        r = self.replies.get(model, "")
        if isinstance(r, Exception):
            raise r
        msg = type("M", (), {"content": r})
        return type("R", (), {"choices": [type("C", (), {"message": msg})]})


@pytest.fixture
def mock_llm(monkeypatch):
    secrets = {"LLM_API_KEY": "test-key-not-real", "LLM_MODEL": "gemini-2.5-flash",
               "LLM_FALLBACK_MODELS": ["gemini-3.5-flash", "gemini-3.1-flash-lite"]}
    monkeypatch.setattr(llm, "_get_secret", lambda n, d=None: secrets.get(n, d))

    def install(replies):
        client = FakeClient(replies)
        monkeypatch.setattr(llm, "_client", lambda: client)
        return client
    return install


def plan(**kw):
    return llm.decompose("Library system report", "Design a database and write a report", "2026-12-20", **kw)


def test_model_order_is_primary_then_fallbacks(mock_llm):
    assert llm.llm_models() == ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]


def test_valid_json_from_first_model(mock_llm):
    c = mock_llm({"gemini-2.5-flash": "```json\n" + json.dumps(GOOD) + "\n```"})
    steps, source, err, model = plan()
    assert source == "llm" and model == "gemini-2.5-flash" and err is None and len(steps) >= 4
    assert c.calls[0] == ("gemini-2.5-flash", {"reasoning_effort": "none"})      # thinking off for 2.5
    by = {s["title"]: s for s in steps}
    assert "Design the database" in by["Write the report"]["after"]


@pytest.mark.parametrize("first", ["{not json", "", "Sorry, I cannot help.", json.dumps({"subtasks": []}),
                                   openai.APITimeoutError(request=REQ)])
def test_broken_first_model_falls_back_to_next(mock_llm, first):
    c = mock_llm({"gemini-2.5-flash": first, "gemini-3.5-flash": json.dumps(GOOD)})
    steps, source, err, model = plan()
    assert source == "llm" and model == "gemini-3.5-flash" and steps
    assert [m for m, _ in c.calls][:2] == ["gemini-2.5-flash", "gemini-3.5-flash"]


def test_all_models_fail_gives_rule_based_plan_and_says_why(mock_llm):
    timeout = openai.APITimeoutError(request=REQ)
    c = mock_llm({"gemini-2.5-flash": timeout, "gemini-3.5-flash": "{broken",
                  "gemini-3.1-flash-lite": ""})
    steps, source, err, model = plan()
    assert model is None and source in ("template", "rubric", "members") and steps
    assert "gemini-2.5-flash: timed out" in err and "gemini-3.5-flash: invalid JSON" in err
    assert [m for m, _ in c.calls] == ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]


def test_rejected_api_key_stops_early(mock_llm):
    resp = httpx.Response(401, request=REQ)
    c = mock_llm({"gemini-2.5-flash": openai.AuthenticationError("bad key", response=resp, body=None)})
    steps, source, err, _ = plan()
    assert len(c.calls) == 1 and "API key rejected (401)" in err and source != "llm" and steps


def test_reasoning_parameter_rejected_is_retried_without_it(mock_llm):
    resp = httpx.Response(400, request=REQ)
    c = mock_llm({"gemini-2.5-flash": json.dumps(GOOD)})
    plain = c.create

    def create(model, messages, temperature, **extra):
        if extra:                                    # the model refuses reasoning_effort -> retried without it
            c.calls.append((model, extra))
            raise openai.BadRequestError("Unknown name reasoning_effort", response=resp, body=None)
        return plain(model, messages, temperature)
    c.create = create
    steps, source, _, model = plan()
    assert source == "llm" and model == "gemini-2.5-flash"
    assert c.calls == [("gemini-2.5-flash", {"reasoning_effort": "none"}), ("gemini-2.5-flash", {})]


def test_no_key_uses_rules_with_clear_reason(monkeypatch):
    monkeypatch.setattr(llm, "_get_secret", lambda n, d=None: d)
    steps, source, err, model = plan()
    assert err == "No LLM API key configured" and model is None and steps


def test_budget_limit_skips_remaining_models(mock_llm, monkeypatch):
    mock_llm({"gemini-2.5-flash": "{bad"})
    monkeypatch.setattr(llm, "LLM_BUDGET", 5)                   # < 10 s left -> no call at all
    _, _, errors, attempts = llm.chat_json([{"role": "user", "content": "x"}], 0.2, lambda d: d)
    assert attempts == [] and "time limit" in errors[0]


def test_validate_subtasks_cleans_values():
    data = {"subtasks": [{"title": "  A  ", "est_hours": "99"}, {"title": "B", "est_hours": 0.1, "after": [5, 1]}]}
    out = llm.validate_subtasks(data)
    a = next(s for s in out if s["title"].startswith("A"))
    assert all(s["est_hours"] <= 6 for s in out)                      # 40 h max, then split into <= 6 h parts
    assert sum(s["est_hours"] for s in out if s["title"].startswith("A")) == 40
    b = next(s for s in out if s["title"] == "B")
    assert b["est_hours"] == 0.5 and a["title"] != "  A  "
    for bad in ({"subtasks": [{"title": "only one"}]}, {"subtasks": [{"title": ""}, {"title": "x"}]}, {}, []):
        with pytest.raises(ValueError):
            llm.validate_subtasks(bad)


def test_analyse_guideline_falls_back_to_rules(mock_llm):
    mock_llm({"gemini-2.5-flash": "{bad", "gemini-3.5-flash": "", "gemini-3.1-flash-lite": "nope"})
    facts, source = llm.analyse_guideline("CT046-3-2 Database Systems (DBS)\nGroup of (4-5) members.\n"
                                          "Submission: 20 December 2026", "brief.pdf")
    assert source == "rules" and facts["llm_error"]
    assert facts["group_size"] == 5
