"""Rule-based task templates: fallback when the LLM is unavailable, or chosen by the user.

Each step has a share of the total estimated hours.
"""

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
