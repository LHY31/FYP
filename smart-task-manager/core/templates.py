"""Rule-based task templates: fallback when the LLM is unavailable, or chosen by the user.

Each step has a share of the total estimated hours. When a guideline (PDF or Word) has a marking scheme, the plan is
built from its marking components instead (build_from_rubric).
"""
import re

TEMPLATES = {
    "Written report / essay": {
        "keywords": ["report", "essay", "write", "literature", "review", "paper", "article"],
        "default_hours": 20,
        "steps": [
            ("Understand the brief and marking rubric", "Read the question and rubric; list what must be covered.", 0.05),
            ("Research and collect sources", "Find journals/books; save references in APA format.", 0.20),
            ("Plan the outline", "Decide headings and the main point of each section.", 0.10),
            ("Write the first draft", "Write all sections without polishing.", 0.35),
            ("Revise and improve the draft", "Improve arguments, add missing evidence, fix flow.", 0.15),
            ("Format, references and proofread", "Apply formatting, check citations, spelling and Turnitin.", 0.10),
            ("Final check and submit", "Compare with the rubric one last time and submit.", 0.05),
        ],
    },
    "Programming / system project": {
        "keywords": ["system", "app", "application", "program", "code", "coding", "develop", "website", "software", "database"],
        "default_hours": 40,
        "steps": [
            ("Analyse requirements", "List the functional and non-functional requirements.", 0.08),
            ("Design the system", "Draw the architecture, database design and UI sketches.", 0.12),
            ("Set up the project and environment", "Create the repository, install libraries, base structure.", 0.05),
            ("Implement core features", "Build the main functions first.", 0.35),
            ("Implement remaining features", "Build secondary features and the user interface.", 0.15),
            ("Test and fix bugs", "Test each feature, record test cases, fix bugs.", 0.12),
            ("Write documentation", "Write the report or user guide with screenshots.", 0.10),
            ("Final review and submit", "Check everything runs, package and submit.", 0.03),
        ],
    },
    "Presentation": {
        "keywords": ["presentation", "present", "slides", "pitch", "poster", "demo"],
        "default_hours": 12,
        "steps": [
            ("Understand the requirements", "Check the time limit, audience and marking criteria.", 0.05),
            ("Research the content", "Collect the key points, data and examples.", 0.25),
            ("Create the storyline", "Plan the slide order and the key message of each slide.", 0.15),
            ("Design the slides", "Build the slides with visuals and little text.", 0.30),
            ("Rehearse", "Practise out loud and time yourself at least twice.", 0.20),
            ("Final polish", "Fix the slides after rehearsal and prepare for Q&A.", 0.05),
        ],
    },
    "Final year project / thesis": {
        "keywords": ["fyp", "final year", "thesis", "dissertation", "capstone", "research project"],
        "default_hours": 120,
        "steps": [
            ("Confirm scope and objectives with the supervisor", "Agree on the aim, objectives and deliverables.", 0.04),
            ("Literature review", "Review domain research, similar systems and technical options.", 0.14),
            ("Data gathering", "Run the survey/interviews or collect the dataset.", 0.08),
            ("Data analysis / design", "Analyse the data and design the system or model.", 0.12),
            ("Implementation", "Develop the system or model.", 0.30),
            ("Testing and evaluation", "Test, evaluate and record the results.", 0.10),
            ("Write the report chapters", "Write the chapters with figures and discussion.", 0.15),
            ("Supervisor review and corrections", "Send drafts, apply feedback.", 0.04),
            ("Final formatting and submission", "Appendices, Turnitin, poster, submit.", 0.03),
        ],
    },
    "Exam / test revision": {
        "keywords": ["exam", "test", "quiz", "revision", "revise", "midterm", "final exam"],
        "default_hours": 15,
        "steps": [
            ("List the topics to revise", "Use the syllabus to list all examinable topics.", 0.05),
            ("Revise topics (part 1)", "Summarise notes for the first half of the topics.", 0.30),
            ("Revise topics (part 2)", "Summarise notes for the second half of the topics.", 0.30),
            ("Do past-year papers", "Answer under timed conditions.", 0.25),
            ("Review weak areas", "Go back to the topics you got wrong.", 0.10),
        ],
    },
    "General assignment": {
        "keywords": [],
        "default_hours": 10,
        "steps": [
            ("Understand the task", "Read the instructions and note the requirements.", 0.10),
            ("Research and plan", "Collect information and plan your approach.", 0.25),
            ("Do the main work", "Complete the main part of the assignment.", 0.45),
            ("Review and improve", "Check against the requirements and fix issues.", 0.15),
            ("Submit", "Final check and submit.", 0.05),
        ],
    },
}


def match_template(text: str) -> str:
    """Pick the template whose keywords appear most in the title/description."""
    text = (text or "").lower()
    best, best_hits = "General assignment", 0
    for name, t in TEMPLATES.items():
        hits = sum(1 for k in t["keywords"] if k in text)
        if hits > best_hits:
            best, best_hits = name, hits
    return best


MAX_SUBMIT_HOURS = 2.0          # submitting is a short job, however big the assignment is


def is_submission(step: dict) -> bool:
    """The final submission step (not the Turnitin check)."""
    return step.get("kind") == "submit" or (step.get("kind") != "turnitin"
                                            and bool(re.search(r"(?i)\bsubmi(t|ssion)\b", step.get("title", ""))))


def group_hours(default_hours: float, members: int) -> float:
    """Estimated total for a group when the student gives no hours: more people -> more work in total
    (2 people share the individual estimate; every extra person adds half of it)."""
    return default_hours * max(1.0, members / 2)


def build_from_template(name: str, total_hours: float | None = None, members: int = 1) -> list[dict]:
    """Template steps with hours from their shares. The submission step is kept short (at most MAX_SUBMIT_HOURS)
    and the hours it would have had are shared out over the other steps, so the total stays the same."""
    t = TEMPLATES[name]
    total = total_hours or group_hours(t["default_hours"], members)
    rows = [{"title": title, "description": desc, "share": share} for title, desc, share in t["steps"]]
    fixed = {i: min(total * r["share"], MAX_SUBMIT_HOURS) for i, r in enumerate(rows) if is_submission(r)}
    rest = sum(r["share"] for i, r in enumerate(rows) if i not in fixed) or 1
    left = total - sum(fixed.values())
    out = []
    for i, r in enumerate(rows):
        h = fixed[i] if i in fixed else left * r["share"] / rest
        out.append({"title": r["title"], "description": r["description"], "est_hours": max(0.5, round(h * 2) / 2)})
    return out


