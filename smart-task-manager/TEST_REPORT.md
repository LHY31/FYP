# Smart Task Manager — Final System Test Report

Test period: 3–4 December 2026 · Version: branch `usability-improvements` (uncommitted working copy)
Environment: macOS 15 (Apple silicon), Python 3.11, Streamlit 1.67, SQLite 3 and PostgreSQL 16.2 (local),
Google Chrome (headless) for screenshots and browser timing.

All tests ran on **temporary test databases** (a new empty SQLite file per test, or a separate local Postgres
database). The real `data/app.db` was backed up first to `data/app_backup_2026-12-03.db` and was never opened for
writing by any test (see section 9).

---

## 1. Summary

| Item | Number |
|---|---|
| System test cases in this report (tables in section 2) | 99 |
| Extra ML, LLM and security checks (sections 4 and 5) | 29 |
| Automated pytest tests (`pytest -q`) | 242 (all passed) |
| System test cases passed first time | 93 |
| Failed, then fixed and re-tested | 6 (BUG-01 to BUG-06) |
| Failed and still open | 0 |
| Usability notes (not bugs) | 8 |

Final pytest result (SQLite, with the ML dataset available):

```
$ pytest -q
242 passed in 60.73s
```

Same suite on PostgreSQL 16.2: `239 passed, 3 skipped` (2 tests migrate SQLite files and do not apply to Postgres;
the ML metric check is skipped when the dataset path is not set). Without the ML dataset: `241 passed, 1 skipped`.

How to run: `pytest -q` in `smart-task-manager/`. Optional: `STM_DATASET=<path to student_performance_dataset.csv>`
for the ML metric check, and `STM_TEST_DATABASE_URL=<postgres url>` to run everything on Postgres.

---

## 2. System test tables (functional testing)

Result: **Pass** = as expected · **Fixed** = failed first, fixed and passed on re-test · **Open** = still fails,
see the bug list. The "Automated in" column names the pytest file that repeats the test.

### 2.1 Accounts (sign in / create account)

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| ACC-01 | Accounts | Create a new account | Create account tab → username `New_Student`, password `goodpass1` twice → Create account | Account `new_student` (lower case) created, signed in, My profile opens | As expected | Pass |
| ACC-02 | Accounts | Duplicate username, other letter case | Create account with `DEMO` when `demo` exists | "This username is taken — try another." No account created | As expected | Pass |
| ACC-03 | Accounts | Two people register the same name at once | Insert the same name twice directly (bypassing the "taken" check) | Second insert rejected by the UNIQUE constraint as `UsernameTaken` (SQLite and Postgres) | As expected | Pass |
| ACC-04 | Accounts | Username rules | Username `x`, `has space`, `<b>bad</b>` | "Use 3–30 characters…" error | As expected | Pass |
| ACC-05 | Accounts | Short password / mismatch | Password `abc`; then `longpass1` vs `longpass2` | "at least 8 characters"; "The two passwords are different." | As expected | Pass |
| ACC-06 | Accounts | Sign in, unknown username | Sign in as `nobody` | "No account with this username…" and **no account is created** | As expected | Pass |
| ACC-07 | Accounts | Wrong password | Sign in as `demo` / `wrongpass` | "Wrong password." Not signed in | As expected | Pass |
| ACC-08 | Accounts | Right password, any letter case | Sign in as `Demo` / `demo1234` | Signed in as demo | As expected | Pass |
| ACC-09 | Accounts | Lock after 5 failed tries | 5 wrong passwords, then the right one | "wait 30 seconds"; the right password is refused during the wait | As expected | Pass |
| ACC-10 | Accounts | Old account without a password | Sign in to an account with no password | "Set a password to secure your account" (8+ chars) before entering | As expected | Pass |
| ACC-11 | Accounts | Change password | My profile → Change password with a wrong current password | "The current password is wrong." | As expected | Pass |

Automated in: `test_accounts.py`, `test_e2e_ui.py`.

