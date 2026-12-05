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
| Team | Group work: join code, member roles, step status + review, hand-offs, comments, notifications, team progress and activity feed (no personal risk data) | Collaboration |
| Turnitin checkpoint | A "Run the Turnitin check" step before submission, link to APU LMS, similarity / AI-writing % recorded by hand, submission locked until within the target | Academic integrity |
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
The browser opens at http://localhost:8501. Open **Create account** the first time, then **Sign in**.

**Accounts:** the sign-in page has two tabs.
- **Sign in** needs a username and password. An unknown username is an error ("No account with this username"),
  never a new account. After 5 failed tries in one browser session the page waits 30 seconds.
- **Create account**: username 3–30 characters (a–z 0–9 . _ -, stored lower-case), password at least 8 characters
  plus confirmation. Usernames are unique in any letter case; the database UNIQUE constraint is the final check, so
  two people registering the same name at the same moment can't both succeed (`db.UsernameTaken`). New accounts go
  to My profile first.
- An **older account without a password** must set one ("Set a password to secure your account") before entering.
- Passwords are salted PBKDF2 hashes; they are never shown or logged. Change it in **My profile → Change password**.

**Demo data** (for screenshots / viva): `python3 scripts/seed_demo.py`, then sign in as `demo`, `alex` or `sam`
with the password `demo1234` (the script prints it).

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
core/db.py              SQLite or Postgres (users, assignments, subtasks, roles, comments, notifications,
                        activity, sus_responses)
core/collab.py          group work: status + review, dependencies, comments, notifications, join codes, team view
core/meetings.py        automatic group meetings: triggers, slot scoring, agenda, RSVP, action items, .ics
core/turnitin.py        Turnitin checkpoint: link, target, results, submission lock
core/reports.py         leader reports: contribution (workload) matrix + weekly summary
tests/                  unit tests (python tests/test_<name>.py, or pytest tests)
core/semester.py        teaching weeks <-> dates
core/clock.py           "today" in the student's time zone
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
Every account has a password (see *Accounts* above). Admin users (ADMIN_USERS) only see the SUS results once their
account has a password.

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

## Group work: leader, join code, review, hand-offs
- **Leader and members.** The creator of a group assignment is its leader. Saving it creates a 6-character **join
  code** (and a link `?join=CODE`), shown on the Saved screen and the **Team** page. Members use **Join a group**
  in the sidebar and pick an open role; the assignment then appears in their tasks. The leader can give a role to
  someone else or remove a member (Team → Manage members). Typing usernames next to roles still works too.
- **Step status.** To do → In progress → Ready for review → Done, plus **Blocked** (a reason is required). In group
  work a member's "Done" goes to *Ready for review*; the reviewer (the leader, or a member the leader picks)
  **Approves** (→ Done, `completed_at` is kept for History and the ML data) or **Requests changes** with a
  comment. Ticking a step in the Dashboard week strip follows the same rules.
- **Dependencies (hand-offs).** A step can wait for other steps ("After" column in the plan review and in Edit).
  Only **real hand-offs** are created (`infer_dependencies()` in core/templates.py): (a) between phases — the first
  steps of a phase wait for the key outputs of the previous one (ERD, outline, brief…, otherwise its final steps);
  (b) stated prerequisites — tables after the ERD, select after research, draft → revise → submit, integration
  after everyone's parts. Steps of the same phase that can run in parallel never wait for each other, and links
  that are already implied are dropped. A one-off migration removed old in-phase chains from saved assignments.
  The **scheduler** is dependency-aware: in topological order every step is due strictly after the steps it
  waits for, still inside the buffer before the deadline. When a prerequisite is Done the next owner is notified
  "You can start …".
- **Comments** under every step, with `@username` mentions and links (no file uploads).
- **Notifications** (bell in the sidebar, refreshed every 30 s with `st.fragment(run_every=30)`): step assigned to
  you, you can start, review requested, changes requested, comment / mention, due tomorrow, overdue.
- **Team page.** Progress vs time used (on track / behind), per member: role, steps done, hours done / left, late,
  blocked, in review, last activity; blocked and overdue steps with **Reassign** and **Comment**; the activity
  feed. Members see a read-only version. **Privacy:** it never shows another member's ML risk or profile answers —
  only step-level progress, lateness and workload.

