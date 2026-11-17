# Smart Task Manager (FYP — Lim Hong Yu, TP071459)

A web-based smart task manager that uses machine learning and an LLM to help students manage academic projects.

## Features
| Page | What it does | Report link |
|---|---|---|
| My Profile | 15-question study-habit form → Logistic Regression model predicts deadline risk (High/Medium/Low) and explains why | FR: Predict delay risk |
| New Assignment | Describe the assignment → AI (LLM) or rule-based template breaks it into steps with hours → editable → auto-scheduled mini-deadlines. Group mode assigns steps to roles | FR: Auto decomposition, NL input, hours + phased deadlines, template fallback, scheduling, role allocation |
| My Tasks | Assignments ranked by priority (risk + deadline closeness), tick steps done, shows *why* a task is risky | FR: Prioritisation, persistent storage |
| Dashboard | KPIs, focus list, risk overview, deadline timeline, progress | FR: Progress & deadline dashboard |
| Workload Balancer | Weekly hours across all assignments vs your capacity, finds overloaded weeks, suggests starting lighter assignments early (one-click apply) | FR: Multi-task workload balancing |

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

`secrets.toml` is in `.gitignore`, so the key never goes to GitHub (NFR: credentials managed securely).

## Project structure
```
app.py                  entry point + navigation
views/                  one file per page
core/db.py              SQLite (users, assignments, subtasks, roles)
core/llm.py             LLM prompt, JSON validation, fallback to templates
core/templates.py       rule-based task templates
core/scheduler.py       mini-deadline scheduling
core/risk.py            ML model loading, student risk, task risk, priority
core/workload.py        weekly load, peak detection, suggestions
models/                 risk_model.joblib + risk_model_meta.json (from the notebook)
scripts/seed_demo.py    demo data
```

## How the task risk works (for Chapter 4/5)
```
student_risk = P(High)×1 + P(Medium)×0.5          (from the ML model)
urgency      = remaining hours ÷ (days left × daily study hours), capped at 1
behind       = share of steps past their mini-deadline (×2, capped at 1)
task_part    = 0.60·urgency + 0.40·behind
task_risk    = 0.20·student_risk + 0.80·task_part   → High ≥ 0.6, Medium ≥ 0.35  (overdue = 1.0)
priority     = 0.6·task_risk + 0.4·closeness,  closeness = 1 / (1 + days_left/7)
```

## Deploy to Streamlit Community Cloud
1. Push this folder to a GitHub repository (secrets.toml is excluded automatically).
2. Go to https://share.streamlit.io → New app → choose the repo, main file `app.py`.
3. In the app's **Settings → Secrets**, paste the contents of your secrets.toml.

**Known limitation:** Streamlit Cloud's disk is temporary, so the SQLite database can reset when the app restarts.
This is acceptable for the demo and SUS testing sessions; mention it in your limitations (future work: hosted database).