### 2.2 Onboarding questionnaire and deadline-risk prediction

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| ONB-01 | Onboarding | Fill in the questionnaire | New user → My profile → procrastination slider 10 → Save and predict my risk | Risk level (High/Medium/Low) saved and shown | "High risk" shown and saved | Pass |
| ONB-02 | Onboarding | New user without a profile | Open Dashboard as a new user | Note "Complete My profile…"; a neutral risk is used | As expected | Pass |
| ONB-03 | ML model | Old or partial profile | Predict with `{}` or a missing answer (`None`) | A prediction, no crash | **Crashed (KeyError / TypeError)** → fixed: missing answers are filled by the model's imputers | Fixed (BUG-01) |
| RSK-01 | Task risk | Risk formula weights | Student 0.6, urgency 0.5, 1 of 2 steps behind | Parts 0.24 / 0.175 / 0.25; score 0.665 → High | As expected | Pass |
| RSK-02 | Task risk | Level thresholds | Scores just above and below 0.6 and 0.35 | ≥ 0.6 High, ≥ 0.35 Medium, else Low | As expected | Pass |
| RSK-03 | Task risk | Deadline passed | Open steps, deadline yesterday | Score 1.0, High | As expected | Pass |
| RSK-04 | Priority | Ranking | Near deadline vs far deadline vs done | near > far > done (−1) | As expected | Pass |

Automated in: `test_risk.py`, `test_ml_model.py`, `test_e2e_ui.py`.

### 2.3 New assignment (guideline upload, AI / template breakdown)

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| NEW-01 | New assignment | Individual, template | Title "Essay on renewable energy", deadline +20 days, "Use a template" → Preview → Save | Plan shows "From a template"; ≥ 4 steps, all due by the deadline | As expected | Pass |
| NEW-02 | New assignment | Upload a PDF guideline | Upload `dbs_brief.pdf` | Form filled: title, module, deadline 18 Dec 2026, group "5–7 per group", source "pattern matching" | As expected | Pass |
| NEW-03 | New assignment | Group of 7 from the PDF | Add 6 teammates → Create & save | 7 roles, every role has steps, Turnitin step (target 20%), meetings planned | As expected | Pass |
| NEW-04 | New assignment | Teammates without an account | Add 6 unknown usernames | Grey "not registered yet" chip for each | As expected | Pass |
| NEW-05 | New assignment | Upload a Word (.docx) guideline | Upload `se_brief.docx` | Individual work found, title filled, plan "From the marking scheme" | As expected | Pass |
| NEW-06 | New assignment | Scanned (image-only) PDF | Upload `scanned_brief.pdf` | "No text found in the PDF (it may be a scanned image)" | As expected | Pass |
| NEW-07 | Breakdown | Long steps are split | A 40 h AI step | Parts of at most 6 h, total still 40 h | **Last part was 7 h** → fixed: hours spread evenly | Fixed (BUG-02) |
| NEW-08 | Breakdown | Submission step never split | 8 h submit step, 7 h Turnitin step | Both kept whole | As expected | Pass |
| NEW-09 | Breakdown | Role assignment with duplicate role names | Leader + "Team Member 1…6" (7 roles), 21 steps | Every member gets work | As expected | Pass |
| NEW-10 | Breakdown | "Each member must …" in the brief | 3 roles + "Each member must design one constraint…" | One step per member | As expected | Pass |
| NEW-11 | Breakdown | Marking scheme | "Introduction 10% … Results 40%" | 4 components, plan ends with a submit step | As expected | Pass |
| NEW-12 | Breakdown | Plan source is shown | Preview with template / rubric / AI | Pill: "From a template", "From the marking scheme", "Planned by AI · model" | As expected | Pass |

Automated in: `test_e2e_ui.py`, `test_templates.py`, `test_llm.py`.

