"""Performance benchmark (not a pytest test). Run:  python tests/perf_benchmark.py

Uses temporary SQLite databases only. Times the server-side render of Dashboard / My tasks / Team with
(a) the seed_demo.py data and (b) a generated dataset of 50 assignments and 1,000 steps, plus the time to build a
rule-based plan. Each number is the median of 5 runs (after one warm-up run)."""
import os
import runpy
import statistics
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.pop("DATABASE_URL", None)

from core import clock, db, llm  # noqa: E402

llm._get_secret = lambda name, default=None: default          # never call the live AI here
RUNS = 5


def timed(fn):
    fn()                                                      # warm-up (imports, model loading, caches)
    times = []
    for _ in range(RUNS):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    return statistics.median(times), max(times)


def page(user, name):
    from streamlit.testing.v1 import AppTest

    def run():
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
        at.session_state["user_id"] = user["id"]
        at.run()
        if name != "dashboard":
            at.switch_page(f"views/{name}.py").run()
        assert not at.exception, [str(e.value)[:200] for e in at.exception]
    return run


def fresh(name):
    db.DB_PATH = Path(tempfile.mkdtemp()) / f"{name}.db"
    db.init_db()


def big_dataset():
    """50 assignments x 20 steps = 1,000 steps for one user; 10 of them are group work with 4 members."""
    from core.scheduler import schedule
    from core.templates import assign_roles, build_from_template, split_long_steps
    T = clock.today()
    me = db.create_user("perf_user", "password1")
    for n in ("perf_b", "perf_c", "perf_d"):
        db.create_user(n, "password1")
    names = list(__import__("core.templates", fromlist=["TEMPLATES"]).TEMPLATES)
    for i in range(50):
        group = i % 5 == 0
        steps = split_long_steps(build_from_template(names[i % len(names)], 60))
        steps = (steps * 4)[:20]
        steps = [{**s, "title": f"{s['title']} #{k}"} for k, s in enumerate(steps)]
        roles = ["Lead", "Dev", "Writer", "Tester"] if group else []
        if roles:
            steps = assign_roles(steps, roles)
        planned = schedule(steps, T + timedelta(days=7 + i), T - timedelta(days=5))
        aid = db.create_assignment(me["id"], f"Perf assignment {i}", "", f"M{i % 7}", T + timedelta(days=7 + i), group,
                                   "template", planned,
                                   [{"name": r, "member": m} for r, m in zip(roles, ["perf_user", "perf_b", "perf_c",
                                                                                     "perf_d"])] if group else None)
        for s in db.list_subtasks(aid)[:i % 20]:
            db.set_subtask_status(s["id"], True)
    with db.connect() as con:
        n = con.execute("SELECT COUNT(*) AS n FROM subtasks").fetchone()["n"]
    return db.get_user(me["id"]), n


def main():
    rows = []
    fresh("seed")
    runpy.run_path(str(ROOT / "scripts" / "seed_demo.py"), run_name="__main__")
    demo = db.get_user_by_name("demo")
    with db.connect() as con:
        seed_steps = con.execute("SELECT COUNT(*) AS n FROM subtasks").fetchone()["n"]
    for p in ("dashboard", "my_tasks", "team"):
        med, mx = timed(page(demo, p))
        rows.append((f"{p} (seed data, {seed_steps} steps)", med, mx))

    fresh("big")
    user, n = big_dataset()
    for p in ("dashboard", "my_tasks", "team", "workload", "history"):
        med, mx = timed(page(user, p))
        rows.append((f"{p} (50 assignments, {n} steps)", med, mx))

    from core.llm import decompose
    from core.templates import plan_from_guideline
    brief = (ROOT / "tests" / "fixtures" / "dbs_brief.pdf")
    import io
    b = io.BytesIO(brief.read_bytes())
    b.name = "dbs_brief.pdf"
    text = llm.extract_guideline_text(b)
    med, mx = timed(lambda: decompose("Essay", "Write an essay on climate policy", "2026-12-30"))
    rows.append(("rule-based plan from a template (no AI)", med, mx))
    med, mx = timed(lambda: plan_from_guideline(text, "General assignment", None, [f"R{i}" for i in range(7)]))
    rows.append(("rule-based plan from the PDF marking scheme, 7 roles", med, mx))
    med, mx = timed(lambda: llm.analyse_guideline(text, "dbs_brief.pdf"))
    rows.append(("read the guideline PDF (pattern matching)", med, mx))
    from core.risk import predict_student_risk, load_model
    meta = load_model()[1]
    answers = {**meta["feature_medians"], "mental_state": "Balanced"}
    med, mx = timed(lambda: predict_student_risk(answers))
    rows.append(("ML risk prediction (one student)", med, mx))

    print("\n| Operation | Median | Slowest |\n|---|---|---|")
    fmt = lambda t: f"{t:.2f} s" if t >= 0.1 else f"{t * 1000:.1f} ms"
    for name, med, mx in rows:
        print(f"| {name} | {fmt(med)} | {fmt(mx)} |")


if __name__ == "__main__":
    main()
