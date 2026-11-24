# Smart Task Manager (FYP — Lim Hong Yu, TP071459)

A web-based smart task manager that uses machine learning and an LLM to help students manage academic projects.

## Features
| Page | What it does | Report link |
|---|---|---|
| My Profile | 15-question study-habit form → Logistic Regression model predicts deadline risk (High/Medium/Low) and explains why | FR: Predict delay risk |
| New Assignment | Upload the guideline (PDF or Word .docx incl. tables — title, module, deadline, group size, per-member roles such as "Member 1 — Reservations", description and marking scheme are read from it) or describe the assignment → plan in phases (Prepare → Design → Implementation → Documentation & presentation), every step ≤ 6 h, one step per member for "each member must …" work, **Break down further** splits any step into 2–6 smaller ones (also in My tasks) → AI (LLM) or rule-based template breaks it into steps with hours → editable → auto-scheduled mini-deadlines. Group mode assigns steps to roles | FR: Auto decomposition, NL input, hours + phased deadlines, template fallback, scheduling, role allocation |
| My Tasks | Assignments ranked by priority (risk + deadline closeness), tick steps done, shows *why* a task is risky | FR: Prioritisation, persistent storage |
| Dashboard | KPIs, focus list, risk overview, deadline timeline, progress | FR: Progress & deadline dashboard |
| Workload Balancer | Weekly hours across all assignments vs your capacity, finds overloaded weeks, suggests starting lighter assignments early (one-click apply) | FR: Multi-task workload balancing |
| History | Previous assignments: completed on time / late / missed, per-step planned vs actual dates, search and filters, reuse an old plan | FR: Persistent storage, progress tracking |
| Feedback | In-app System Usability Scale (10 statements, 1-5) with optional programme / year / comment; shows the tester their 0-100 score. Admins (`ADMIN_USERS`) see the results: mean / median / min / max, grade band, histogram, per-item averages and a CSV download | Objective 4: Usability evaluation (SUS) |

## Run it on your Mac
Open **Terminal** (Cmd + Space → type "Terminal"), then:
```bash
cd ~/Downloads/smart-task-manager      # or wherever you unzipped it
python3 -m venv venv
source venv/bin/activate               # you'll see (venv) at the start of the line
pip install -r requirements.txt
streamlit run app.py
```
Next time you only need: `cd` into the folder → `source venv/bin/activate` → `streamlit run app.py`.
If `python3` is not found, install Python 3.12 from https://www.python.org/downloads/macos/
The browser opens at http://localhost:8501. Sign in with any username.

**Passwords:** optional. A new username can set one when signing in; an existing account without a password
can add one by signing in with a password. After that the password is required. Passwords are stored as salted PBKDF2 hashes.

**Demo data** (for screenshots / viva): `python3 scripts/seed_demo.py`, then sign in as `demo`.

## Turn on the AI breakdown (optional but recommended)
Without a key the app still works — it uses the rule-based templates (this is the fallback in your report).
1. Get a free key from Google AI Studio: https://aistudio.google.com/apikey
2. In Terminal: `cp .streamlit/secrets.toml.example .streamlit/secrets.toml`, then `open -e .streamlit/secrets.toml` and paste the key.
   (Folders starting with a dot are hidden in Finder — press Cmd + Shift + . to show them.)
3. Restart the app. "AI breakdown (recommended)" becomes the default.

**Group briefs.** If the brief has "Member 1 — …" sections, each becomes a role and gets its own steps; sentences
like "each member must design one constraint, one stored procedure and one trigger" become one step per member.
After the AI plan, `ensure_member_steps()` (core/templates.py) checks this and splits any shared step that should
be per member, so it also holds for smaller models. Without AI, `build_member_plan()` builds the same structure
with rules (read brief, workload matrix, per-member work, integration test, reflections, rehearsal, submit).

**Group schedule.** In group work every member works in parallel: the phases follow each other, and inside a
phase each role's steps are spread over the phase on their own (core/scheduler.py), so Member 5 does not wait for
Members 1-4. A phase gets time in proportion to its busiest member. Group plans are kept to at most 35 steps by
combining a member's own small steps in the same phase (never above 6 h).

**Model fallback.** The app tries `LLM_MODEL` first (default `gemini-2.5-flash`), then each model in
`LLM_FALLBACK_MODELS` in order (default `["gemini-3.5-flash", "gemini-3.1-flash-lite"]`). It moves to the next
model on a timeout (90 s per call, and at most 100 s for the whole request), a rate limit (429), a server error (500/503), an unknown model name or a reply
that isn't valid JSON. Only when every model fails does it use the marking-scheme / template plan, and the review
screen then lists each model's error. For `gemini-2.5-*` models thinking is switched off (`reasoning_effort="none"`),
which makes them much faster. At most ~12,000 characters of the guideline are sent: the cover page plus the
paragraphs about the task, deliverables and marking scheme (policy text such as plagiarism rules is dropped first).
The plan badge shows which model made it, e.g. "Planned by AI · gemini-2.5-flash".

