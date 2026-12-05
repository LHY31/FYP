"""LLM task decomposition with validation and a rule-based fallback.

Uses any OpenAI-compatible API, configured in .streamlit/secrets.toml:
    LLM_API_KEY          = "..."
    LLM_BASE_URL         = "https://generativelanguage.googleapis.com/v1beta/openai/"   # Google Gemini (free tier)
    LLM_MODEL            = "gemini-2.5-flash"                                          # tried first
    LLM_FALLBACK_MODELS  = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]               # tried next, in order
Each model is tried in turn (timeout, rate limit, server error, unknown model or bad JSON -> next model);
the marking-scheme / template plan is only used when every model fails.
Groq also works: base url "https://api.groq.com/openai/v1", model e.g. "llama-3.3-70b-versatile".
"""
import json
import re
import time
from datetime import date, timedelta

from core import clock
from core.semester import Semester, resolve_deadline

from core.templates import (assign_roles, ensure_member_steps, infer_dependencies, match_template, member_role_names,
                            normalise_phase, order_by_phase, plan_from_guideline, split_long_steps)

SYSTEM_PROMPT = """You are an academic planning assistant for university students.
Break the assignment into concrete, ordered steps that the student (or group) can start immediately.
Rules:
- Plan in phases, in this order: "Prepare", "Design", "Implementation", "Documentation & presentation".
  For non-software work, Design = research / planning / outline and Implementation = doing the main work
  (writing, analysis, building). Skip a phase only if nothing belongs in it.
- Order the steps by dependency (e.g. ERD before tables, tables before queries, draft before proofreading).
- "after" lists the numbers (1 = the first step in your list) of EARLIER steps whose output this step really
  needs — real hand-offs only: (a) between phases, the first steps of a phase wait for the key outputs of the
  previous phase (e.g. create tables after the ERD); (b) a prerequisite the brief states (draft -> review ->
  submit). Steps of the same phase that can be done in parallel (e.g. each member's own queries) must NOT wait
  for each other, and never chain steps just because they are listed in order. Use [] when a step can start now.
- Every step takes at most 6 hours. Split anything bigger into smaller steps.
- Cover EVERY deliverable and requirement in the brief, not only the marking-scheme items: e.g. workload
  matrix, personal reflection, test data, documentation, presentation rehearsal, final submission.
- Each title starts with an action verb and has at most 12 words. Give a one-sentence description of what
  "done" looks like and realistic hours (0.5 to 6).
- Do NOT write any of the assignment content itself; only plan the work.
- If an assignment guideline document is provided, base the steps on its actual requirements
  (deliverables, sections, word counts, marking criteria, submission format).
{roles_rule}
- Aim for {n_steps} steps.
Respond with JSON only, in this exact shape:
{{"subtasks": [{{"phase": "Design", "title": "...", "description": "...", "est_hours": 2.5, "after": []{role_field}}}]}}"""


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


DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_FALLBACK_MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]
LLM_TIMEOUT = 90                     # seconds per model call
LLM_BUDGET = 100                     # seconds for one request across ALL models, then the rule-based fallback
MAX_LLM_CHARS = 12000                # guideline characters sent to the model (see trim_guideline)
MAX_BRIEF_CHARS = 60000              # text kept from the PDF / Word file itself (the rule-based reader uses all of it)