### 2.4 Mini-deadlines, scheduling, semester weeks, workload

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| SCH-01 | Scheduler | Never after the deadline | 12 steps, windows of 0–90 days, 1 or 3 roles | Every date between start and deadline | As expected (18 combinations) | Pass |
| SCH-02 | Scheduler | Buffer before the deadline | 20-day window | Last step 2 days (~10%) before the deadline | As expected | Pass |
| SCH-03 | Scheduler | Dependencies | Research → ERD → tables → queries, windows 3–40 days | A step is never due before a step it depends on | As expected | Pass |
| SCH-04 | Scheduler | Group work in parallel | 2 roles in the same phase | Both start at the same time | As expected | Pass |
| SCH-05 | Scheduler | Weekends | 10 steps over 14 days | Dates may fall on weekends (by design — students study at weekends) | As expected | Pass |
| SCH-06 | Scheduler | Empty step list | `schedule([])` | Empty list | **IndexError** → fixed with a one-line guard | Fixed (BUG-04) |
| SCH-07 | Scheduler | Change the deadline | Leader: Edit → Deadline +40 days → Save details | Open steps move; none after the new deadline | As expected | Pass |
| SEM-01 | Semester | Teaching week | Start Mon 21 Sep 2026; 3 Dec 2026 | Week 11 of 14 (default 14 weeks) | As expected | Pass |
| SEM-02 | Semester | Before / after the semester | 1 Sep and 30 Jan | "Before Week 1", "After Week 14" | As expected | Pass |
| SEM-03 | Semester | Deadline from "Week 12, Thursday" | resolve_deadline | Thu 10 Dec 2026, source teaching_week | As expected | Pass |
| SEM-04 | Semester | No deadline in the brief | No semester start set | Today + 14 days, marked "estimated" | As expected | Pass |
| WKL-01 | Workload | Weekly load | Done steps and overdue steps | Done steps ignored; overdue ones count in this week | As expected | Pass |
| WKL-02 | Workload | Peak week suggestion | 24 h in a week, capacity 21 h | Peak found; the **lightest** assignment is moved to an earlier week | As expected | Pass |

Automated in: `test_scheduler_workload.py`, `test_sus_semester.py`, `test_e2e_ui.py`.

### 2.5 My tasks, group work and collaboration

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| GRP-01 | Join code | Join with a code | New user opens `?join=CODE` → pick the open role → Join | Role filled, "You joined …" message | As expected | Pass |
| GRP-02 | Join code | Join twice | Join the same group again | "You are already in this group." | As expected | Pass |
| GRP-03 | Join code | Invalid code | `QQQQQQ`, `abc` | "No group assignment has this code." | As expected | Pass |
| GRP-04 | My tasks | Member sees only their part | alex opens My tasks (Mine) | Only Developer steps listed | As expected | Pass |
| GRP-05 | My tasks | Member marks a step done | alex → step → Submit for review | Status "Ready for review"; reviewer notified | As expected | Pass |
| GRP-06 | My tasks | Block a step | Mark blocked, reason "Waiting for the API keys" | Status blocked with reason; empty reason refused | As expected | Pass |
| GRP-07 | Comments | Comment with @mention | Comment "@demo can you help?" | Saved, demo notified | As expected | Pass |
| GRP-08 | Permissions | Member opens another member's step | alex opens a UI Designer step | No Start / Done / Block / Edit buttons | As expected | Pass |
| GRP-09 | Permissions | Leader-only actions | Member tries remove member, reassign role, Turnitin override | All refused | As expected | Pass |
| GRP-10 | Edit | Leader edits a step | Step dialog → Edit → title + hours → Save step | Saved | As expected | Pass |
| GRP-11 | Edit | Add and reassign | Leader adds a step and gives a role to another user | Step added; role reassigned; member cannot do this | As expected | Pass |
| GRP-12 | Completion | My part done, team not done | Dev finishes all own steps | Stays under All / Group work, "Your part is done", "Team: 1 of 3 steps", Low risk | As expected | Pass |
| GRP-13 | Completion | Whole team done or submitted | Submit step done | Moves to Completed for everyone | As expected | Pass |
| GRP-14 | History | Unfinished group in History | Member's part done, team not done → History | Not listed as completed | **Listed as "Completed"** → fixed: History uses the whole-team rule | Fixed (BUG-03) |
| GRP-15 | Mark all | Mark all as done / not done | Leader → ⋯ → Mark all as done, then Mark all as not done | All done except Turnitin + submit; assignment not "Completed"; then all open again | As expected | Pass |
| GRP-16 | Reports | Contribution matrix | Leader / member open Team | Leader sees all rows + CSV/Word; member sees own row only | As expected | Pass |

Automated in: `test_e2e_ui.py`, `test_completion.py`, `test_contribution.py`, `test_negative.py`.