Data model additions (SQLite and Postgres): `assignments.join_code`, `assignments.reviewer`;
`subtasks.status` (todo / in_progress / review / done / blocked), `subtasks.blocked_reason`, `subtasks.depends_on`
(ids), `subtasks.updated_at`; new tables `comments`, `notifications` (with `dedupe_key` so reminders are sent
once) and `activity`. The logic is in `core/collab.py`.

Demo: `python3 scripts/seed_demo.py` creates the group "Mobile app group project" with **demo** (leader),
**alex** (Developer) and **sam** (UI Designer) — one step waiting for review, one blocked, comments and
notifications. Sign in as each (password `demo1234`) to see the three views.
**When is a group assignment completed?** Only when the whole group is done: every step is Done, or the submission
step is Done. A member whose own steps are all done keeps it under All / Group work with a green **Your part is
done** chip, the team progress ("Team: 33 of 35 steps") and Low risk — on My tasks, the Dashboard and in the filter
counts (`core/ui.py` `team_progress` / `load_overview`). Joining a group whose role has no open steps says so.
A member username with no account yet shows a grey **not registered yet** chip in New assignment and Edit → Team;
it is still allowed, and that person sees the group as soon as they create an account with exactly that username.

## Automatic group meetings
- **Availability.** My profile has a weekly grid (Mon–Sun × Morning 10:00 / Afternoon 14:00 / Evening 20:00);
  each user ticks when they are usually free (`users.availability`).
- **When a meeting is suggested** (checked whenever a step changes and once per page load): every step of a phase
  is Done → *Phase review: <phase>* (only for the latest finished phase); a step Blocked for more than 2 days or
  2+ steps overdue → *Catch-up meeting*; 4 days before the deadline → *Final check before submission*. No second
  meeting of the same kind is suggested within 3 days. The leader gets a notification.
- **Slots.** The next 7 days × 3 parts of the day are scored by how many members are free; days when a member has
  another assignment due are skipped; ties go to the earlier slot. The top 3 are shown with who can attend
  (and who has not filled in their availability).
- **Leader confirms** a slot (or another date / time), the length, a place or online link, and the agenda. Members
  are notified and answer **Going / Can't make it** (the leader hears about "can't make it").
- **Agenda** (generated, editable): what was completed since the last meeting, blocked and overdue steps with
  owners, the next phase's steps with owners, any other business.
- **After the meeting:** notes and action items; **Make it a step** turns an action item into a step for the
  role its owner holds, with its due date (one click) and notifies the owner.
- **Add to calendar** downloads an `.ics` file (times in UTC, works with Google / Outlook / Apple Calendar — no
  Calendar API). Meetings appear in the Dashboard week strip and on the Team page.

