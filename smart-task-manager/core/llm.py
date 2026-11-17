"""LLM task decomposition with validation and a rule-based fallback.

Uses any OpenAI-compatible API, configured in .streamlit/secrets.toml:
    LLM_API_KEY  = "..."
    LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"   # Google Gemini (free tier)
    LLM_MODEL    = "gemini-2.5-flash"
Groq also works: base url "https://api.groq.com/openai/v1", model e.g. "llama-3.3-70b-versatile".
"""
import json
import re

from core.templates import assign_roles, build_from_template, match_template

SYSTEM_PROMPT = """You are an academic planning assistant for university students.
Break the student's assignment into 4-10 concrete, ordered sub-tasks that a student can start immediately.
Rules:
- Each sub-task title starts with an action verb and is at most 10 words.
- Give a one-sentence description of what "done" looks like.
- Estimate realistic hours for each sub-task (0.5 to 40).
- Order the sub-tasks in the sequence they should be done.
- Do NOT write any of the assignment content itself; only plan the work.
- If an assignment guideline document is provided, base the sub-tasks on its actual requirements
  (deliverables, sections, word counts, marking criteria, submission format).
{roles_rule}
Respond with JSON only, in this exact shape:
{{"subtasks": [{{"title": "...", "description": "...", "est_hours": 2.5{role_field}}}]}}"""


def _get_secret(name, default=None):
    try:
        import streamlit as st
        return st.secrets.get(name, default)
    except Exception:
        return default


def llm_available() -> bool:
    return bool(_get_secret("LLM_API_KEY"))


def _extract_json(text: str) -> dict:
    """Models sometimes wrap JSON in ```json fences or add text; pull out the JSON object."""
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("No JSON object in response")
    return json.loads(m.group(0))


MAX_BRIEF_CHARS = 20000  # keep long guideline PDFs within the model's context / free-tier limits


def extract_pdf_text(file) -> str:
    """Pull the text out of an uploaded assignment guideline PDF. Raises ValueError if nothing readable."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(file)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as e:
        raise ValueError(f"Could not read the PDF ({type(e).__name__})")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if not text:
        raise ValueError("No text found in the PDF (it may be a scanned image)")
    return text[:MAX_BRIEF_CHARS]


def validate_subtasks(data: dict, roles: list[str] | None = None) -> list[dict]:
    """Check the LLM output has the right shape and sensible values; raise ValueError if not."""
    items = data.get("subtasks") if isinstance(data, dict) else None
    if not isinstance(items, list) or not 2 <= len(items) <= 15:
        raise ValueError("subtasks must be a list of 2-15 items")
    clean = []
    for it in items:
        title = str(it.get("title", "")).strip()
        if not title:
            raise ValueError("empty subtask title")
        try:
            hours = float(it.get("est_hours", 0))
        except (TypeError, ValueError):
            raise ValueError("est_hours is not a number")
        hours = min(max(hours, 0.5), 40)
        row = {"title": title[:120], "description": str(it.get("description", "")).strip()[:300],
               "est_hours": round(hours * 2) / 2}
        if roles:
            r = str(it.get("role", "")).strip()
            row["role"] = r if r in roles else None
        clean.append(row)
    if roles and any(r["role"] is None for r in clean):
        return assign_roles(clean, roles)      # the model skipped or invented roles -> match them ourselves
    return clean


def decompose(title: str, description: str, deadline_str: str, roles: list[str] | None = None,
              total_hours_hint: float | None = None,
              guideline_text: str | None = None) -> tuple[list[dict], str, str | None]:
    """Return (subtasks, source, error). source is 'llm' or 'template'."""
    error = None
    if llm_available():
        try:
            from openai import OpenAI
            client = OpenAI(api_key=_get_secret("LLM_API_KEY"),
                            base_url=_get_secret("LLM_BASE_URL",
                                                 "https://generativelanguage.googleapis.com/v1beta/openai/"),
                            timeout=45)
            roles_rule = (f"- This is a GROUP assignment. Assign every sub-task to exactly one of these roles, "
                          f"spreading the workload fairly: {', '.join(roles)}." if roles else "")
            role_field = ', "role": "<one of the roles>"' if roles else ""
            user_msg = (f"Assignment title: {title}\nDeadline: {deadline_str}\n"
                        + (f"Expected total effort: about {total_hours_hint} hours\n" if total_hours_hint else "")
                        + f"Description / brief:\n{description or '(see guideline document)'}"
                        + (f"\n\nAssignment guideline document (extracted from PDF):\n\"\"\"\n{guideline_text}\n\"\"\""
                           if guideline_text else ""))
            resp = client.chat.completions.create(
                model=_get_secret("LLM_MODEL", "gemini-2.5-flash"),
                temperature=0.2,              # low temperature -> consistent output (NFR: output consistency)
                messages=[{"role": "system", "content": SYSTEM_PROMPT.format(roles_rule=roles_rule,
                                                                             role_field=role_field)},
                          {"role": "user", "content": user_msg}],
            )
            subtasks = validate_subtasks(_extract_json(resp.choices[0].message.content), roles)
            return subtasks, "llm", None
        except Exception as e:  # network error, quota, bad JSON ... -> fall back
            error = f"{type(e).__name__}: {e}"[:200]
    else:
        error = "No LLM API key configured"

    name = match_template(f"{title} {description} {guideline_text or ''}")
    subtasks = build_from_template(name, total_hours_hint)
    return assign_roles(subtasks, roles or []), "template", error