### 2.6 Meetings, Turnitin, notifications, History, Feedback

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| MTG-01 | Meetings | Plan on save | Save a group assignment (30 days) | Kick-off first, final check last, all tentative, no duplicates, no two in one slot | As expected | Pass |
| MTG-02 | Meetings | Best slot | Everyone free Tue afternoon | That slot chosen; a day when a member has another deadline is skipped | As expected | Pass |
| MTG-03 | Meetings | Nobody set free times | No availability | Evenings suggested | As expected | Pass |
| MTG-04 | Meetings | RSVP from the Team page | demo and alex press "Going" | Meeting confirmed (2 of 3) | As expected | Pass |
| MTG-05 | Meetings | Confirm 24 h before | No answers, 20 h before start | Confirmed | As expected | Pass |
| MTG-06 | Meetings | Auto-move | 2 of 3 answer "Can't make it" | Moved to a new slot, everyone asked again | As expected | Pass |
| MTG-07 | Meetings | Cooldown | Second catch-up 2 days later; third after 5 days | Second refused, third allowed | As expected | Pass |
| TII-01 | Turnitin | Target from the brief | "below 20%", "should not exceed 15 %", none | 20, 15, none (default 20) | As expected | Pass |
| TII-02 | Turnitin | Result 27% | Record 27% → try to mark Submit done | Submit stays locked, warning "27% (target 20%)" | As expected | Pass |
| TII-03 | Turnitin | Result 12% | Record 12% | "Turnitin checkpoint passed — ready to submit" | As expected | Pass |
| TII-04 | Turnitin | Leader override | Override with a reason | Submit allowed; members and empty reasons refused | As expected | Pass |
| TII-05 | Turnitin | Out-of-range result | −1% and 101% | Refused | As expected | Pass |
| NOT-01 | Notifications | Bell | New notification → open the app → Mark all as read | Shown in the bell; unread count goes to 0 | As expected | Pass |
| HIS-01 | History | Finished work | Seed user opens History | Every fully finished assignment listed | As expected | Pass |
| SUS-01 | Feedback | Submit a SUS form | Answer all 10 (best answers) → Submit | Saved with score 100 | As expected | Pass |
| SUS-02 | Feedback | Incomplete form | Submit without answers | Error, nothing saved | As expected | Pass |
| SUS-03 | SUS | Scoring | Odd items x−1, even items 5−x, sum ×2.5 | [5,1]×5 = 100, [1,5]×5 = 0, all 3 = 50, [4,2]×5 = 75 | As expected | Pass |

Automated in: `test_meetings_turnitin.py`, `test_e2e_ui.py`, `test_sus_semester.py`.

### 2.7 Every page opens (smoke test)

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| UI-01 | All pages | Leader (demo) | Open all 8 pages | No exception | As expected (8/8) | Pass |
| UI-02 | All pages | Member (alex) | Open all 8 pages | No exception | As expected (8/8) | Pass |
| UI-03 | All pages | Brand-new user, no data | Open all 8 pages | No exception, empty states shown | As expected (8/8) | Pass |
| UI-04 | Sign-in page | Signed out | Open the app | "Sign in" and "Create account" tabs | As expected | Pass |

Screenshots: `tests/screenshots/01_sign_in.png` … `16_dashboard_mobile.png` (leader, member, new user, 390 px phone).

### 2.8 Negative and edge cases