# Which kinds of step suit which kind of role. Matched against the role name the user typed.
ROLE_SKILLS = {
    ("manager", "lead", "leader", "pm", "coordinator", "scrum"):
        ["requirement", "brief", "rubric", "scope", "objective", "plan", "outline", "storyline", "review",
         "submit", "submission", "supervisor", "final check", "understand"],
    ("developer", "programmer", "engineer", "coder", "backend", "frontend", "dev"):
        ["implement", "set up", "build", "code", "develop", "feature", "environment", "database", "repository"],
    ("tester", "qa", "quality"):
        ["test", "bug", "evaluat", "verify", "check"],
    ("designer", "ui", "ux", "artist"):
        ["design", "slide", "sketch", "visual", "ui", "poster", "format"],
    ("researcher", "analyst", "research"):
        ["research", "literature", "source", "data", "analys", "survey", "collect", "reference"],
    ("writer", "editor", "documentation", "documenter"):
        ["write", "draft", "document", "report", "proofread", "chapter", "revise"],
    ("presenter", "speaker"):
        ["rehearse", "present", "q&a", "practise"],
}


def assign_roles(subtasks: list[dict], roles: list[str]) -> list[dict]:
    """Give each step without a role to the role whose skills match it best, keeping the hours fair.

    A role that already has its fair share of hours does not get another matching step;
    steps nobody matches go to whoever has the fewest hours so far.
    """
    if not roles:
        return subtasks
    total = sum(float(s["est_hours"]) for s in subtasks) or 1
    fair_share = total / len(roles)
    load = {r: 0.0 for r in roles}

    def skills(role):
        name = role.lower()
        return [kw for keys, kws in ROLE_SKILLS.items() if any(k in name.split() or k in name for k in keys)
                for kw in kws]

    role_skills = {r: skills(r) for r in roles}
    for s in subtasks:                                   # the leader (first role) submits, as with the Turnitin rule
        if is_submission(s) and s.get("role") not in load:
            s["role"] = roles[0]
    for s in subtasks:                                   # steps that already have a valid role keep it
        if s.get("role") in load:
            load[s["role"]] += float(s["est_hours"])
    for s in subtasks:
        if s.get("role") in load:
            continue
        text = f"{s['title']} {s.get('description', '')}".lower()
        scored = sorted(roles, key=lambda r: (-sum(kw in text for kw in role_skills[r]), load[r]))
        best = scored[0]
        matches = sum(kw in text for kw in role_skills[best])
        if matches == 0 or load[best] >= fair_share:
            best = min(roles, key=lambda r: load[r])
        s["role"] = best
        load[best] += float(s["est_hours"])
    return give_everyone_work(subtasks, roles)


def _movable(step: dict) -> bool:
    return step.get("kind") not in ("submit", "turnitin") and not _NO_SPLIT.search(step["title"])


def give_everyone_work(steps: list[dict], roles: list[str]) -> list[dict]:
    """A role with no step gets one: first a step moved from the busiest member who has two or more, else the
    longest step is split in two and the idle member does the second half. The submission and Turnitin steps
    never move."""
    for _ in range(len(roles) * 4):
        count = {r: 0 for r in roles}
        load = {r: 0.0 for r in roles}
        for s in steps:
            if s.get("role") in count:
                count[s["role"]] += 1
                load[s["role"]] += float(s["est_hours"])
        idle = [r for r in roles if count[r] == 0]
        if not idle:
            break
        donors = sorted((r for r in roles if count[r] >= 2), key=lambda r: -load[r])
        spare = [s for s in steps if donors and s.get("role") == donors[0] and _movable(s)]
        if spare:
            max(spare, key=lambda s: float(s["est_hours"]))["role"] = idle[0]
            continue
        big = [s for s in steps if _movable(s) and float(s["est_hours"]) >= 1]
        if not big:
            break
        s = max(big, key=lambda x: float(x["est_hours"]))
        h = float(s["est_hours"])
        first = max(0.5, round(h) / 2)                      # half of it, in whole half-hours
        titles = [t[:120] for t in part_names(s, 2)]
        if titles[0] == titles[1] or any(t in {x["title"] for x in steps} for t in titles):
            titles = [f"{s['title']} (part 1 of 2)"[:120], f"{s['title']} (part 2 of 2)"[:120]]
        a = {**s, "title": titles[0], "est_hours": first, "after": list(s.get("after") or [])}
        b = {**s, "title": titles[1], "est_hours": max(0.5, h - first), "role": idle[0],
             "after": list(s.get("after") or [])}
        i = steps.index(s)
        steps = remap_after(steps[:i] + [a, b] + steps[i + 1:], {s["title"]: titles})
    return steps


# Suggested group roles for each kind of assignment (first role goes to the person creating it).
ROLE_PRESETS = {
    "Programming / system project": ["Project Manager", "Developer", "Tester", "UI Designer", "Developer 2"],
    "Written report / essay": ["Leader", "Researcher", "Writer", "Editor"],
    "Presentation": ["Leader", "Researcher", "Designer", "Presenter"],
    "Final year project / thesis": ["Leader", "Researcher", "Developer", "Writer"],
    "Exam / test revision": ["Leader", "Researcher", "Writer"],
    "General assignment": ["Leader", "Researcher", "Writer", "Editor"],
}


def suggest_roles(template_name: str, n: int) -> list[str]:
    """n role names that suit this kind of assignment; extra people become 'Member 2', 'Member 3', ..."""
    preset = ROLE_PRESETS.get(template_name, ROLE_PRESETS["General assignment"])
    return [preset[i] if i < len(preset) else f"Member {i + 1}" for i in range(n)]