def llm_models() -> list[str]:
    """LLM_MODEL first, then LLM_FALLBACK_MODELS, without duplicates."""
    first = str(_get_secret("LLM_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL).strip()
    extra = _get_secret("LLM_FALLBACK_MODELS", DEFAULT_FALLBACK_MODELS)
    if isinstance(extra, str):
        extra = [m for m in re.split(r"[,\s]+", extra) if m]
    out = []
    for m in [first, *list(extra or [])]:
        m = str(m).strip()
        if m and m not in out:
            out.append(m)
    return out


def _client():
    from openai import OpenAI
    return OpenAI(api_key=_get_secret("LLM_API_KEY"),
                  base_url=_get_secret("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                  timeout=LLM_TIMEOUT, max_retries=0)          # retries are handled by trying the next model


def _short_error(e: Exception) -> str:
    """One short, readable reason for the fallback message."""
    import openai
    if isinstance(e, openai.APITimeoutError):
        return "timed out"
    if isinstance(e, openai.APIConnectionError):
        return "no connection"
    if isinstance(e, openai.APIStatusError):
        code, msg = e.status_code, str(getattr(e, "message", "") or e).lower()
        if code == 429:
            return "rate limit (429)"
        if code == 404 or "not found" in msg or "not supported" in msg:
            return "model not found"
        if code in (401, 403):
            return f"API key rejected ({code})"
        if code >= 500:
            return f"server error ({code})"
        return f"error {code}"
    if isinstance(e, (ValueError, json.JSONDecodeError)):
        return "invalid JSON"
    return type(e).__name__


def _rejects_reasoning(e: Exception) -> bool:
    import openai
    return isinstance(e, openai.BadRequestError) and "reason" in str(e).lower()


def chat_json(messages: list[dict], temperature: float, parse) -> tuple[object, str | None, list[str], list[dict]]:
    """Ask each model in llm_models() in turn until one returns JSON that `parse` accepts.

    The whole request stops after LLM_BUDGET seconds, whatever is left of the model list.
    Returns (result, model, errors, attempts). result/model are None when every model failed; errors holds one
    short "model: reason" per failed model; attempts holds {model, ok, seconds, reason} for each call (timing)."""
    import openai
    client = _client()
    errors, attempts = [], []
    started = time.perf_counter()
    for model in llm_models():
        # gemini-2.5 models think by default (slow); "none" switches thinking off. Other models: leave it out.
        extra = {"reasoning_effort": "none"} if model.startswith("gemini-2.5") else {}
        while True:
            left = LLM_BUDGET - (time.perf_counter() - started)
            if left < 10:                                   # total time limit: don't keep the student waiting
                errors.append(f"{model}: skipped (time limit of {LLM_BUDGET} s reached)")
                return None, None, errors, attempts
            t0 = time.perf_counter()
            try:
                resp = client.with_options(timeout=min(LLM_TIMEOUT, left)).chat.completions.create(
                    model=model, temperature=temperature, messages=messages, **extra)
                result = parse(_extract_json(resp.choices[0].message.content or ""))
                attempts.append({"model": model, "ok": True, "seconds": time.perf_counter() - t0, "reason": ""})
                return result, model, errors, attempts
            except Exception as e:
                reason = _short_error(e)
                attempts.append({"model": model, "ok": False, "seconds": time.perf_counter() - t0, "reason": reason})
                if extra and _rejects_reasoning(e):          # this model doesn't take the parameter: once without
                    extra = {}
                    continue
                errors.append(f"{model}: {reason}")
                if isinstance(e, (openai.AuthenticationError, openai.PermissionDeniedError)):
                    return None, None, errors, attempts      # same key for every model -> no point trying more
                break
    return None, None, errors, attempts


_KEEP_WORDS = re.compile(r"(?i)\b(task|question|deliverables?|submi(t|ssion)|requirements?|marking|rubric|criteria|"
                         r"marks?|grade|weight(age)?|assessment|report|word(s| count)|pages?|format|presentation|"
                         r"section|objectives?|scenario|implement|develop|design|evaluat\w*|individual|group|"
                         r"due|deadline|learning outcomes?)\b|\d+\s*(%|marks?)")
_DROP_WORDS = re.compile(r"(?i)\b(plagiari\w*|academic (integrity|misconduct)|turnitin|referencing (guide|style)|"
                         r"extenuating|mitigating|extension|appeal|appendix|harvard|apa style|copyright|"
                         r"declaration|disciplinary)\b")


def trim_guideline(text: str, limit: int = MAX_LLM_CHARS) -> str:
    """At most `limit` characters for the model. Keeps the start (title, module, deadline) and then the
    paragraphs about the task, deliverables and marking scheme; policy boilerplate goes first."""
    if len(text) <= limit:
        return text
    chunks = []
    for block in re.split(r"\n\s*\n", text):
        cur = ""
        for line in block.splitlines():                 # PDFs often have no blank lines: cut long blocks
            if cur and len(cur) + len(line) > 1500:
                chunks.append(cur)
                cur = ""
            cur += line + "\n"
        if cur.strip():
            chunks.append(cur)
    head, used, keep = 0, 0, set()
    while head < len(chunks) and used + len(chunks[head]) <= 1500:      # cover page: title, module, deadline
        keep.add(head)
        used += len(chunks[head])
        head += 1
    def score(i):
        c = chunks[i]
        return 3 * len(_KEEP_WORDS.findall(c)) / (1 + len(c) / 500) - 4 * len(_DROP_WORDS.findall(c))
    for i in sorted(range(head, len(chunks)), key=score, reverse=True):
        if score(i) <= 0:
            break
        if used + len(chunks[i]) <= limit:
            keep.add(i)
            used += len(chunks[i])
    return "\n".join(chunks[i].rstrip() for i in sorted(keep))[:limit]




def _clean_text(text: str, kind: str) -> str:
    text = re.sub(r"(\d)\s*\n\s*(st|nd|rd|th)\b", r"\1\2", text)          # superscript "3\nrd" -> "3rd"
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if not text:
        raise ValueError(f"No text found in the {kind}" + (" (it may be a scanned image)" if kind == "PDF" else ""))
    return text[:MAX_BRIEF_CHARS]


def extract_pdf_text(file) -> str:
    """Pull the text out of an uploaded assignment guideline PDF. Raises ValueError if nothing readable."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(file)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as e:
        raise ValueError(f"Could not read the PDF ({type(e).__name__})")
    return _clean_text(text, "PDF")


def _table_lines(rows: list[list[str]]) -> list[str]:
    """One line per table row, cells joined with ' – '. In a marking table (a header cell mentions marks / % /
    weight) a row becomes 'Literature review (15 marks)', so the marking-scheme reader finds it."""
    if not rows:
        return []
    header = [c.lower() for c in rows[0]]
    mark_col = next((i for i, h in enumerate(header) if re.search(r"marks?|%|weight|score|points", h)), None)
    unit = "%" if mark_col is not None and ("%" in header[mark_col] or "weight" in header[mark_col]) else " marks"
    lines = []
    for r, cells in enumerate(rows):
        if mark_col is not None and r > 0 and mark_col < len(cells):
            num = re.fullmatch(r"\s*(\d{1,3}(?:\.\d+)?)\s*(%|marks?)?\s*", cells[mark_col])
            name = next((c for i, c in enumerate(cells) if i != mark_col and re.search(r"[A-Za-z]{3}", c)
                         and not re.fullmatch(r"\d+", c)), "")
            if num and name:
                first, *rest_lines = name.splitlines()
                lines.append(f"{first[:80]} ({num.group(1)}{'%' if num.group(2) == '%' else unit})")
                lines += rest_lines + [c for i, c in enumerate(cells) if i != mark_col and c and c != name
                                       and not re.fullmatch(r"\d+", c)]
                continue
        lines.append(" – ".join(c for c in cells if c))
    return lines


def extract_docx_text(file) -> str:
    """Pull the text out of a Word (.docx) guideline with python-docx: paragraphs and tables in document order
    (merged table cells are counted once)."""
    try:
        import docx
        document = docx.Document(file)
    except Exception as e:
        raise ValueError(f"Could not read the Word file ({type(e).__name__})")
    lines = []
    try:                                     # the page header often holds the module code and name
        header = " ".join(p.text for p in document.sections[0].header.paragraphs if p.text.strip())
        if header.strip():
            lines.append(re.sub(r"\s+", " ", header).strip())
    except Exception:
        pass
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    def walk(parent):
        for el in parent.iterchildren():
            if el.tag == qn("w:p"):
                lines.append(Paragraph(el, document).text)
            elif el.tag == qn("w:tbl"):
                rows = []
                for row in Table(el, document).rows:
                    cells, seen = [], set()
                    for cell in row.cells:
                        if id(cell._tc) in seen:             # a merged cell appears once per grid column
                            continue
                        seen.add(id(cell._tc))
                        cells.append(cell.text.strip())
                    rows.append(cells)
                lines.extend(_table_lines(rows) + [""])
            elif el.tag in (qn("w:sdt"), qn("w:sdtContent"), qn("w:customXml")):
                walk(el)                                     # content controls wrap normal paragraphs / tables

    walk(document.element.body)
    return _clean_text("\n".join(lines), "Word file")


GUIDELINE_TYPES = ["pdf", "docx", "doc"]


def extract_guideline_text(file) -> str:
    """Text of an uploaded guideline: PDF or Word (.docx). Raises ValueError with a readable message."""
    name = (getattr(file, "name", "") or "").lower()
    if name.endswith(".docx"):
        return extract_docx_text(file)
    if name.endswith(".doc"):
        raise ValueError("Old Word files (.doc) can't be read — open it in Word and save it as .docx or PDF")
    return extract_pdf_text(file)


def _match_role(value, roles: list[str]) -> str | None:
    """Exact role, or the role a shortened name points to ('Member 2' -> 'Member 2 — Guests and room occupancy')."""
    v = str(value or "").strip()
    if v in roles:
        return v
    low = v.lower()
    for r in roles:
        if low and (r.lower() == low or r.lower().startswith(low + " ") or r.lower().startswith(low + " —")
                    or low.startswith(r.lower())):
            return r
    return None


def validate_subtasks(data: dict, roles: list[str] | None = None) -> list[dict]:
    """Check the LLM output has the right shape and sensible values; raise ValueError if not.
    Steps get a phase, are grouped by phase and are split if longer than MAX_STEP_HOURS."""
    items = data.get("subtasks") if isinstance(data, dict) else None
    if not isinstance(items, list) or not 2 <= len(items) <= 45:
        raise ValueError("subtasks must be a list of 2-45 items")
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
               "est_hours": round(hours * 2) / 2, "phase": normalise_phase(it.get("phase")),
               "after_n": it.get("after") if isinstance(it.get("after"), list) else []}
        if roles:
            row["role"] = _match_role(it.get("role"), roles)
        clean.append(row)
    for i, row in enumerate(clean):                  # step numbers -> titles of EARLIER steps (no cycles)
        nums = [int(n) for n in row.pop("after_n") if str(n).strip().isdigit()]
        row["after"] = list(dict.fromkeys(clean[n - 1]["title"] for n in nums if 1 <= n <= i))
    clean = infer_dependencies(order_by_phase(split_long_steps(clean)))
    if roles and any(r["role"] is None for r in clean):
        return assign_roles(clean, roles)      # steps the model left without a (valid) role get one from us
    return clean


def decompose(title: str, description: str, deadline_str: str, roles: list[str] | None = None,
              total_hours_hint: float | None = None,
              guideline_text: str | None = None) -> tuple[list[dict], str, str | None, str | None]:
    """Return (subtasks, source, error, model). source is 'llm', 'members', 'rubric' or 'template'; model is the LLM that
    made the plan; error lists each model's failure ("model: reason; ...") when the rule-based plan was used."""
    if llm_available():
        roles_rule = ("- This is a GROUP assignment with these roles (one per member): "
                      + "; ".join(f'"{r}"' for r in roles) + ".\n"
                      "  Give every step exactly one of these role names, spreading the workload fairly.\n"
                      "  If a role covers one member's area of the brief (e.g. \"Member 1 — Reservations\"), that "
                      "member does the steps for that area.\n"
                      "  If the brief says \"each member must ...\" (e.g. one optimisation strategy each, one "
                      "constraint / stored procedure / trigger each), create ONE SEPARATE step per role for it, "
                      "e.g. \"Member 2: design constraint, stored procedure and trigger\".\n"
                      "  Shared work (ERD, integration test, documentation, rehearsal, submission) is spread fairly."
                      if roles else "")
        role_field = ', "role": "<one of the role names, exactly>"' if roles else ""
        n_steps = "15-35" if roles else "6-15"
        brief = trim_guideline(guideline_text) if guideline_text else ""
        user_msg = (f"Assignment title: {title}\nDeadline: {deadline_str}\n"
                    + (f"Expected total effort: about {total_hours_hint} hours\n" if total_hours_hint else "")
                    + f"Description / brief:\n{description or '(see guideline document)'}"
                    + (f"\n\nAssignment guideline document (extracted from the uploaded file):\n\"\"\"\n{brief}\n\"\"\"" if brief else ""))
        messages = [{"role": "system", "content": SYSTEM_PROMPT.format(roles_rule=roles_rule, role_field=role_field,
                                                                         n_steps=n_steps)},
                    {"role": "user", "content": user_msg}]
        # low temperature -> consistent output (NFR: output consistency)
        subtasks, model, errors, _ = chat_json(messages, 0.2, lambda data: validate_subtasks(data, roles))
        if subtasks:
            return ensure_member_steps(subtasks, roles or [], guideline_text), "llm", None, model
        error = "; ".join(errors) or "no model configured"
    else:
        error = "No LLM API key configured"

    name = match_template(f"{title} {description} {guideline_text or ''}")
    subtasks, kind, _ = plan_from_guideline(guideline_text, name, total_hours_hint, roles)
    return assign_roles(subtasks, roles or []), kind, error, None


# ---------------- guideline analysis (fills the New Assignment form) ----------------
ANALYSE_PROMPT = """You read university assignment guideline documents and pull out the facts a student needs
to plan the work. Today's date is {today}. Respond with JSON only, in this exact shape:
{{"title": "short assignment title",
  "module": "module name or code, or empty",
  "deadline": "YYYY-MM-DD only if a submission date is written in the document, otherwise null",
  "deadline_week": the teaching week number if the submission is given as a week (e.g. "Week 10", "W10"), else null,
  "deadline_weekday": "Mon".."Sun" if a weekday is given together with that week, else null,
  "is_group": true or false,
  "group_size": number of students per group (e.g. "groups of 5" -> 5; for a range such as "4-5 members" use the
                larger number, 5), or 0 if individual / not stated,
  "roles": ["one role per group member (exactly group_size roles); empty list if individual"],
  "total_hours": realistic total hours of work for ONE student (or the whole group if group work), or 0,
  "summary": "3-6 short sentences: what must be delivered, format/length, key requirements and marking focus"}}
Rules: copy facts from the document. NEVER invent or calculate a deadline date: if the brief only says
"Week 10", return deadline null and deadline_week 10. Keep the summary factual and concise.
Title: use the case study / project name (e.g. a "Case Study:" line), combined with the module name if useful,
e.g. "Advanced Database Systems: Global Stay Hotel Group". Never use an instruction sentence such as
"In this assignment you are required to" or a learning-outcome line as the title.
Roles: if the brief gives each member their own area (e.g. "Member 1 — Reservations and room availability"),
return exactly those, written as "Member 1 — Reservations and room availability"; otherwise suitable role
names that fit the work."""

# cover-page boilerplate that is never the assignment title
_BOILERPLATE = re.compile(
    r"(?i)\b(universit(y|i)|college|institute|polytechnic|faculty|school of|department|centre for|"
    r"lecturer|tutor|supervisor|intake|student\s*(id|name|no|number)|tp\s?\d{5,}|hand[\s-]?out|"
    r"submission|due date|deadline|date of|issued|page\s+\d|copyright|all rights|confidential|"
    r"duration|weightage|word count|instructions?)\b")
_TITLE_WORDS = re.compile(r"(?i)\b(assignment|project|report|coursework|case study|essay|proposal|"
                          r"presentation|portfolio|lab(oratory)? (work|sheet)|individual|group work|dissertation)\b")
_MODULE_CODE = re.compile(r"\b[A-Z]{2,5}\d{3,4}[A-Z0-9\-]*\b")


_SENTENCE_LIKE = re.compile(r"(?i)\b(you|your|students?|required|must|should|will|shall|are to|is to)\b|"
                            r"\((?:[ACP]\d|PLO|CLO)|\bCLO\d|\bPLO\d|:\s*$")


def _case_title(text: str) -> str:
    """'Case Study: GLOBAL STAY HOTEL GROUP\n(GSHG)' -> 'Global Stay Hotel Group (GSHG)'."""
    m = re.search(r"(?im)^\s*case\s+study\s*[:\-–]\s*(.{3,80})$(?:\n\s*(\([A-Z0-9]{2,8}\)))?", text)
    if not m:
        return ""
    name = (m.group(1).strip() + (" " + m.group(2) if m.group(2) else "")).strip(" :-–")
    words = name.split()
    out = [w if re.fullmatch(r"\([A-Z0-9]{2,8}\)", w) or not w.isupper() else w.capitalize() for w in words]
    return " ".join(out)


def _module_name(lines: list[str]) -> str:
    """'CT004-3-3-ADVBS Advance Database Systems Group Assignment' -> 'Advance Database Systems'."""
    for l in lines[:40]:
        if _MODULE_CODE.search(l):
            name = _MODULE_CODE.sub("", l)
            name = re.sub(r"(?i)\b(group|individual)?\s*(assignment|coursework|project)\b.*$", "", name)
            name = re.sub(r"(?i)^\s*module\s*(code|name|title)?\s*[:\-–]\s*", "", name).strip(" :-–")
            if re.search(r"[A-Za-z]{3}", name) and len(name.split()) <= 8:
                return name
    return ""


def _guess_title(lines: list[str], filename: str, text: str = "") -> str:
    """Pick the assignment title, skipping cover-page boilerplate and instruction sentences.
    1) a 'Case Study:' line, with the module name in front if there is one;
    2) a heading-like line with words such as 'assignment', 'project', 'report';
    3) otherwise the module line (e.g. 'CT108-3-3 Data Science' or 'Module: Data Science');
    4) otherwise the file name."""
    case = _case_title(text or "\n".join(lines))
    if case:
        module = _module_name(lines)
        return f"{module}: {case}" if module else case
    head = lines[:30]

    def heading_like(l):
        return (6 <= len(l) <= 110 and len(l.split()) <= 16 and not l.endswith(".") and l[:1].isupper()
                and re.search(r"[A-Za-z]{3}", l) and not _BOILERPLATE.search(l) and not _SENTENCE_LIKE.search(l))

    for l in head:
        if heading_like(l) and _TITLE_WORDS.search(l):
            return l.strip(" :-–")
    for l in head:
        if _MODULE_CODE.search(l) or re.match(r"(?i)module\b", l):
            name = re.sub(r"(?i)^module\s*(code|name|title)?\s*[:\-–]\s*", "", l).strip(" :-–")
            if re.search(r"[A-Za-z]{3}", _MODULE_CODE.sub("", name)):     # has a name, not only a code
                return name
    return filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()


_BRACKET_CODE = re.compile(r"\(([A-Z][A-Z0-9]{1,7})\)")
_SUMMARY_KEYS = ("deliverable", "submit", "word", "report", "marks", "requirement", "task", "must", "should",
                 "include", "format", "page", "presentation", "system", "develop", "you will", "required",
                 "apply", "build", "design", "analys", "evaluat", "implement")


def _sentences(lines: list[str]) -> list[str]:
    """Re-join PDF lines into whole sentences. A PDF breaks lines mid-sentence, so lines are joined until a
    sentence ends (. ! ?); a short line without end punctuation followed by a capital is a heading and
    ends the block too, so headings don't get glued onto the next sentence."""
    blocks, cur = [], []
    for i, l in enumerate(lines):
        cur.append(l)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        heading = len(l) < 70 and not re.search(r"[,;:\-–]$|\b(and|or|the|of|to|a|an|in|with|for)$", l) \
            and nxt[:1].isupper() and not l[-1:] in ".!?"
        list_item = re.match(r"(\d{1,2}[.)]|[a-z][.)]|[-•*▪●])\s", nxt) or re.match(r"(\d{1,2}[.)]|[-•*▪●])\s", l)
        if l[-1:] in ".!?" or heading or list_item or not nxt:
            blocks.append(" ".join(cur))
            cur = []
    out = []
    for b in blocks:
        out += [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])", b) if x.strip()]
    return out


def _summary_sentences(lines: list[str], title: str, limit: int = 700) -> str:
    """Summary from whole sentences only: requirement-like sentences that start with a capital letter
    (not in the middle of a sentence) and end with . ! or ?"""
    picked, total = [], 0
    for s in _sentences(lines):
        if s == title or not (25 <= len(s) <= 300) or not re.match(r"[A-Z0-9\"'(]", s) \
                or s[-1] not in ".!?" or _BOILERPLATE.search(s[:40]) and len(s) < 60:
            continue
        if not any(k in s.lower() for k in _SUMMARY_KEYS):
            continue
        if total + len(s) > limit or len(picked) == 6:
            break
        picked.append(s)
        total += len(s) + 1
    return " ".join(picked)


_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_N = r"(\d{1,2}|two|three|four|five|six|seven|eight)"
_GROUP_SIZE = [
    # "groups of 4", "a group of (4-5) members", "teams of 4 to 5", "groups of four or five", "groups of up to 5"
    re.compile(rf"(?i)\b(?:groups?|teams?)\s+of\s+(?:up\s+to\s+|maximum\s+(?:of\s+)?|max\.?\s+)?\(?\s*{_N}"
               rf"(?:\s*(?:-|–|—|to|or)\s*{_N})?\s*\)?"),
    # "4-5 members per group", "(4–5) students in each group", "5 members in a team"
    re.compile(rf"(?i)\(?\s*{_N}(?:\s*(?:-|–|—|to|or)\s*{_N})?\s*\)?\s*(?:members|students|people|persons)\s*"
               rf"(?:per|in each|in a|for each|each)\s*(?:group|team)"),
    # "maximum of 5 members", "minimum 4 and maximum 5 students"
    re.compile(rf"(?i)\bmaximum\s+(?:of\s+)?{_N}\s*(?:members|students)"),
]


def group_size_range(text: str) -> tuple[int, int]:
    """(smallest, largest) group size the brief states, e.g. 'a group of (4-5) members' -> (4, 5);
    (0, 0) when it says nothing. The largest is used for the number of roles."""
    num = lambda v: int(v) if v and v.isdigit() else _NUMBER_WORDS.get((v or "").lower(), 0)
    for pat in _GROUP_SIZE:
        m = pat.search(text or "")
        if m:
            vals = [num(v) for v in m.groups() if v]
            vals = [v for v in vals if 1 < v <= 12]
            if vals:
                return min(vals), max(vals)
    return 0, 0


def _rule_based_analysis(text: str, filename: str) -> dict:
    """Fallback when no LLM: pull obvious facts out of the guideline with patterns."""

    text = re.sub(r"(?im)\s*page\s+\d+\s+of\s+\d+\s*$", "", text)          # page headers / footers
    raw = [l.strip() for l in text.splitlines() if l.strip()]
    repeated = {l for l in raw if raw.count(l) >= 3}                          # the same line on every page
    lines = [l for i, l in enumerate(raw) if l not in repeated or raw.index(l) == i]
    low = text.lower()

    title = _guess_title(lines, filename, text)

    m = re.search(r"(?i)module\s*(?:code|name|title)?\s*[:\-]\s*(.+)", text)
    module = m.group(1).strip()[:60] if m else ""
    if not module:                                   # a module code anywhere, e.g. "CT108-3-3-DSC"
        m = _MODULE_CODE.search(text)
        module = m.group(0) if m else ""
    if not module:                                   # a code in brackets in the title, e.g. "... (DMTA)"
        m = _BRACKET_CODE.search(title)
        module = m.group(1) if m else ""

    deadline = ""                                     # decided in finish_deadline()

    group_hits, indiv_hits = len(re.findall(r"\bgroups?\b|\bteam\b", low)), len(re.findall(r"\bindividual\b", low))
    is_group = group_hits > indiv_hits and group_hits >= 2
    lo, size = group_size_range(text)
    if size:
        is_group = True

    summary = _summary_sentences(lines, title)
    roles = member_role_names(text)                  # 'Member 1 — Reservations ...' sections -> one role each
    if roles:
        is_group, size = True, max(size, len(roles))
    return {"title": title, "module": module, "deadline": deadline, "is_group": is_group, "group_size": size,
            "group_size_text": (f"{lo}–{size}" if lo and lo != size else str(size)) if size else "",
            "roles": roles, "total_hours": 0, "summary": summary}


def _int_or_none(v):
    try:
        n = int(str(v).strip())
        return n if 1 <= n <= 30 else None
    except (TypeError, ValueError):
        return None


# ---------------- deadline: stated date -> teaching week -> estimated ----------------
_DUE_WORDS = re.compile(r"(?i)\b(due(?:\s+date|\s+on|\s+by)?|deadline|submission(?:\s+date)?|submit(?:ted)?(?:\s+by)?|"
                        r"hand(?:ed)?[\s-]?in)\b")
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                        "dec"], 1)}
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
       r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_RE = re.compile(
    rf"(?i)\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?[\s\-/.,]+{_MON}\.?,?(?:[\s\-/.,]+(\d{{4}}))?\b"   # 3rd January 2027
    rf"|\b{_MON}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?(?:\s+(\d{{4}}))?\b"                               # January 3, 2027
    r"|\b(\d{4})-(\d{1,2})-(\d{1,2})\b"                                                              # 2027-01-03
    r"|\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")                                                      # 03/01/2027