`secrets.toml` is in `.gitignore`, so the key never goes to GitHub (NFR: credentials managed securely).

## Project structure
```
app.py                  entry point + navigation
views/                  one file per page
core/db.py              SQLite (users, assignments, subtasks, roles, sus_responses)
core/llm.py             LLM prompts, model fallback chain, JSON validation, fallback to templates
core/templates.py       rule-based task templates
core/scheduler.py       mini-deadline scheduling
core/risk.py            ML model loading, student risk, task risk, priority
core/workload.py        weekly load, peak detection, suggestions
core/sus.py             SUS statements, scoring (odd: score-1, even: 5-score, ×2.5) and grade bands
models/                 risk_model.joblib + risk_model_meta.json (from the notebook)
scripts/seed_demo.py    demo data
```

## How the task risk works (for Chapter 4/5)
```
student_risk = P(High)×1 + P(Medium)×0.5          (from the ML model)
urgency      = remaining hours ÷ (days left × daily study hours), capped at 1
behind       = share of steps past their mini-deadline (×2, capped at 1)
task_risk    = 0.40·student_risk + 0.35·urgency + 0.25·behind   → High ≥ 0.6, Medium ≥ 0.35
               (an assignment past its deadline is always 1.0)
priority     = 0.6·task_risk + 0.4·closeness,  closeness = 1 / (1 + days_left/7)
```
The ML prediction has the largest single weight, so the model's output directly shapes how every task is
ranked. For group work, urgency and behind are calculated on the user's own steps only (the steps of their role).
My Tasks shows the "Why:" for each Medium/High task, listing the factors in order of how much they add.

## Deploy to Streamlit Community Cloud
1. Push this folder to a GitHub repository (secrets.toml is excluded automatically).
2. Go to https://share.streamlit.io → New app → choose the repo, main file `app.py`.
3. In the app's **Settings → Secrets**, paste the contents of your secrets.toml.

**Known limitation:** Streamlit Cloud's disk is temporary, so the SQLite database can reset when the app restarts.
This is acceptable for the demo and SUS testing sessions; mention it in your limitations (future work: hosted database).

## Keeping the data when deployed
Locally the app uses SQLite (`data/app.db`). **On Streamlit Community Cloud that file is wiped whenever the app
restarts or redeploys**, including the SUS responses. To keep the data, create a free Postgres database (e.g. Neon
or Supabase) and add its connection string to the app's secrets:
```toml
DATABASE_URL = "postgresql://user:password@host/dbname?sslmode=require"
```
The tables are created automatically on the first start. Without DATABASE_URL, the Feedback results page warns the
admin when the data is on a temporary disk; download the CSV after each test session.

## Time zone and passwords
"Today" (overdue steps, the week strip, the greeting) uses `TIMEZONE` from the secrets, default
`Asia/Kuala_Lumpur`, not the server clock (Streamlit Cloud runs in UTC).
A password can only be added or changed in **My profile → Password** after signing in, so nobody can lock another
user out by "setting" a password on their account from the sign-in page. Admin users (ADMIN_USERS) only see the
SUS results once their account has a password.

## Semester calendar and deadlines
In **My profile → Semester calendar** set the start of teaching Week 1 (a Monday) and the number of weeks
(default 14). The app then shows "Week 9 of 14" on the Dashboard, the week strip as "Week 9 · 16–22 Nov" and
deadlines as "Week 12 · Fri 4 Dec". Each new assignment keeps a copy of its creator's semester, so teammates from
another intake see the same weeks. Helpers are in `core/semester.py` (`week_of`, `date_for_week`, `semester_end`).

The deadline from a guideline is chosen in this order (`finish_deadline()` in core/llm.py):
1. a date written near due / deadline / submission words → **From the brief**;
2. "Week 10", "W10", "Friday of Week 12", "end of week 12" near those words → that week's Friday (or the weekday
   given) → **From Week 10**;
3. nothing → Friday of the last teaching week → **Estimated — please confirm** (amber; the deadline field is
   highlighted until the student confirms or changes it). Without a semester start, today + 2 weeks.

The AI returns `deadline` (only a date written in the brief) and `deadline_week`; an AI date that does not appear
in the text is ignored, so a date is never invented. Saved assignments keep `deadline_source`; a deadline that was
only estimated is labelled "estimated" in My tasks and on the Dashboard until it is changed.
