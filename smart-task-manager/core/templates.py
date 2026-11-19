"""Rule-based task templates: fallback when the LLM is unavailable, or chosen by the user.

Each step has a share of the total estimated hours. When a guideline PDF has a marking scheme, the plan is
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


def build_from_template(name: str, total_hours: float | None = None) -> list[dict]:
    t = TEMPLATES[name]
    total = total_hours or t["default_hours"]
    return [{"title": title, "description": desc, "est_hours": max(0.5, round(total * share * 2) / 2)}
            for title, desc, share in t["steps"]]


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
    """Give each step to the role whose skills match it best, keeping the hours fair.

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
    for s in subtasks:
        text = f"{s['title']} {s.get('description', '')}".lower()
        scored = sorted(roles, key=lambda r: (-sum(kw in text for kw in role_skills[r]), load[r]))
        best = scored[0]
        matches = sum(kw in text for kw in role_skills[best])
        if matches == 0 or load[best] >= fair_share:
            best = min(roles, key=lambda r: load[r])
        s["role"] = best
        load[best] += float(s["est_hours"])
    return subtasks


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
    for raw in (text or "").splitlines():
        for part in re.split(r"[;,](?![^()]*\))", raw):          # 'Report 40%, System 40%' -> two parts
            part = part.strip()
            if not part or len(part) > 120 or _IGNORE.search(part):
                continue
            m = _MARK_LINE.match(part)
            if not m:
                continue
            name = _LABEL.sub("", _LEAD.sub("", m.group("name"))).strip(" -–—:=()[].\t")
            marks = float(m.group("marks"))
            words = name.split()
            if not (3 <= len(name) <= 80) or not 0 < marks <= 100 or len(words) > 10 \
                    or not re.search(r"[A-Za-z]{3}", name) or name.lower() in seen:
                continue
            seen.add(name.lower())
            found.append({"name": name[0].upper() + name[1:], "marks": marks})
    return found if 2 <= len(found) <= 15 else []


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
                      "description": f"Worth {c['marks']:g} marks ({share:.0%} of the grade).",
                      "est_hours": h(total_hours * 0.85 * share)})
    steps.append({"title": "Review against the rubric, format and submit",
                  "description": "Tick off every rubric item, fix formatting and references, then submit.",
                  "est_hours": h(total_hours * 0.10)})
    return steps


def plan_from_guideline(guideline_text: str | None, fallback_template: str, total_hours: float | None):
    """Rubric-based plan if the guideline has a marking scheme, else the template. Returns (steps, n_components)."""
    comps = find_marking_components(guideline_text) if guideline_text else []
    hours = total_hours or TEMPLATES[fallback_template]["default_hours"]
    if comps:
        return build_from_rubric(comps, hours), len(comps)
    return build_from_template(fallback_template, total_hours), 0