# ---------------- marking scheme -> plan (rule-based, used when there is no LLM) ----------------
_MARK_LINE = re.compile(
    r"^(?P<name>.*?[A-Za-z].*?)\s*[\(\[]?\s*[-–—:=]?\s*(?P<marks>\d{1,3}(?:\.\d+)?)\s*"
    r"(?:%|marks?|pts|points)\s*[\)\]]?\s*[.;]?$", re.I)
_IGNORE = re.compile(r"(?i)\b(total|penalt|late|turnitin|similarity|deduct|plagiari|pass mark)")
_LEAD = re.compile(r"(?i)^\s*(?:[-•*·▪]|\(?[a-z0-9]{1,3}[.)]|part\s+[a-z0-9]+[:.)-]?|section\s+\d+[:.)-]?)\s*")
_LABEL = re.compile(r"(?i)^(?:marks?|marking(?:\s+(?:scheme|criteria|rubric))?|weight(?:age|ing)?|"
                    r"assessment(?:\s+criteria)?|breakdown)\s*[:\-–]\s*")


def find_marking_components(text: str) -> list[dict]:
    """Find marking components such as 'Literature review (15 marks)', 'Implementation 25%' or
    'Evaluation - 20 marks'. Returns [{name, marks}] in document order, or [] unless 2-15 are found."""
    found, seen = [], set()
    lines = [sent for raw in (text or "").splitlines()           # one sentence at a time, so a scheme inside
             for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", raw)]   # a longer paragraph is still found
    for raw in lines:
        for part in re.split(r"[;,](?![^()]*\))", raw):          # 'Report 40%, System 40%' -> two parts
            part = part.strip()
            if not part or len(part) > 120 or _IGNORE.search(part):
                continue
            m = _MARK_LINE.match(part)
            if not m:
                continue
            name = _LABEL.sub("", _LEAD.sub("", m.group("name"))).strip(" -–—:=()[].\t")
            if name.count("(") > name.count(")"):              # 'Presentation (system demo) (20%)'
                name += ")"
            marks = float(m.group("marks"))
            words = name.split()
            if not (3 <= len(name) <= 80) or not 0 < marks <= 100 or len(words) > 10 \
                    or not re.search(r"[A-Za-z]{3}", name) or name.lower() in seen:
                continue
            seen.add(name.lower())
            found.append({"name": name[0].upper() + name[1:], "marks": marks})
    if len(found) < 2:
        found = _merge_components(found, _marking_blocks(text or ""))
    return found if 2 <= len(found) <= 15 else []


_BLOCK_HEAD = re.compile(r"^\s*(\d{1,2})[.)]?\s+([A-Za-z][^%]{2,70}?)\s*(?:(\d{1,3}(?:\.\d+)?)\s*(%|marks?))?\s*$", re.I)
_LONE_MARK = re.compile(r"^\s*(\d{1,3}(?:\.\d+)?)\s*(%|marks?)\s*$", re.I)
_SUB_ITEM = re.compile(r"^\s*\(?[a-z][.)]\s+(.{2,80})$")


def _marking_blocks(text: str) -> list[dict]:
    """Marking tables that a PDF splits over several lines:
        1 Design / a) ER Model / b) Constraints ... / 30%
    A numbered heading, optional a) b) sub-items, then a line holding only the marks."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    start = next((i for i, l in enumerate(lines)
                  if re.search(r"(?i)assessment criteria|marking (scheme|criteria|rubric|guide)|marks allocated", l)), None)
    if start is None:
        return []
    out, cur = [], None
    for l in lines[start + 1:start + 80]:
        head = _BLOCK_HEAD.match(l)
        if head and not _IGNORE.search(l):
            cur = {"name": head.group(2).strip(" -–:"), "marks": None, "parts": []}
            out.append(cur)
            if head.group(3):
                cur["marks"] = float(head.group(3))
            continue
        if cur is None:
            continue
        lone = _LONE_MARK.match(l)
        if lone and cur["marks"] is None:
            cur["marks"] = float(lone.group(1))
        elif (sub := _SUB_ITEM.match(l)) and cur["marks"] is None:
            cur["parts"].append(sub.group(1).strip())
    return [{"name": c["name"][0].upper() + c["name"][1:], "marks": c["marks"], "parts": c["parts"]}
            for c in out if c["marks"] and 0 < c["marks"] <= 100 and re.search(r"[A-Za-z]{3}", c["name"])]


def _merge_components(a: list[dict], b: list[dict]) -> list[dict]:
    return b if len(b) >= 2 else a          # the table read is complete; line matches would only duplicate it


def build_from_rubric(components: list[dict], total_hours: float) -> list[dict]:
    """Plan = read the rubric (~5%) + one step per marking component (~85%, by marks) + review & submit (~10%)."""
    total_marks = sum(c["marks"] for c in components) or 1

    def h(x):
        return max(0.5, round(x * 2) / 2)

    steps = [{"title": "Read the guideline and marking rubric",
              "description": "List every deliverable and what earns the marks for each component.",
              "est_hours": h(total_hours * 0.05)}]
    for c in components:
        share = c["marks"] / total_marks
        steps.append({"title": f"Complete: {c['name']}"[:120],
                      "description": f"Worth {c['marks']:g} marks ({share:.0%} of the grade)."
                                     + (f" Covers: {'; '.join(c['parts'])}." if c.get("parts") else ""),
                      "est_hours": h(total_hours * 0.85 * share), "parts": list(c.get("parts") or []),
                      "component": c["name"], "marks": c["marks"]})
    steps.append({"title": "Review against the rubric and format",
                  "description": "Tick off every rubric item, fix formatting and references.",
                  "est_hours": h(total_hours * 0.10 - 0.5)})
    steps.append({"title": "Submit the assignment", "description": "Upload the final files before the deadline.",
                  "est_hours": 0.5, "kind": "submit"})
    return steps


def query_count(text: str, n_members: int = 0) -> int:
    """How many SQL queries the brief asks for: 'each member must write 3 SQL queries' x members, else the
    largest 'N queries' number mentioned."""
    each = re.search(r"(?i)each\s+(?:group\s+)?(?:member|student)[^.]{0,80}?(\d{1,2})\s+(?:sql\s+)?quer", text or "")
    if each and n_members:
        return int(each.group(1)) * n_members
    nums = [int(x) for x in re.findall(r"(?i)(\d{1,2})\s+(?:sql\s+)?quer(?:y|ies)", text or "")]
    return max(nums, default=0)


def per_member_rubric(steps: list[dict], roles: list[str], text: str) -> list[dict]:
    """Rubric plan + 'each member must <X>': X becomes one step per member (e.g. 'Team Member 3: Design and write
    3 SQL queries and explain them') instead of one shared component split evenly. The matching component's hours
    are shared between those steps."""
    if not roles or len(roles) < 2:
        return steps
    out = list(steps)
    for clause in find_each_member_tasks(text):
        keys = _keywords(clause)
        comp = next((x for x in out if x.get("component") and keys & _keywords(x["component"])), None)
        hours = (float(comp["est_hours"]) / len(roles)) if comp else _task_hours(clause)
        title = clause[0].upper() + clause[1:]
        phase = guess_phase(comp["title"]) if comp else guess_phase(clause)
        per = [{"title": f"{_short_role(r)}: {title}"[:120], "role": r, "phase": phase,
                "description": f"Required from every member (brief: \"each member must {clause}\")."
                               + (f" Part of {comp['component']}." if comp else ""),
                "est_hours": float(min(MAX_STEP_HOURS, max(1.0, round(hours * 2) / 2)))} for r in roles]
        if comp:
            i = out.index(comp)
            out[i:i + 1] = per
        else:
            i = next((k for k, x in enumerate(out) if x.get("kind") == "submit" or "Review against" in x["title"]),
                     len(out))
            out[i:i] = per
    return out


# ---------------- phases, step size, per-member plans ----------------
PHASES = ["Prepare", "Design", "Implementation", "Documentation & presentation"]
MAX_STEP_HOURS = 6
_PHASE_WORDS = [  # checked in this order; first match wins
    ("Prepare", r"\b(read|understand|brief|agree|kick-?off|form (the )?group|roles?\b|workload matrix|set ?up)"),
    ("Documentation & presentation", r"\b(reflection|rehears|present|slides?|demo|viva|submit|submission|proofread|"
                                      r"format|referenc|final check|document|report|review against|polish)"),
    ("Design", r"\b(design|erd|entity|schema|wireframe|outline|literature|research|requirements?|analy[sz]e|"
               r"strateg|plan the|model|storyboard|methodology)"),
    ("Implementation", r"\b(implement|build|develop|code|program|test|quer(y|ies)|trigger|procedure|function|"
                       r"data|draft|write|create|experiment|evaluat|complete|integrat)"),
]


def guess_phase(title: str, description: str = "") -> str:
    text = f"{title} {description}".lower()
    for phase, pattern in _PHASE_WORDS:
        if re.search(pattern, title.lower()):
            return phase
    for phase, pattern in _PHASE_WORDS:
        if re.search(pattern, text):
            return phase
    return "Implementation"


def normalise_phase(phase) -> str | None:
    p = str(phase or "").strip()
    if not p:
        return None
    for known in PHASES:
        if p.lower() == known.lower() or p.lower().split()[0] == known.lower().split()[0]:
            return known
    return p[:40]


def order_by_phase(steps: list[dict]) -> list[dict]:
    """Give every step a phase and group the steps by phase (Prepare -> Design -> Implementation ->
    Documentation & presentation, unknown phases after them), keeping the order inside each phase."""
    for s in steps:
        s["phase"] = normalise_phase(s.get("phase")) or guess_phase(s["title"], s.get("description") or "")
    order = PHASES + [p for p in dict.fromkeys(s["phase"] for s in steps) if p not in PHASES]
    return sorted(steps, key=lambda s: order.index(s["phase"]))


def _half(x: float) -> float:
    return max(0.5, round(x * 2) / 2)


_NO_SPLIT = re.compile(r"(?i)\bsubmi(t|ssion)\b|turnitin")
_ACTIVITY = re.compile(r"(?i)\b(draft|revise|research|read|collect|revis|practi[cs]e|past[- ]year|rehears|review|"
                       r"check|format|proofread)")


def _chunks(items: list, n: int) -> list[list]:
    """Split a list into n nearly equal, ordered chunks."""
    k, r = divmod(len(items), n)
    out, i = [], 0
    for j in range(n):
        size = k + (1 if j < r else 0)
        out.append(items[i:i + size])
        i += size
    return out


def part_names(step: dict, n: int) -> list[str]:
    """Names for the n parts of a long step that say what each part is:
    queries with a known count -> 'SQL queries 1–3', 'SQL queries 4–6'; listed sub-items -> 'Design: ER Model,
    Constraints'; a component -> 'X: first draft / review and revise / finalise'; one activity (draft, research…)
    -> 'X — first half / second half'."""
    title = step["title"]
    comp = re.sub(r"(?i)^complete( together)?:\s*", "", title).strip()
    units = int(step.get("units") or 0)
    if units >= n and re.search(r"(?i)quer(y|ies)", title):
        bounds = []
        for c in _chunks(list(range(1, units + 1)), n):
            bounds.append(f"{c[0]}–{c[-1]}" if len(c) > 1 else f"{c[0]}")
        label = re.sub(r"(?i)\s*\(?\d+\s*(sql\s*)?quer(y|ies)\)?", "", comp).strip(" :-") or "SQL queries"
        label = label if re.search(r"(?i)quer", label) else "SQL queries"
        return [f"{label} {b}" for b in bounds]
    subs = [x for x in step.get("parts") or [] if x]
    if len(subs) >= n:
        return [f"{comp}: {', '.join(c)}" for c in _chunks(subs, n)]
    if _ACTIVITY.search(title):
        names = {2: ["first half", "second half"], 3: ["first third", "middle third", "last third"]}
        return [f"{comp} — {x}" for x in names.get(n, [f"batch {k} of {n}" for k in range(1, n + 1)])]
    stages = {2: ["first draft", "review and finalise"], 3: ["first draft", "review and revise", "finalise"]}
    names = stages.get(n) or [f"first draft ({k} of {n - 2})" for k in range(1, n - 1)] + ["review and revise",
                                                                                            "finalise"]
    return [f"{comp}: {x}" for x in names]


def split_long_steps(steps: list[dict], max_hours: float = MAX_STEP_HOURS) -> list[dict]:
    """Steps longer than max_hours are split into parts named after what they contain (see part_names), with the
    hours shared out. The submission step and the Turnitin check are never split. Every part waits for what the
    step waited for (parts are not chained); steps that waited for the long step now wait for all its parts."""
    out, mapping = [], {}
    for s in steps:
        h = float(s["est_hours"])
        if h <= max_hours or s.get("kind") in ("submit", "turnitin") or _NO_SPLIT.search(s["title"]):
            out.append({**s, "est_hours": min(h, MAX_SUBMIT_HOURS)} if is_submission(s) else s)
            continue
        n = int(-(-h // max_hours))
        # whole half-hours, spread evenly (the remainder is shared out, so no part is longer than max_hours)
        halves = max(n, round(h * 2))
        parts = [(halves // n + (1 if k < halves % n else 0)) / 2 for k in range(n)]
        titles = [t[:120] for t in part_names(s, n)]
        stages = [k for k, t in enumerate(titles) if t.endswith(("review and revise", "review and finalise", "finalise"))]
        drafts = [t for k, t in enumerate(titles) if k not in stages]
        for k, ph in enumerate(parts):
            if k in stages:                       # draft -> review -> finalise is a real sequence
                prev = titles[k - 1] if titles[k - 1] not in drafts else None
                after = [prev] if prev else drafts
            else:                                 # query ranges / sub-items / halves can run in parallel
                after = list(s.get("after") or [])
            out.append({**s, "title": titles[k], "est_hours": ph, "after": after})
        mapping[s["title"]] = titles              # whoever waited for the long step waits for all its parts
    return remap_after(out, mapping) if mapping else out


_MEMBER_PREFIX = re.compile(r"(?i)^(member\s+\d+)\s*:")


def _member_prefix(title: str) -> str:
    m = _MEMBER_PREFIX.match(title or "")
    return m.group(1).lower() if m else ""


def remap_after(steps: list[dict], mapping: dict) -> list[dict]:
    """Point 'after' at renamed / split / copied steps. When a step was copied per member, 'Member 2: X' waits for
    the Member 2 copy only; other steps wait for every copy."""
    for s in steps:
        new = []
        for t in s.get("after") or []:
            targets = mapping.get(t, [t])
            pre = _member_prefix(s["title"])
            same = [x for x in targets if pre and _member_prefix(x) == pre]
            new += same or targets
        s["after"] = [t for t in dict.fromkeys(new) if t != s["title"]]
    return steps


# obvious hand-offs: (steps that match WHO, wait for earlier steps that match WHAT)
_DEP_RULES = [
    (r"\btables?\b|create (the )?database|referential|implement (the )?(design|schema|database)|database schema|"
     r"complete together: implementation \(part 1",
     r"\berd\b|entity|logical design|normali[sz]|3nf|complete together: design|data model"),
    (r"quer(y|ies)|trigger|procedure|t-sql|\bfunction\b|test data|optimi[sz]",
     r"\btables?\b|create (the )?database|referential|complete together: implementation \(part 1|database schema"),
    (r"integrat|full test|system test|end-to-end", r"__IMPLEMENTATION__"),
    (r"rehears|presentation|\bdemo\b|slides", r"integrat|full test|system test|compile|final report"),
    (r"final check|submit|submission", r"__DOCS__"),
    (r"\b(select|choose|decide on|pick|shortlist)\b", r"research|explore|investigat|compare|survey|literature"),
    (r"outline|plan the (report|essay|structure)", r"\b(select|choose|decide on|pick)\b|research|literature"),
    (r"write (the )?(first )?draft|write (the )?(report|essay|sections)", r"outline|research|literature|plan the"),
    (r"revise|proofread|improve the draft", r"draft"),
    (r":\s*finali[sz]e$", r"review and revise$"),                  # split stages: draft -> review -> finalise
]


_STAGE_RULES = (r"revise|proofread|improve the draft", r":\s*finali[sz]e$")


def _component(title: str) -> str:
    """'ER diagram: review and revise' -> 'er diagram' ('' when there is no component prefix)."""
    head = title.split(":", 1)[0].strip().lower() if ":" in title else ""
    return "" if _MEMBER_PREFIX.match(title) else head


def _explicit(step: dict, dep: dict) -> bool:
    """A stated prerequisite: e.g. tables need the ERD, the draft needs the outline, submission needs the docs.
    Draft -> review -> finalise of split parts only links parts of the SAME component."""
    title, dt = step["title"].lower(), dep["title"].lower()
    c1, c2 = _component(step["title"]), _component(dep["title"])
    for who, what in _DEP_RULES:
        if not re.search(who, title):
            continue
        if who in _STAGE_RULES and c1 and c2 and c1 != c2:
            continue
        if what == "__IMPLEMENTATION__":
            hit = dep.get("phase") == "Implementation"
        elif what == "__DOCS__":
            hit = dep.get("phase") == "Documentation & presentation"
        else:
            hit = bool(re.search(what, dt))
        if hit and not re.search(who, dt):
            return True
    return False


def is_real_handoff(step: dict, dep: dict) -> bool:
    """Keep a dependency only for a real hand-off: across phases, or a stated prerequisite inside a phase.
    Steps of the same phase that can run in parallel must not wait for each other."""
    return (dep.get("phase") or "") != (step.get("phase") or "") or _explicit(step, dep)


# the outputs of a phase that the next phase really builds on
_KEY_OUTPUT = re.compile(r"(?i)complete together|\berd\b|entity|schema|data model|logical design|outline|plan the|"
                         r"requirements|understand|brief|research|proposal|architecture|wireframe|design the system|"
                         r"agree who|select|choose|integrat")


def infer_dependencies(steps: list[dict]) -> list[dict]:
    """Dependencies only for real hand-offs (no chains inside a phase):
    (a) between phases: the first steps of a phase wait for the key output steps of the previous phase;
    (b) stated prerequisites: tables after the ERD, draft after the outline, revise after the draft,
        integration after the implementation, submission after the documentation.
    Links the AI gave are kept if they are real hand-offs. Only earlier steps are used, so there are no cycles."""
    pos = {s["title"]: i for i, s in enumerate(steps)}
    for i, s in enumerate(steps):
        kept = [t for t in (s.get("after") or []) if t in pos and pos[t] < i and is_real_handoff(s, steps[pos[t]])]
        kept += [d["title"] for d in steps[:i] if _explicit(s, d)]
        s["after"] = list(dict.fromkeys(kept))[:30]
    phases = list(dict.fromkeys(s.get("phase") for s in steps))
    for k in range(1, len(phases)):
        prev = [d for d in steps if d.get("phase") == phases[k - 1]]
        outputs = [d for d in prev if _KEY_OUTPUT.search(d["title"])]
        if not outputs:                                  # else: the steps nothing else in that phase waits for
            needed = {t for d in prev for t in d.get("after") or []}
            outputs = [d for d in prev if d["title"] not in needed]
        for s in steps:
            if s.get("phase") != phases[k] or any(
                    steps[pos[t]].get("phase") != s.get("phase") for t in s["after"] if t in pos):
                continue                                 # already waits for an earlier phase
            own = [d for d in outputs if s.get("role") and d.get("role") == s.get("role")]
            shared = [d for d in outputs if _KEY_OUTPUT.search(d["title"])]
            gate = (shared + own) or outputs
            s["after"] = list(dict.fromkeys(s["after"] + [d["title"] for d in gate]))[:30]
    return reduce_dependencies(link_member_steps(steps))


def reduce_dependencies(steps: list[dict]) -> list[dict]:
    """Drop links that are already implied: if C waits for B and B waits for A, C does not also need A."""
    after = {s["title"]: set(s.get("after") or []) for s in steps}

    def reach(t, seen):
        for x in after.get(t, ()):
            if x not in seen:
                seen.add(x)
                reach(x, seen)
        return seen

    for s in steps:
        deps = list(dict.fromkeys(s.get("after") or []))
        implied = set().union(*[reach(d, set()) for d in deps]) if deps else set()
        s["after"] = [d for d in deps if d not in implied]
    return steps


def link_member_steps(steps: list[dict]) -> list[dict]:
    """Member 2's implementation steps wait for Member 2's design steps (earlier in the plan)."""
    for i, s in enumerate(steps):
        pre = _member_prefix(s["title"])
        if pre and s.get("phase") == "Implementation":
            own = [e["title"] for e in steps[:i] if _member_prefix(e["title"]) == pre and e.get("phase") == "Design"]
            s["after"] = list(dict.fromkeys((s.get("after") or []) + own))
    return steps


_MEMBER_HEAD = re.compile(r"^\s*Member\s+(\d{1,2})\s*[—–\-:]+\s*(.{3,80}?)\s*$", re.I)
_ROMAN_ITEM = re.compile(r"^\s*(?:\(?[ivx]{1,5}[.)]|\d{1,2}[.)])\s+\S", re.I)
_EACH_MEMBER = re.compile(r"(?i)\beach\s+(?:of\s+the\s+\w+\s+)?(?:group\s+)?members?\s+"
                          r"(?:must|is required to|are required to|should|will|has to|needs? to)\s+([^.]{5,200})")


def find_member_sections(text: str) -> list[dict]:
    """'Member 1 — Reservations and room availability' sections -> [{n, area, items}] (items = numbered tasks)."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    found, cur = {}, None
    for l in lines:
        head = _MEMBER_HEAD.match(l)
        if head:
            n = int(head.group(1))
            area = re.sub(r"\s+", " ", head.group(2)).strip(" -–—:")
            cur = found.setdefault(n, {"n": n, "area": area[0].upper() + area[1:], "items": 0})
            continue
        if re.match(r"(?i)^(assessment|marking|submission|appendix)\b", l):
            cur = None
        elif cur is not None and _ROMAN_ITEM.match(l):
            cur["items"] += 1
    members = [found[k] for k in sorted(found)]
    if len(members) < 2:
        return []
    first = next((i for i, l in enumerate(lines) if _MEMBER_HEAD.match(l)), 0)
    noun = "queries" if re.search(r"(?i)quer(y|ies)", " ".join(lines[max(0, first - 6):first + 4])) else "tasks"
    for m in members:
        m["noun"] = noun
    return members


def member_role_names(text: str) -> list[str]:
    return [f"Member {m['n']} — {m['area']}" for m in find_member_sections(text)]


# A per-member TASK starts with a verb that produces something. Rules such as "each member will be assessed
# individually", "should attend the presentation" or "must contribute equally" are not tasks and are skipped.
_TASK_VERBS = re.compile(r"(?i)^(?:also\s+|individually\s+|then\s+)?(produce|design|create|develop|implement|write|"
                         r"build|prepare|submit|document|deliver|propose|provide|conduct|perform|complete|code|"
                         r"program|construct|draw|model|analy[sz]e|evaluate|test|record|research|plan|choose|select|"
                         r"identify|present|demonstrate|explain|justify|compile)\b")


def find_each_member_tasks(text: str) -> list[str]:
    """Clauses from sentences like 'Each member must design one constraint, one stored procedure and one trigger'."""
    flat = re.sub(r"\s+", " ", text or "")
    out = []
    for m in _EACH_MEMBER.finditer(flat):
        clause = re.sub(r"\s*\(.*?\)", "", m.group(1)).strip(" ,;:")
        if not _TASK_VERBS.match(clause):
            continue
        clause = re.split(r"(?i)\s+to support\b|\s+which\b|\s+so that\b", clause)[0]
        words = clause.split()
        if len(words) >= 2 and clause.lower() not in {c.lower() for c in out}:
            out.append(" ".join(words[:12]))
    return out


def _task_hours(clause: str, design: bool = False) -> float:
    """Rough hours for one member's 'each member must ...' task: designing/documenting is quicker than building."""
    c = clause.lower()
    items = len(re.findall(r"\bone\b|\ba\b|\ban\b", c)) or 1
    return float(min(MAX_STEP_HOURS, max(2, (items + 1) if design else 1.5 * items + 1)))


def _short_clause(clause: str) -> str:
    """'design one constraint, one stored procedure and one trigger' -> 'Design constraint, stored procedure and
    trigger' (shorter step names that still say everything)."""
    c = re.sub(r"(?i)\b(one|a|an)\s+", "", clause).strip()
    return c[0].upper() + c[1:] if c else c


MAX_GROUP_STEPS = 35


def build_member_plan(text: str, roles: list[str] | None, total_hours: float | None) -> list[dict]:
    """Rule-based plan for briefs that give each member their own area ('Member 1 — ...')."""
    members = find_member_sections(text)
    names = list(roles or [])
    role_of = {m["n"]: (names[i] if i < len(names) else f"Member {m['n']} — {m['area']}")
               for i, m in enumerate(members)}
    short = {m["n"]: f"Member {m['n']}" for m in members}
    steps = [
        {"phase": "Prepare", "title": "Read the brief and agree who does what",
         "description": "Everyone reads the brief and marking criteria; each member confirms their area.",
         "est_hours": 1.5, "role": role_of[members[0]["n"]]},
        {"phase": "Prepare", "title": "Draft the workload matrix",
         "description": "Table of who does which part; all members agree and sign it off.",
         "est_hours": 1.0, "role": role_of[members[0]["n"]]},
    ]
    comps = find_marking_components(text)
    group_pool = 3.0 * len(members)
    total_marks = sum(c["marks"] for c in comps if not re.search(r"(?i)present|demo|viva", c["name"])) or 1
    shared = []
    for c in comps:
        if re.search(r"(?i)present|demo|viva", c["name"]):
            continue                                   # covered by the rehearsal step
        shared.append({"title": f"Complete together: {c['name']}"[:120],
                       "description": f"Shared group work, worth {c['marks']:g} marks."
                                      + (f" Covers: {'; '.join(c.get('parts') or [])}." if c.get("parts") else ""),
                       "est_hours": _half(group_pool * c["marks"] / total_marks)})
    steps += split_long_steps(shared)
    per_member = {m["n"]: [] for m in members}         # each member's own "each member must ..." steps
    for clause in find_each_member_tasks(text):
        phase = guess_phase(clause)
        for m in members:
            per_member[m["n"]].append({"phase": phase, "title": _short_clause(clause),
                                       "description": f"Required from every member (brief: \"each member must "
                                                      f"{clause}\").",
                                       "est_hours": _task_hours(clause, design=phase == "Design")})
        # designing something now means building it later: add the matching implementation step (dependency order)
        if re.match(r"(?i)design\b", clause) and re.search(r"(?i)constraint|trigger|procedure|function|table", clause):
            what = _short_clause(re.sub(r"(?i)^design\s+", "", clause))
            for m in members:
                per_member[m["n"]].append({"phase": "Implementation", "title": f"Implement and test {what[0].lower()}{what[1:]}",
                                           "description": "Working code with test cases; you can explain why it is "
                                                          "built this way.",
                                           "est_hours": _task_hours(clause)})
    # too many steps for a group plan? combine each member's small steps of the same phase (same for everyone)
    fixed = len(steps) + 6 + len(members) * 2               # shared + documentation/presentation + queries/reflection
    if fixed + sum(len(v) for v in per_member.values()) > MAX_GROUP_STEPS:
        for n, own in per_member.items():
            merged = []
            for st in own:
                last = merged[-1] if merged else None
                if last and last["phase"] == st["phase"] and last["est_hours"] + st["est_hours"] <= MAX_STEP_HOURS:
                    last["title"] = f"{last['title']}; {st['title'][0].lower()}{st['title'][1:]}"
                    last["est_hours"] += st["est_hours"]
                    last["description"] = "Required from every member (see the brief)."
                else:
                    merged.append(dict(st))
            per_member[n] = merged
    for m in members:
        for st in per_member[m["n"]]:
            steps.append({**st, "title": f"{short[m['n']]}: {st['title']}"[:120], "role": role_of[m["n"]]})
    for m in members:
        q, noun = m["items"], m.get("noun", "tasks")
        steps.append({"phase": "Implementation",
                      "title": f"{short[m['n']]}: Write the {q or ''} {noun} — {m['area'].lower()}".replace("  ", " "),
                      "description": f"All numbered {noun} in the '{m['area']}' section, tested with the test data "
                                     "and explained.",
                      "est_hours": float(min(MAX_STEP_HOURS, max(3, q))) if q else 4.0, "role": role_of[m["n"]]})
    steps += [
        {"phase": "Implementation", "title": "Integrate everyone's work and run a full test",
         "description": "One script/database with all parts; test data loads and every part runs.",
         "est_hours": 3.0},
        *[{"phase": "Documentation & presentation", "title": f"{short[m['n']]}: Write personal reflection",
           "description": "Your own reflection on your part, your role and effort.",
           "est_hours": 2.0, "role": role_of[m["n"]]} for m in members],
        {"phase": "Documentation & presentation", "title": "Compile documentation and sign the workload matrix",
         "description": "Merge all sections, final workload matrix signed by every member.", "est_hours": 2.0},
        {"phase": "Documentation & presentation", "title": "Rehearse the presentation and demo",
         "description": "Full run-through; every member can explain their own part.", "est_hours": 2.0},
        {"phase": "Documentation & presentation", "title": "Final check and submit",
         "description": "Check against the brief and marking criteria, then submit documentation and files.",
         "est_hours": 1.0},
    ]
    steps = order_by_phase(split_long_steps(steps))
    if total_hours:                                     # scale to the expected total, keeping the 6 h cap
        f = total_hours / (sum(s["est_hours"] for s in steps) or 1)
        for s in steps:
            s["est_hours"] = min(MAX_STEP_HOURS, _half(s["est_hours"] * f))
    return assign_roles(steps, list(role_of.values()))


def plan_from_guideline(guideline_text: str | None, fallback_template: str, total_hours: float | None,
                        roles: list[str] | None = None):
    """Rule-based plan. Returns (steps, kind, n):
    kind 'members'  -> the brief has 'Member N' sections (n = number of members),
    kind 'rubric'   -> built from the marking scheme (n = number of components),
    kind 'template' -> the generic template (n = 0).
    Every step has a phase and is at most MAX_STEP_HOURS long."""
    text = guideline_text or ""
    members = find_member_sections(text)
    if members:
        return infer_dependencies(build_member_plan(text, roles, total_hours)), "members", len(members)
    comps = find_marking_components(text) if text else []
    hours = total_hours or TEMPLATES[fallback_template]["default_hours"]
    if comps:
        steps, kind, n = build_from_rubric(comps, hours), "rubric", len(comps)
        units = query_count(text, len(roles or []))
        for x in steps:
            if units and re.search(r"(?i)quer", x["title"]):
                x["units"] = units
        steps = per_member_rubric(steps, roles or [], text)
    else:
        steps, kind, n = build_from_template(fallback_template, total_hours, len(roles or [])), "template", 0
    return infer_dependencies(order_by_phase(split_long_steps(steps))), kind, n


# ---------------- make sure per-member work really is per member (used after the AI plan) ----------------
_STOP_WORDS = {"produce", "distinct", "design", "create", "write", "develop", "complete", "implement", "explain",
               "one", "each", "their", "your", "with", "using", "and", "the", "for", "use", "own", "must"}


def _keywords(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z][a-z\-]{3,}", text.lower()) if w not in _STOP_WORDS}


def _short_role(role: str) -> str:
    return role.split(" — ")[0].strip()


_COPIES: dict = {}          # original title -> titles of its per-member copies (filled by _per_role)


def _per_role(step: dict, title: str, roles: list[str], hours: float | None = None) -> list[dict]:
    h = float(min(MAX_STEP_HOURS, max(1.0, hours if hours is not None else float(step["est_hours"]))))
    copies = [{**step, "title": f"{_short_role(r)}: {title[0].upper() + title[1:]}"[:120], "role": r, "est_hours": h,
               "after": list(step.get("after") or [])} for r in roles]
    _COPIES[step["title"]] = [c["title"] for c in copies]
    return copies


def ensure_member_steps(steps: list[dict], roles: list[str], text: str | None) -> list[dict]:
    """The brief says 'each member must ...' or gives 'Member N' sections, but a model may still plan that work as
    one shared step. Expand such steps into one step per role, and add any per-member work that is missing."""
    if not roles or not text:
        return steps
    _COPIES.clear()
    out = list(steps)

    def has_step(role, keys):
        return any(s.get("role") == role and keys & _keywords(f"{s['title']} {s.get('description', '')}")
                   for s in out)

    for clause in find_each_member_tasks(text):
        keys = _keywords(clause)
        if not keys or all(has_step(r, keys) for r in roles):
            continue
        matching = [s for s in out if keys & _keywords(s["title"]) and not re.match(r"(?i)member\s+\d", s["title"])]
        if matching:
            for s in matching:                         # one shared step -> one copy per member, same place
                i = out.index(s)
                title = re.sub(r"(?i)\b(individual|each member'?s?|all members'?)\s+", "", s["title"]).strip()
                # one member's share, not the whole group's hours copied five times
                out[i:i + 1] = _per_role(s, title, roles,
                                         hours=_task_hours(clause, design=s.get("phase") == "Design"))
        else:
            for r in roles:
                if not has_step(r, keys):
                    out.append({"title": f"{_short_role(r)}: {clause[0].upper() + clause[1:]}"[:120],
                                "description": f"Required from every member (brief: \"each member must {clause}\").",
                                "est_hours": _task_hours(clause, design=guess_phase(clause) == "Design"), "role": r,
                                "phase": guess_phase(clause)})
    for s in [s for s in out if re.search(r"(?i)\bindividual\b|personal reflection", s["title"])
              and not re.match(r"(?i)member\s+\d", s["title"])]:  # 'individual reflection reports' -> one each
        i = out.index(s)
        title = re.sub(r"(?i)\b(individual|each member'?s?|all members'?)\s+", "", s["title"]).strip()
        title = re.sub(r"(?i)\b(reports|reflections)\b", lambda m: m.group(1)[:-1], title)
        out[i:i + 1] = _per_role(s, title, roles, hours=min(float(s["est_hours"]), 2.0))
    members = find_member_sections(text)
    for i, m in enumerate(members):
        if i >= len(roles):
            break
        r, keys = roles[i], _keywords(m["area"]) | ({"querie", "query"} if m.get("noun") == "queries" else set())
        if not has_step(r, keys):
            out.append({"phase": "Implementation",
                        "title": f"{_short_role(r)}: Write the {m['items'] or ''} {m.get('noun', 'tasks')} — "
                                 f"{m['area'].lower()}".replace("  ", " ")[:120],
                        "description": f"All numbered {m.get('noun', 'tasks')} in the '{m['area']}' section.",
                        "est_hours": float(min(MAX_STEP_HOURS, max(3, m["items"] or 4))), "role": r})
    out = remap_after(out, dict(_COPIES))
    return compact_member_steps(link_member_steps(order_by_phase(out)))


def compact_member_steps(steps: list[dict], limit: int = MAX_GROUP_STEPS) -> list[dict]:
    """Over the limit? Combine each member's own small steps ('Member 2: ...') that sit next to each other in the
    same phase, as long as the result stays within MAX_STEP_HOURS. Shared steps are left alone."""
    if len(steps) <= limit:
        return steps
    prefix = re.compile(r"(?i)^(member\s+\d+)\s*:\s*")
    out, mapping = [], {}
    for s in steps:
        m = prefix.match(s["title"])
        last = next((x for x in reversed(out) if x.get("role") == s.get("role")), None) if m else None
        lm = prefix.match(last["title"]) if last else None
        if (m and lm and last.get("phase") == s.get("phase") and lm.group(1).lower() == m.group(1).lower()
                and float(last["est_hours"]) + float(s["est_hours"]) <= MAX_STEP_HOURS):
            rest = prefix.sub("", s["title"])
            old_title = last["title"]
            last["title"] = f"{last['title']}; {rest[0].lower()}{rest[1:]}"[:160]
            last["est_hours"] = float(last["est_hours"]) + float(s["est_hours"])
            last["after"] = list(dict.fromkeys((last.get("after") or []) + (s.get("after") or [])))
            for t, new_t in list(mapping.items()):
                if new_t == [old_title]:
                    mapping[t] = [last["title"]]
            mapping[old_title] = mapping[s["title"]] = [last["title"]]
            continue
        out.append(dict(s))
    return remap_after(out, mapping) if mapping else out