_WEEK_RE = re.compile(r"(?i)\b(?:(mon|tue|wed|thu|fri|sat|sun)[a-z]*[\s,]+(?:of\s+)?)?(?:the\s+)?(?:end\s+of\s+)?"
                      r"(?:teaching\s+)?week\s*(\d{1,2})\b(?:[\s,(]+(mon|tue|wed|thu|fri|sat|sun)[a-z]*)?")
_W_RE = re.compile(r"\bW(\d{1,2})\b")                     # 'W10' (capital W only, to avoid noise)


def _date_from_match(m: re.Match, today: date) -> date | None:
    g = m.groups()
    try:
        if g[0]:                                          # day month [year]
            day, month, year = int(g[0]), _MONTHS[g[1][:3].lower()], g[2]
        elif g[3]:                                        # month day [year]
            day, month, year = int(g[4]), _MONTHS[g[3][:3].lower()], g[5]
        elif g[6]:                                        # ISO
            return date(int(g[6]), int(g[7]), int(g[8]))
        else:                                             # d/m/y (day first, as in Malaysia / UK)
            y = int(g[11])
            return date(y + 2000 if y < 100 else y, int(g[10]), int(g[9]))
        if year:
            return date(int(year), month, day)
        d = date(today.year, month, day)                  # no year: the next such date (a recent one is fine)
        return d if d >= today - timedelta(days=60) else date(today.year + 1, month, day)
    except (ValueError, KeyError):
        return None