| Test ID | Module | Test case | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| NEG-01 | New assignment | Empty title | Title "   " → Create & save | "Please give the assignment a title." Nothing saved | As expected | Pass |
| NEG-02 | New assignment | Deadline before start | Start +10 days, deadline +3 | "The assignment date must be before the deadline." | As expected | Pass |
| NEG-03 | New assignment | Deadline today | Deadline = today | Refused until the start date is moved to yesterday; then all steps due today | As expected (see usability note U-1) | Pass |
| NEG-04 | New assignment | 0 hours | Hours 0 | System estimates hours; steps 0.5–6 h | As expected | Pass |
| NEG-05 | New assignment | 300 hours | Hours 300 | Total ≈ 300 h, every step ≤ 6 h | **"Submit" step got 15 h** → fixed: submit ≤ 2 h, its share goes to the work steps; total still 300 h | Fixed (BUG-05) |
| NEG-06 | New assignment | Group with 1 member | Group on, no teammates | Saved with roles | As expected | Pass |
| NEG-07 | New assignment | Group with 10 members | 9 teammates, template plan | 10 roles, everyone gets work | **5 members got no step** → fixed: group hours scale with members (10 h → 50 h) and every member gets at least one step | Fixed (BUG-06) |
| NEG-08 | Input | Chinese and emoji title | "数据库系统作业 🚀📚 期末报告" | Saved and shown correctly | As expected | Pass |
| NEG-09 | Input | Very long title | 300 × "A" | Saved, pages still open | As expected | Pass |
| NEG-10 | Input | SQL-like input | Titles `' OR 1=1 --`, `Robert'); DROP TABLE users;--`; comment `'; DELETE FROM subtasks; --`; username `' OR 1=1 --` | Stored as plain text; tables intact; the username is rejected by the rules | As expected | Pass |
| NEG-11 | Input | HTML / script in title | `<script>alert('x')</script><b>bold</b>` | Shown as text on Dashboard, My tasks, Workload, History | As expected (escaped) | Pass |
| NEG-12 | Input | HTML in a comment | `<img src=x onerror=alert(1)>` | Shown as text, not rendered | As expected | Pass |
| NEG-13 | Input | Empty comment | "   " | Refused | As expected | Pass |
| NEG-14 | Files | Broken PDF | Not-really-a-PDF bytes | "Could not read the PDF … type the details in the form" | As expected | Pass |
| NEG-15 | Files | Empty file (0 bytes) | `empty.pdf` | Readable error | As expected | Pass |
| NEG-16 | Files | Random binary named .pdf | 25.6 KB random bytes | Readable error | As expected | Pass |
| NEG-17 | Files | Broken .docx, old .doc | Bad zip; `.doc` | "Could not read the Word file"; "Old Word files (.doc) can't be read…" | As expected | Pass |
| NEG-18 | Files | Huge file | 25 MB junk PDF; very long .docx | Fails fast (< 30 s); long text capped at 60,000 characters | As expected | Pass |
| NEG-19 | Access | Someone else's assignment | Put another user's step / assignment id into the session | Nothing of the other user is shown | As expected | Pass |

Automated in: `test_negative.py`.

---

## 3. Unit test results (pytest)

| Test file | What it covers | Tests | Result |
|---|---|---|---|
| test_risk.py | Risk formula 0.40/0.35/0.25, High ≥ 0.6, Medium ≥ 0.35, overdue, priority | 6 | 6 passed |
| test_scheduler_workload.py | Dates within the window (18 combinations), buffer, order, parallel roles, dependencies, weekends; weekly load, peaks, suggestions | 10 (27 with parameters) | all passed |
| test_sus_semester.py | SUS scoring and validation, grades; teaching week, 14-week default, resolve deadline | 7 (11) | all passed |
| test_meetings_turnitin.py | Best slot, evenings, plan, auto-confirm, 24 h rule, auto-move, RSVP check, cooldown; Turnitin target, gate, override, range | 12 (15) | all passed |
| test_templates.py | Templates, role assignment (also 7 roles with duplicate names), per-member steps, no split of submit / Turnitin, phases, marking scheme; submission ≤ 2 h for every template (BUG-05); every member gets work for every template with 5–12 members (BUG-06) | 15 (54) | all passed |
| test_accounts.py | Unique username (any case), unknown user, wrong / right password, later registration sees the group | 4 | all passed |
| test_completion.py | Whole-team completion rule, chip, counts, History | 4 | all passed |
| test_contribution.py | Matrix numbers, visibility, CSV / Word, weekly summary | 3 | all passed |
| test_turnitin.py / test_analysis.py | Turnitin rules, group size from the brief | 3 + 1 | all passed |
| test_ml_model.py | ML model (section 4) | 6 (12) | all passed |
| test_llm.py | Mocked LLM (section 4) | 10 (14) | all passed |
| test_e2e_ui.py | End-to-end UI flows, every page × 3 users | 21 (44) | all passed |
| test_negative.py | Edge cases and permissions | 20 (30) | all passed |
| test_security.py | Section 5 | 9 | all passed |
| test_database.py | Section 8 | 4 | all passed |
| **Total** | | **242** | **242 passed** |

(Numbers in brackets count each parameter set separately; the total counts them as pytest does.)

---

## 4. ML model and LLM results

### 4.1 ML model (`models/risk_model.joblib` + `risk_model_meta.json`)