Tables (SQLite and Postgres): `meetings` (kind, title, reason, phase, status suggested / scheduled / done /
dismissed, suggested slots, start, length, place, agenda, notes), `meeting_rsvps`, `meeting_actions`.
The demo data has a past *Phase review: Design* with notes and an action item turned into a step, and an upcoming
*Catch-up meeting* (alex going, sam can't make it).

## My tasks: compact list + step details
Each step is one line: status icon (to do ○, in progress, ready for review, done ✓, blocked ⚠ in red, waiting 🔒
muted), the title (cut with "…" if long), the owner's initial in a circle (tooltip: name and role) and a due chip
(red when overdue, amber within 2 days). "Mine / Whole team" switches between your steps and everyone's; phases are
group headers with "x of y done". Clicking a step opens **Step details**: change the status (Start, Submit for
review / Mark done, Mark blocked with a reason, Approve / Request changes for the reviewer), what "done" looks like,
owner, due date with teaching week, hours, what it depends on and what it unlocks, the comments thread, and Break
down further / Edit assignment / Reassign (leader). The dialog stays open while you work in it; closing it keeps
the filter and the scroll position.

### Fully automatic meetings (on by default, per assignment)
- **Meeting plan when a group assignment is saved** — all *tentative*: a kick-off within 2 days of the start, a
  phase review at the planned end of each phase (the latest mini-deadline of its steps, +0–2 days; skipped when it
  would fall right after another meeting), and a final check 3–4 days before the deadline. Each one is put in the
  best slot of its window (`best_slots()`: availability, other assignments' deadlines, never two meetings of the
  same members at the same time; evenings if nobody set their free times).
- **Triggers** (phase done early, a step blocked > 2 days, 2+ steps overdue) book a tentative meeting directly
  (a planned phase review is moved forward instead); the 3-day cooldown stays.
- **Tentative → confirmed** automatically when at least half of the members answered Going, or 24 h before it
  starts. If more than half answered "Can't make it", it moves to the next best slot and everyone is told
  ("moved to Thu 8 pm (03 Dec) — 3/4 can come").
- The leader can still change the time / place or cancel; everyone can always RSVP. Members without free times get
  one reminder and a banner on the Team page.
- Tentative meetings are dashed, confirmed ones solid (Dashboard week strip and Team page).
- **Settings** (Team → Meetings → Settings, leader): Automatic meetings on / off (off = only suggestions, the
  leader picks the time), usual length (default 60 min), default place or online link. Stored on the assignment
  (`auto_meetings`, `meeting_minutes`, `meeting_link`).
- Demo: "Software engineering group project" — its kick-off was confirmed by RSVPs and its Design review was moved
  because 2 of 3 couldn't come.

### Editing (My tasks)
- **Edit** on an assignment opens the *Edit assignment* dialog: **Details** (title, module, start, deadline with
  teaching week) and **Team** (group work: roles and members; renaming a role keeps its steps). Steps are edited one
  at a time. The bulk table is still there, collapsed under *Advanced: edit all steps as a table* (Step, Who, Hours,
  Finish by).
- Clicking a step → **Edit step**: title, what "done" looks like, owner, hours, finish-by date and depends on
  (steps that already wait for this one can't be chosen, so there are no loops). Saving checks that the date is
  after every step it depends on and not after the deadline.
- **+ Add step** under each phase: title, owner, hours, depends on — the date is set automatically (after its
  prerequisites, or at the end of the phase).
- Mini-deadlines are recalculated automatically when the deadline, hours or dependencies change, with a short
  summary ("4 steps moved, latest now Fri 15 Jan"). Steps are listed by phase, then finish-by date.
- Dependency order is enforced after every date change (edit, break down, workload "Apply", new steps); a one-off
  migration fixed saved plans where a step was due before its prerequisite.

## Turnitin checkpoint (core/turnitin.py)
Turnitin has no student API, so the app does **not** check plagiarism itself.
- Every new plan gets **"Run the Turnitin check (target ≤ 20%)"** in the last phase, 3 days before the submission
  step (2 for very short plans), owned by the leader — or one per member ("Member 2: Run the Turnitin check on your
  section") when the brief says each member submits their own section. The submission step waits for it.
- The target comes from the guideline when it states one ("similarity must be below 15%"), otherwise 20%.
- The step's details have **Open Turnitin (APU LMS)** (opens a new tab). Link order: the assignment's own
  *Turnitin submission link* (Edit assignment → Details) → `TURNITIN_URL` in secrets (read with `st.secrets.get`,
  optional) → `https://lms2.apiit.edu.my/mod/assign/view.php?id=1285999`.
- Record the **similarity %**, optional **AI-writing %**, a note and the date checked (`turnitin_checks` table).
  Above the target: amber warning on the step, the assignment card and the Team page; the leader is notified.
- The final **submission step can't be marked Done** until the latest result is within the target, unless the
  leader overrides it with a reason (`assignments.turnitin_override`).
- History shows the recorded similarity for each finished assignment.

## Leader reports (Team page)
- **Contribution matrix** — per member: role, steps done / assigned, hours done (estimated hours of Done steps),
  share of all done hours %, on-time steps % (Done on or before the finish-by date) and the Turnitin result of
  their section. The leader and the reviewer see everyone and can **Download CSV** or **Download Word** (python-docx:
  "Workload matrix – <assignment>", "Generated from task records in Smart Task Manager on <date>", signature lines
  for every member — ready for the report's workload matrix). Members see only their own row.
- **Weekly summary** (leader) — plain text for the past and next 7 days: done this week, late or blocked (with days
  late), due next week, the next meeting (time, link) and the Turnitin status, with emoji bullets for a WhatsApp
  group. Shown in a code box (one-click copy); **Post to team activity** logs it and notifies every member.

## Tests
`tests/` holds unit tests that run on their own temporary database (app.db is never touched):
`test_completion.py` (a group is Completed only when the whole team is done), `test_accounts.py` (unique usernames in any case, unknown username creates nothing, wrong / right password, a
member who registers later sees the group), `test_contribution.py` (matrix numbers, member visibility, CSV / Word,
weekly summary), `test_turnitin.py`, `test_analysis.py`. Run `python tests/test_contribution.py` (each file) or `pytest tests`.