def all_stated_dates(text: str, today: date) -> set[date]:
    return {d for m in _DATE_RE.finditer(text or "") if (d := _date_from_match(m, today))}


def find_deadline(text: str, today: date) -> tuple[date | None, int | None, str | None]:
    """Rule-based: (date stated near due / deadline / submission words, 'Week N' near them, weekday for that
    week). Dates after the word win over dates before it (e.g. a hand-out date on the line above)."""
    text = re.sub(r"[ \t]+", " ", text or "")
    windows = [(text[m.end():m.end() + 120], text[max(0, m.start() - 60):m.start()]) for m in _DUE_WORDS.finditer(text)]
    for after, _ in windows:
        for m in _DATE_RE.finditer(after):
            if d := _date_from_match(m, today):
                return d, None, None
    for after, before in windows:
        for chunk in (after, before):
            wm = _WEEK_RE.search(chunk)
            if wm and 1 <= int(wm.group(2)) <= 30:
                return None, int(wm.group(2)), (wm.group(3) or wm.group(1) or "").title()[:3] or None
            wm = _W_RE.search(chunk)
            if wm and 1 <= int(wm.group(1)) <= 30:
                return None, int(wm.group(1)), None
    for _, before in windows:
        dates = [d for m in _DATE_RE.finditer(before) if (d := _date_from_match(m, today))]
        if dates:
            return dates[-1], None, None
    return None, None, None


