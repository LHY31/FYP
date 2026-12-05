"""Security and privacy: password storage, no plain passwords, member privacy, access by id, secrets not in git,
parameterised SQL."""
import ast
import re
import subprocess
from datetime import timedelta

from conftest import ROOT, app_test, make_group, make_user, page_text
from core import clock, db, reports

T = clock.today()


# ---------------- passwords ----------------
def test_passwords_are_salted_pbkdf2_hashes():
    a, b = db.register_user("hash_a", "SamePassword1"), db.register_user("hash_b", "SamePassword1")
    for u in (a, b):
        stored = db.get_user(u["id"])["password_hash"]
        salt, digest = stored.split("$")
        assert "SamePassword1" not in stored and len(salt) == 32 and len(digest) == 64
    assert db.get_user(a["id"])["password_hash"] != db.get_user(b["id"])["password_hash"]     # different salts
    assert db.check_password(db.get_user(a["id"]), "SamePassword1")
    assert not db.check_password(db.get_user(a["id"]), "samepassword1")


def test_plain_password_is_nowhere_in_the_database_file(tmp_path):
    db.register_user("plain_check", "VerySecret123")
    raw = db.DB_PATH.read_bytes() if db.DB_PATH.exists() else b""
    assert b"VerySecret123" not in raw


def test_passwords_are_never_printed_or_logged():
    """No print / logging / st.write of a password variable anywhere in the app code."""
    bad = []
    for f in list((ROOT / "core").glob("*.py")) + list((ROOT / "views").glob("*.py")) + [ROOT / "app.py"]:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"(print|logging\.\w+|logger\.\w+|st\.write|collab\.log|notify)\(.*\b(password|new_pw|pw)\b",
                         line):
                bad.append(f"{f.name}:{i}")
    assert not bad, bad


# ---------------- privacy ----------------
def test_leader_never_sees_members_ml_risk_or_answers():
    lead = make_user("priv_lead", risk_level="Low", probs={"High": 0.1, "Medium": 0.2, "Low": 0.7})
    make_user("priv_mem", risk_level="High", probs={"High": 0.91, "Medium": 0.06, "Low": 0.03},
                    answers={"stress_level": 10, "mental_state": "Burnout"})
    aid = make_group(lead, {"Lead": "priv_lead", "Dev": "priv_mem"},
                     [("Plan", 2, "Lead", 2, {}), ("Build", 4, "Dev", 5, {})])
    for page in ("team", "my_tasks", "dashboard"):
        text = page_text(app_test(lead, page))
        assert "Burnout" not in text and "91%" not in text and "0.91" not in text, page
        assert "priv_mem · High" not in text and "High deadline risk" not in text, page
    rows = reports.contribution_matrix(db.get_assignment(aid))
    assert all(set(r) == {"role", "member", "done", "assigned", "hours_done", "share_pct", "on_time_pct",
                          "turnitin"} for r in rows)                      # step data only, no risk / profile
    assert "risk" not in reports.weekly_summary(db.get_assignment(aid)).lower()


def test_member_sees_only_own_row_of_the_matrix():
    lead = make_user("mx_lead")
    make_user("mx_mem")
    aid = make_group(lead, {"Lead": "mx_lead", "Dev": "mx_mem"}, [("A", 1, "Lead", 2, {}), ("B", 1, "Dev", 3, {})])
    rows = reports.visible_rows(db.get_assignment(aid), "mx_mem")
    assert [r["member"] for r in rows] == ["mx_mem"]


# ---------------- access by id ----------------
def test_ids_are_not_in_urls_and_other_users_work_is_not_reachable():
    """The only URL parameter the app reads is ?join=CODE; every id lives in the server-side session."""
    reads = set()
    for f in list((ROOT / "views").glob("*.py")) + [ROOT / "app.py"]:
        reads |= set(re.findall(r"""query_params(?:\[|\.get\()\s*["'](\w+)["']""", f.read_text()))
        reads |= {"?" for _ in re.findall(r"query_params\.(?:to_dict|items|keys)\(", f.read_text())}
    assert reads == {"join"}, reads
    owner, other = make_user("id_owner"), make_user("id_other")
    aid = db.create_assignment(owner["id"], "Owner only", "", "", T + timedelta(days=8), False, "template",
                               [{"title": "Secret step", "est_hours": 1, "planned_due": T + timedelta(days=1)}])
    sid = db.list_subtasks(aid)[0]["id"]
    at = app_test(other, "my_tasks", open_step=sid, edit_aid=aid)     # ids forced into the session
    assert not at.exception and "Secret step" not in page_text(at) and "Owner only" not in page_text(at)
    assert "Secret step" not in [b.label for b in at.button]


# ---------------- secrets and git ----------------
def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def test_secrets_and_databases_are_gitignored():
    for path in (".streamlit/secrets.toml", "data/app.db", "data/app_backup_2026-12-03.db", "data/other.db"):
        assert _git("check-ignore", "-q", path).returncode == 0, path
    tracked = _git("ls-files").stdout.splitlines()
    assert not [t for t in tracked if t.endswith((".db", "secrets.toml"))]


def test_no_api_key_in_git_history():
    """Looks for the configured key (never printed) and for common key shapes in every commit."""
    secrets = ROOT / ".streamlit" / "secrets.toml"
    key = None
    if secrets.exists():
        m = re.search(r'^LLM_API_KEY\s*=\s*"([^"]+)"', secrets.read_text(), re.M)
        key = m.group(1) if m and len(m.group(1)) > 10 else None
    history = _git("log", "--all", "-p", "--no-color").stdout
    assert history, "git history could not be read"
    if key:
        assert key not in history, "the configured API key is in the git history"
    assert not re.search(r"AIza[0-9A-Za-z_\-]{35}", history), "a Google API key is in the git history"
    assert not re.search(r"sk-[A-Za-z0-9]{32,}", history), "an OpenAI-style key is in the git history"


# ---------------- SQL ----------------
ALLOWED = {"table", "name", "kind", "','.join('?' * len(names))", "','.join('?' * len(keep))",
           "', '.join(tables)", "cols", "', '.join('?' * 10)"}     # cols = the fixed SUS columns q1..q10
ADAPTER = ("db.py", "_PgConnection")      # the Postgres adapter only appends a fixed " RETURNING id"


def test_sql_is_parameterised():
    """Every execute() with an f-string only inserts internal names or '?' placeholder lists, never a value."""
    bad = []
    for f in list((ROOT / "core").glob("*.py")) + list((ROOT / "views").glob("*.py")) + [ROOT / "app.py"]:
        tree = ast.parse(f.read_text())
        skip = {id(n) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and (f.name, c.name) == ADAPTER
                for n in ast.walk(c)}
        for node in ast.walk(tree):
            if id(node) in skip:
                continue
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "execute" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.JoinedStr):
                    for v in arg.values:
                        if isinstance(v, ast.FormattedValue):
                            src = ast.unparse(v.value)
                            if src not in ALLOWED:
                                bad.append(f"{f.name}:{node.lineno} {src}")
                elif isinstance(arg, ast.BinOp) or (isinstance(arg, ast.Call) and
                                                    getattr(arg.func, "attr", "") == "format"):
                    bad.append(f"{f.name}:{node.lineno} string building")
    assert not bad, bad