| Test | Input | Expected | Actual | Result |
|---|---|---|---|---|
| ML-01 | Typical student (training medians) | High/Medium/Low, probabilities sum to 1 | Valid, sum = 1.000 | Pass |
| ML-02 | Best possible answers, "Focused" | Low risk | Low | Pass |
| ML-03 | Worst possible answers, "Burnout" | High risk | High | Pass |
| ML-04 | Out of range: study 99 h, −5 h, attendance 1000%, sleep 0, unknown mood | No crash, valid output | Valid | Pass |
| ML-05 | Missing answer (`None`), empty answers `{}` | No crash, valid output | Crashed → **fixed** (BUG-01) | Fixed |
| ML-06 | Reproduce the reported test metrics | Same split as the notebook (20% test, stratified, random_state 42) | See below | Pass |

Reproduced on the saved split (600 test students) with the saved model:

| Metric | Reported in `risk_model_meta.json` | Reproduced | Difference |
|---|---|---|---|
| Accuracy | 0.7467 | 0.7467 | 0.0000 |
| Macro F1 | 0.7409 | 0.7409 | 0.0000 |
| Recall of the HIGH-risk class | 0.8326 | 0.8326 | 0.0000 |

The dataset is not inside the project folder (`FYP_ML_Model/data/` is empty); the check reads it from the path
in `STM_DATASET` and is skipped when it is not set.

### 4.2 LLM / AI breakdown (mocked — no network, no API key used)