def finish_deadline(facts: dict, text: str, sem: Semester, today: date) -> dict:
    """Decide the deadline: a date written in the brief -> 'Week N' -> estimated (end of the semester).
    An AI date is only kept if that date really appears in the text (the AI must never invent one)."""
    rule_date, rule_week, rule_day = find_deadline(text, today)
    ai_date = None
    try:
        ai_date = date.fromisoformat(facts.get("deadline") or "")
    except ValueError:
        pass
    if ai_date and ai_date not in all_stated_dates(text, today):
        ai_date = None
    ai_week = facts.get("deadline_week")
    if ai_week and not re.search(rf"(?i)\bweek\s*{ai_week}\b|\bW{ai_week}\b", text or ""):
        ai_week = None
    stated = ai_date or rule_date
    week = rule_week or ai_week
    weekday = rule_day or facts.get("deadline_weekday")
    deadline, source, wk = resolve_deadline(stated, week, weekday, sem, today)
    facts.update(deadline=deadline.isoformat(), deadline_source=source, deadline_week=wk if source != "default"
                 else (week or wk), deadline_weekday=weekday if week else None,
                 deadline_week_unresolved=bool(week and not stated and not sem.known))
    return facts


def _parse_facts(data: dict) -> dict:
    roles = [str(r).strip()[:40] for r in data.get("roles") or [] if str(r).strip()][:8]
    facts = {"title": str(data.get("title") or "").strip()[:120],
             "module": str(data.get("module") or "").strip()[:60],
             "deadline": str(data.get("deadline") or "").strip()[:10],
             "deadline_week": _int_or_none(data.get("deadline_week")),
             "deadline_weekday": (str(data.get("deadline_weekday") or "").strip()[:3].title() or None),
             "is_group": bool(data.get("is_group")),
             "group_size": int(data.get("group_size") or 0) if str(data.get("group_size") or 0).isdigit() else 0,
             "roles": roles,
             "total_hours": float(data.get("total_hours") or 0),
             "summary": str(data.get("summary") or "").strip()[:1200]}
    if not (facts["title"] or facts["summary"]):
        raise ValueError("empty analysis")              # counts as invalid JSON -> next model
    return facts


