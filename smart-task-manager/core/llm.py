"""LLM task decomposition with validation and a rule-based fallback.

Uses any OpenAI-compatible API, configured in .streamlit/secrets.toml:
    LLM_API_KEY  = "..."
    LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"   # Google Gemini (free tier)
    LLM_MODEL    = "gemini-2.5-flash"
Groq also works: base url "https://api.groq.com/openai/v1", model e.g. "llama-3.3-70b-versatile".
"""
import json
from datetime import datetime
import re

from core.templates import assign_roles, match_template, plan_from_guideline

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
    subtasks, n_components = plan_from_guideline(guideline_text, name, total_hours_hint)
    return assign_roles(subtasks, roles or []), ("rubric" if n_components else "template"), error


# ---------------- guideline analysis (fills the New Assignment form) ----------------
ANALYSE_PROMPT = """You read university assignment guideline documents and pull out the facts a student needs
to plan the work. Today's date is {today}. Respond with JSON only, in this exact shape:
{{"title": "short assignment title",
  "module": "module name or code, or empty",
  "deadline": "YYYY-MM-DD or empty if not stated",
  "is_group": true or false,
  "group_size": number of students per group, or 0 if individual / not stated,
  "roles": ["role names that suit this assignment, one per group member; empty list if individual"],
  "total_hours": realistic total hours of work for ONE student (or the whole group if group work), or 0,
  "summary": "3-6 short sentences: what must be delivered, format/length, key requirements and marking focus"}}
Rules: copy facts from the document, do not invent a deadline. Keep the summary factual and concise."""

# cover-page boilerplate that is never the assignment title
_BOILERPLATE = re.compile(
    r"(?i)\b(universit(y|i)|college|institute|polytechnic|faculty|school of|department|centre for|"
    r"lecturer|tutor|supervisor|intake|student\s*(id|name|no|number)|tp\s?\d{5,}|hand[\s-]?out|"
    r"submission|due date|deadline|date of|issued|page\s+\d|copyright|all rights|confidential|"
    r"duration|weightage|word count|instructions?)\b")
_TITLE_WORDS = re.compile(r"(?i)\b(assignment|project|report|coursework|case study|essay|proposal|"
                          r"presentation|portfolio|lab(oratory)? (work|sheet)|individual|group work|dissertation)\b")
_MODULE_CODE = re.compile(r"\b[A-Z]{2,5}\d{3,4}[A-Z0-9\-]*\b")


def _guess_title(lines: list[str], filename: str) -> str:
    """Pick the assignment title from the first lines of the guideline, skipping cover-page boilerplate.
    1) a heading-like line with words such as 'assignment', 'project', 'report';
    2) otherwise the module line (e.g. 'CT108-3-3 Data Science' or 'Module: Data Science');
    3) otherwise the file name."""
    head = lines[:30]

    def heading_like(l):
        return (6 <= len(l) <= 110 and len(l.split()) <= 16 and not l.endswith(".")
                and re.search(r"[A-Za-z]{3}", l) and not _BOILERPLATE.search(l))

    for l in head:
        if heading_like(l) and _TITLE_WORDS.search(l):
            return l.strip(" :-–")
    for l in head:
        if _MODULE_CODE.search(l) or re.match(r"(?i)module\b", l):
            name = re.sub(r"(?i)^module\s*(code|name|title)?\s*[:\-–]\s*", "", l).strip(" :-–")
            if re.search(r"[A-Za-z]{3}", _MODULE_CODE.sub("", name)):     # has a name, not only a code
                return name
    return filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()


_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}


def _rule_based_analysis(text: str, filename: str) -> dict:
    """Fallback when no LLM: pull obvious facts out of the guideline with patterns."""
    from datetime import date as _date
    from dateutil import parser as dparser

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    low = text.lower()

    title = _guess_title(lines, filename)

    m = re.search(r"(?i)module\s*(?:code|name|title)?\s*[:\-]\s*(.+)", text)
    module = m.group(1).strip()[:60] if m else ""
    if not module:
        m = re.search(r"\b([A-Z]{2,5}\d{3,4}[A-Z0-9\-]*)\b", text)
        module = m.group(1) if m else ""

    deadline = ""
    for m in re.finditer(r"(?i)(due date|deadline|submission date|submit by|due on|due)\s*[:\-]?\s*(.{0,60})", text):
        try:
            d = dparser.parse(m.group(2), fuzzy=True, dayfirst=True, default=datetime(_date.today().year, 1, 1)).date()
        except (ValueError, OverflowError):
            continue
        if d >= _date.today():
            deadline = d.isoformat()
            break

    group_hits, indiv_hits = len(re.findall(r"\bgroups?\b|\bteam\b", low)), len(re.findall(r"\bindividual\b", low))
    is_group = group_hits > indiv_hits and group_hits >= 2
    size = 0
    m = re.search(r"(?i)(?:groups?|teams?) of (\d|two|three|four|five|six|seven|eight)\b", text) or \
        re.search(r"(?i)(\d)\s*(?:members|students)\s*(?:per|in each|in a)\s*(?:group|team)", text)
    if m:
        v = m.group(1).lower()
        size = int(v) if v.isdigit() else _NUMBER_WORDS.get(v, 0)
        is_group = True

    keys = ("deliverable", "submit", "word", "report", "marks", "requirement", "task", "must", "should",
            "include", "format", "page", "presentation", "system", "develop")
    picked = [l for l in lines if l != title and any(k in l.lower() for k in keys) and 25 <= len(l) <= 250][:6]
    summary = " ".join(picked)[:700]
    return {"title": title, "module": module, "deadline": deadline, "is_group": is_group, "group_size": size,
            "roles": [], "total_hours": 0, "summary": summary}


def analyse_guideline(text: str, filename: str) -> tuple[dict, str]:
    """Read the guideline and return (facts, source) where source is 'llm' or 'rules'.
    facts: title, module, deadline (ISO or ''), is_group, group_size, roles, total_hours, summary."""
    if llm_available():
        try:
            from datetime import date as _date
            from openai import OpenAI
            client = OpenAI(api_key=_get_secret("LLM_API_KEY"),
                            base_url=_get_secret("LLM_BASE_URL",
                                                 "https://generativelanguage.googleapis.com/v1beta/openai/"),
                            timeout=45)
            resp = client.chat.completions.create(
                model=_get_secret("LLM_MODEL", "gemini-2.5-flash"), temperature=0.1,
                messages=[{"role": "system", "content": ANALYSE_PROMPT.format(today=_date.today().isoformat())},
                          {"role": "user", "content": f"File name: {filename}\n\nGuideline:\n\"\"\"\n{text}\n\"\"\""}])
            data = _extract_json(resp.choices[0].message.content)
            roles = [str(r).strip()[:40] for r in data.get("roles") or [] if str(r).strip()][:8]
            facts = {"title": str(data.get("title") or "").strip()[:120],
                     "module": str(data.get("module") or "").strip()[:60],
                     "deadline": str(data.get("deadline") or "").strip()[:10],
                     "is_group": bool(data.get("is_group")),
                     "group_size": int(data.get("group_size") or 0) if str(data.get("group_size") or 0).isdigit() else 0,
                     "roles": roles,
                     "total_hours": float(data.get("total_hours") or 0),
                     "summary": str(data.get("summary") or "").strip()[:1200]}
            if facts["title"] or facts["summary"]:
                return facts, "llm"
        except Exception:
            pass
    return _rule_based_analysis(text, filename), "rules"