| Test | Situation | Expected | Actual | Result |
|---|---|---|---|---|
| LLM-01 | Model order | gemini-2.5-flash → gemini-3.5-flash → gemini-3.1-flash-lite | As expected | Pass |
| LLM-02 | Valid JSON (inside ```json fences) | Plan "llm", model gemini-2.5-flash, thinking switched off, dependencies kept | As expected | Pass |
| LLM-03 | Broken JSON / empty answer / refusal text / empty list / timeout from the first model | Next model is used | As expected (5 cases) | Pass |
| LLM-04 | All three models fail | Rule-based plan; reason per model ("timed out", "invalid JSON") | As expected | Pass |
| LLM-05 | API key rejected (401) | Stops after one call, rule-based plan, "API key rejected (401)" | As expected | Pass |
| LLM-06 | Model refuses `reasoning_effort` | Same model retried without it | As expected | Pass |
| LLM-07 | No key configured | Rule-based plan, "No LLM API key configured" | As expected | Pass |
| LLM-08 | 100 s time budget used up | Remaining models skipped, "time limit" | As expected | Pass |
| LLM-09 | Bad values (99 h, 0.1 h, 1 step, empty title) | Hours clamped to 0.5–40, then split ≤ 6 h; invalid plans rejected | As expected (after BUG-02 fix) | Pass |
| LLM-10 | Guideline analysis when every model fails | Pattern matching used, group size 5 from "(4-5)" | As expected | Pass |
| LLM-11 | The page says which source built the plan | "Planned by AI · model" / "From a template" / "AI was unavailable (…), so a rule-based plan was used." | As expected | Pass |

**Optional live call** (one call, key configured, made-up brief, no personal data): source `llm`, model
`gemini-2.5-flash`, 8 steps, 21 h, every phase present, longest step 5 h, **3.3 seconds**.

---

## 5. Security and privacy results

| Test ID | Check | How | Result |
|---|---|---|---|
| SEC-01 | Passwords hashed | Stored as `salt$hash` (PBKDF2-SHA256, 200,000 rounds, 16-byte random salt); same password → different hashes | Pass |
| SEC-02 | No plain password stored | The plain password does not appear anywhere in the database file | Pass |
| SEC-03 | Passwords never printed or logged | Code scan: no print / log / notify / st.write of a password variable | Pass |
| SEC-04 | Member privacy | Leader's Team, My tasks and Dashboard never show a member's ML risk, probabilities or questionnaire answers; the matrix and weekly summary contain step data only | Pass |
| SEC-05 | Member sees only their own matrix row | `visible_rows` for a member | Pass |
| SEC-06 | No access by changing ids | The only URL parameter read is `?join=CODE`; ids live in the server-side session; forcing another user's step / assignment id into the session shows nothing | Pass |
| SEC-07 | Leader-only actions | Remove / reassign members, Turnitin override, Edit, Delete, Mark all — refused or hidden for members | Pass |
| SEC-08 | HTML / script injection | Titles escaped; comments rendered without unsafe HTML (NEG-11, NEG-12) | Pass |
| SEC-09 | Secrets and databases not in git | `secrets.toml`, `data/*.db`, `*.db` are git-ignored; no `.db` or `secrets.toml` file is tracked | Pass |
| SEC-10 | No API key in git history | The configured key (compared, never printed) and Google / OpenAI key patterns searched in every commit of `git log --all -p` | Pass (not found) |
| SEC-11 | SQL parameterised | Code scan of every `execute()`: values always passed as `?` parameters; f-strings only insert fixed table / column names or `?` lists | Pass |
| SEC-12 | Brute force | 5 failed sign-ins → 30 s wait (per browser session) | Pass (see note U-8) |

---

## 6. Performance

Server-side render time (Streamlit AppTest, median of 5 runs after a warm-up), `python tests/perf_benchmark.py`:

| Operation | Median | Slowest |
|---|---|---|
| Dashboard (seed data, 59 steps) | 0.29 s | 0.31 s |
| My tasks (seed data) | 0.39 s | 0.53 s |
| Team (seed data) | 0.45 s | 0.78 s |
| Dashboard (50 assignments, 1,000 steps) | 0.42 s | 0.52 s |
| My tasks (50 assignments, 1,000 steps) | 0.54 s | 0.57 s |
| Team (50 assignments, 1,000 steps) | 0.51 s | 0.59 s |
| Workload (50 assignments, 1,000 steps) | 0.61 s | 0.79 s |
| History (50 assignments, 1,000 steps) | 0.46 s | 0.59 s |
| Rule-based plan from a template (no AI) | 0.2 ms | 0.2 ms |
| Rule-based plan from a PDF marking scheme, 7 roles | 1.3 ms | 1.4 ms |
| Read a guideline PDF (pattern matching) | 0.2 ms | 0.2 ms |
| ML risk prediction (one student) | 6.4 ms | 6.6 ms |
| AI plan (live Gemini call, one run) | 3.3 s | — |

Full page load in headless Chrome (seed data, local server, until Streamlit finished the script):

| Page | Load time |
|---|---|
| Sign in | 1.38 s (first load, includes starting the session) |
| Dashboard (leader) | 1.0–2.7 s |
| New assignment, My tasks, Team, History, My profile, Feedback | 0.77–0.80 s |
| Workload (charts) | 1.08 s |
| Member and new-user pages | 0.52–0.79 s |
| Phone width (390 px), My tasks / Dashboard | 0.79 s / 1.13 s |

All pages stay under the common 2–3 s target, and growing the data from 59 to 1,000 steps adds only about
0.1–0.2 s per page.

---

## 7. Bug list

| Bug ID | Description | Steps to reproduce | Expected | Actual | Severity | Status | Fix |
|---|---|---|---|---|---|---|---|
| BUG-01 | ML prediction crashed on a missing or empty answer | `predict_student_risk({})`, or a saved profile without one of the 15 answers, then open My profile | A prediction | KeyError / TypeError, page crash | Medium | **Fixed** | `core/risk.py`: build the model row with every feature; missing or empty answers become NaN and the model's own imputers fill them; the explanation text handles missing answers |
| BUG-02 | A split step could be longer than the 6 h limit | AI plan with a 40 h step | 7 parts ≤ 6 h | Last part 7 h (rounding remainder put on the last part) | Low | **Fixed** | `core/templates.py` `split_long_steps`: whole half-hours shared out evenly (e.g. 40 h → 6, 6, 6, 5.5, 5.5, 5.5, 5.5) |
| BUG-03 | History called an unfinished group assignment "Completed" | Member finishes their own steps, team does not → History | Not in History yet | Listed as "Completed on time" while My tasks shows it as active | Medium | **Fixed** | `views/history.py`: group work uses the whole-team rule (`team_progress`), same as My tasks and Dashboard; dates read safely |
| BUG-04 | `schedule([])` crashed | Call the scheduler with no steps | Empty list | IndexError | Low (the app never calls it with an empty list) | **Fixed** | `core/scheduler.py`: return `[]` for an empty list |
| BUG-05 | Submission step takes a share of the total hours | New assignment, 300 hours, General template | "Submit" ≈ 0.5–2 h | "Submit" 15 h (never split) | Low | **Fixed** | `core/templates.py`: the submission step is at most 2 h (`MAX_SUBMIT_HOURS`) and its share is spread over the other steps, so the total is kept (300 h → Submit 2 h); a submission step from the AI is capped the same way |
| BUG-06 | Large groups with a template plan leave members idle | Group of 10, template plan (no guideline) | Every member gets at least one step | 5 of 10 members get no step (template has 5–8 steps) | Medium | **Fixed** | `core/templates.py`: with no hours given, a group's estimate grows with its size (`group_hours`: 2 people = the individual estimate, each extra person +50%); after sharing out, a member with no step gets one moved from the busiest member, or the longest step is split in two (`give_everyone_work`); the leader submits from the start. Checked for every template with 5, 7, 10 and 12 members |

---

## 8. Usability notes (Nielsen's 10 heuristics — quick expert check, not a user test)

| No. | Heuristic | Observation | Suggestion |
|---|---|---|---|
| U-1 | Error prevention / match with the real world | A deadline of *today* is refused with "The assignment date must be before the deadline" because the start date defaults to today | Allow start = deadline, or say "move the start date back one day" |
| U-2 | Error prevention / user control | "Delete" in the ⋯ menu deletes the assignment (and the whole team's copy) with one click; there is no undo | A confirmation step or "type the title to delete" |
| U-3 | Help users recognise / recover | No "forgot password" — a student who forgets it has no way back in | At least tell them to ask the admin, or add a reset by the leader / admin |
| U-4 | Match with the real world | The risk explanation shows "score 0.72" and "(+0.38)" — technical for students | Keep the words, hide the numbers behind a "details" toggle |
| U-5 | Aesthetic and minimalist design | On a phone the card header buttons (Edit, ⋯, fold) stack full-width and take a lot of space (screenshot 15) | Put them in one row at narrow widths |
| U-6 | Flexibility / efficiency | The Team page is long: the activity list comes before meetings, so the RSVP buttons are far down | Move meetings above the activity list, or fold the activity list |
| U-7 | Visibility of system status | Contribution matrix shows "On-time steps 0%" for the seeded demo because demo steps were ticked after their dates; real use is fine, but in a demo it looks wrong | Seed demo steps with completion dates on time |
| U-8 | Error prevention (security) | The 30 s sign-in wait is per browser session; a new private window resets it | A per-username limit stored in the database |

---

## 9. What could not be tested, and why

| Area | Reason | What was done instead |
|---|---|---|
| Editing the role table (`st.data_editor`) by clicking cells, e.g. typing several "Team Member" rows | Streamlit AppTest cannot drive data_editor cells | Role numbering and assignment tested with 7 "Team Member" roles at function level; the 7- and 10-member groups were created through the teammates box |
| Clicking buttons inside the notification bell | The bell is an `st.fragment`; AppTest replays a fragment click as a full rerun, which Streamlit does not allow for `st.rerun(scope="fragment")` — this does not happen in a real browser | The bell's content was checked in the page and the same backend call (`mark_all_read`) was tested |
| Real-time collaboration by several people at once in browsers | Needs several real users / devices | Simulated with several accounts on one database (joins, RSVPs, reviews), and the duplicate-username race on SQLite and Postgres |
| Turnitin itself | Turnitin has no student API (by design the student records the result) | The checkpoint, gate and override were tested |
| Streamlit Community Cloud / hosted Postgres | Deployment not part of this test run | Local Postgres 16.2 ran the full suite (239 passed, 3 skipped) |
| Browsers other than Chrome; screen readers | Only headless Chrome was available | Desktop (1400 px) and phone (390 px) layouts checked by screenshot |
| Real user usability test (SUS with students) | Needs participants; this was an expert check only | Nielsen heuristics (section 8); the SUS form and scoring were tested |
| Byte-for-byte check that `data/app.db` never changed | The owner's own Streamlit server was running at the same time and wrote to `app.db` (steps ticked and notifications on 3 Dec 16:35–16:36) | Every test uses a temporary database; a guard checks that no test user ever appears in the real `app.db` (none did) |

---

## Appendix: test files and data

- `tests/conftest.py` — temporary database per test, hides the real AI key, guards the real database.
- `tests/fixtures/` — `dbs_brief.pdf` (group brief with marking scheme), `se_brief.docx` (individual brief with a
  marking table), `scanned_brief.pdf` (image only, no text).
- `tests/screenshots/` — 16 screenshots (leader, member, new user, phone width), taken from a separate copy of the
  app with its own demo database.
- `tests/perf_benchmark.py` — the performance numbers in section 6.