def analyse_guideline(text: str, filename: str, sem: Semester | None = None) -> tuple[dict, str]:
    """Read the guideline and return (facts, source) where source is 'llm' or 'rules'.
    facts: title, module, deadline (ISO or ''), is_group, group_size, roles, total_hours, summary,
    model (the LLM used, or None) and llm_error (why the AI wasn't used, or None)."""
    error = None
    if llm_available():
        messages = [{"role": "system", "content": ANALYSE_PROMPT.format(today=clock.today().isoformat())},
                    {"role": "user", "content": f"File name: {filename}\n\nGuideline:\n\"\"\"\n"
                                                f"{trim_guideline(text)}\n\"\"\""}]
        facts, model, errors, _ = chat_json(messages, 0.1, _parse_facts)
        if facts:
            lo, hi = group_size_range(text)
            if hi:                                       # e.g. "a group of (4-5) members" -> 5 roles, show "4–5"
                facts.update(group_size=hi, is_group=True, group_size_text=f"{lo}–{hi}" if lo != hi else str(hi))
            members = member_role_names(text)
            if members:
                facts.update(roles=members, is_group=True, group_size=max(facts["group_size"], len(members)))
            elif facts["group_size"] and len(facts["roles"]) > facts["group_size"]:
                facts["roles"] = facts["roles"][:facts["group_size"]]
            return finish_deadline({**facts, "model": model, "llm_error": None}, text, sem or Semester(),
                                   clock.today()), "llm"
        error = "; ".join(errors)
    return finish_deadline({**_rule_based_analysis(text, filename), "model": None, "llm_error": error}, text,
                           sem or Semester(), clock.today()), "rules"


# ---------------- "Break down further": split one step into smaller ones ----------------
BREAKDOWN_PROMPT = """You help a university student split ONE step of their assignment plan into smaller steps.
Return 2-6 smaller steps, in the order they should be done, that together do exactly the same work.
Rules:
- Each title starts with an action verb and has at most 12 words; one-sentence description of what "done"
  looks like; realistic hours.
- The hours of the smaller steps must add up to {hours} hours in total.
- Do NOT write any of the assignment content itself; only plan the work.
Respond with JSON only, in this exact shape:
{{"subtasks": [{{"title": "...", "description": "...", "est_hours": 1.5}}]}}"""


def _fit_hours(parts: list[dict], total: float) -> list[dict]:
    """Scale the parts so they add up to `total` exactly, in half hours (at least 0.5 each)."""
    raw = [max(float(p["est_hours"]), 0.1) for p in parts]
    f = total / sum(raw)
    hours = [max(0.5, round(h * f * 2) / 2) for h in raw]
    diff = round((total - sum(hours)) * 2) / 2
    i = 0
    while abs(diff) >= 0.5 and i < 100:               # move half hours to / from the biggest parts
        k = max(range(len(hours)), key=lambda j: hours[j]) if diff < 0 else min(range(len(hours)), key=lambda j: hours[j])
        step = 0.5 if diff > 0 else -0.5
        if hours[k] + step >= 0.5:
            hours[k] += step
            diff -= step
        i += 1
    return [{**p, "est_hours": h} for p, h in zip(parts, hours)]


def _equal_parts(step: dict) -> list[dict]:
    h = float(step["est_hours"])
    n = int(min(6, max(2, -(-h // 2))))
    return _fit_hours([{"title": f"{step['title']} (part {k} of {n})"[:120],
                        "description": step.get("description") or "", "est_hours": 1} for k in range(1, n + 1)], h)


def break_down_step(step: dict, assignment_title: str = "", context: str = "") -> tuple[list[dict], str, str | None]:
    """Split one step into 2-6 smaller steps that replace it. They keep the step's role and phase, and their
    hours add up to the original hours. Returns (steps, source, error): source is the model name, or 'rules'
    (equal parts) when the AI is not available."""
    total = float(step["est_hours"])
    keep = {k: step.get(k) for k in ("role", "phase") if step.get(k)}
    error = "No LLM API key configured"
    if llm_available() and total >= 1:
        def parse(data):
            items = data.get("subtasks") if isinstance(data, dict) else None
            if not isinstance(items, list) or not 2 <= len(items) <= 6:
                raise ValueError("need 2-6 steps")
            out = [{"title": str(i.get("title", "")).strip()[:120], "description": str(i.get("description", "")).strip()[:300],
                    "est_hours": float(i.get("est_hours") or 1)} for i in items]
            if any(not o["title"] for o in out):
                raise ValueError("empty title")
            return out
        user_msg = (f"Assignment: {assignment_title}\n" + (f"Context: {context[:1500]}\n" if context else "")
                    + f"Step to split: {step['title']}\nWhat 'done' looks like: {step.get('description') or '-'}\n"
                    f"Hours for this step: {total:g}")
        parts, model, errors, _ = chat_json([{"role": "system", "content": BREAKDOWN_PROMPT.format(hours=f"{total:g}")},
                                             {"role": "user", "content": user_msg}], 0.2, parse)
        if parts:
            if total < len(parts) * 0.5:
                parts = parts[:int(total / 0.5)]
            return [{**p, **keep} for p in _fit_hours(parts, total)], model, None
        error = "; ".join(errors)
    return [{**p, **keep} for p in _equal_parts(step)], "rules", error
