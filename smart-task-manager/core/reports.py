"""Leader reports from the task records: the contribution (workload) matrix and a weekly summary to share.

Only step-level data is used (who did which step, hours, dates, Turnitin result) — never anyone's ML risk or
profile answers.
"""
import io
from datetime import date, datetime, timedelta

from core import clock, collab, db, turnitin


# ---------------- contribution matrix ----------------
def contribution_matrix(a: dict) -> list[dict]:
    """One row per role: member, steps done / assigned, hours done (estimated hours of Done steps), share of all
    done hours %, on-time steps % (Done on or before their finish-by date), and the latest Turnitin result of
    that role's Turnitin check (if any)."""
    steps, roles = db.list_subtasks(a["id"]), db.list_roles(a["id"])
    done_total = sum(s["est_hours"] for s in steps if s["status"] == "done") or 0
    rows = []
    for r in roles:
        mine = [s for s in steps if s.get("role") == r["name"]]
        done = [s for s in mine if s["status"] == "done"]
        hours = sum(s["est_hours"] for s in done)
        on_time = [s for s in done if s.get("completed_at") and s["completed_at"][:10] <= s["planned_due"]]
        checks = [s for s in mine if s.get("kind") == "turnitin"]
        result = next((x for x in (turnitin.latest(a["id"], s["id"]) for s in checks) if x), None)
        rows.append({"role": r["name"], "member": r["member"] or "",
                     "done": len(done), "assigned": len(mine), "hours_done": hours,
                     "share_pct": round(100 * hours / done_total) if done_total else 0,
                     "on_time_pct": round(100 * len(on_time) / len(done)) if done else None,
                     "turnitin": result["similarity"] if result else None})
    return rows


def can_see_all(a: dict, username: str) -> bool:
    return username in (collab.leader_of(a), collab.reviewer_of(a))


def visible_rows(a: dict, username: str) -> list[dict]:
    """Leader and reviewer see everyone; a member sees only their own row."""
    rows = contribution_matrix(a)
    return rows if can_see_all(a, username) else [r for r in rows if r["member"] == username]


COLUMNS = [("role", "Role"), ("member", "Member"), ("steps", "Steps done / assigned"), ("hours_done", "Hours done"),
           ("share_pct", "Share of done hours %"), ("on_time_pct", "On-time steps %"), ("turnitin", "Turnitin %")]


def table_rows(rows: list[dict]) -> list[dict]:
    """Rows with the display columns (same for the page, the CSV and the Word file)."""
    fmt = lambda v, suffix="": "—" if v is None else f"{v:g}{suffix}"
    return [{"Role": r["role"], "Member": r["member"] or "(open)", "Steps done / assigned": f"{r['done']} / {r['assigned']}",
             "Hours done": fmt(r["hours_done"]), "Share of done hours %": fmt(r["share_pct"]),
             "On-time steps %": fmt(r["on_time_pct"]), "Turnitin %": fmt(r["turnitin"])} for r in rows]


def matrix_csv(a: dict, rows: list[dict]) -> bytes:
    import pandas as pd
    return pd.DataFrame(table_rows(rows)).to_csv(index=False).encode("utf-8")


def matrix_docx(a: dict, rows: list[dict], today: date | None = None) -> bytes:
    """Word file 'Workload matrix – <assignment>' with the table and empty signature lines (python-docx)."""
    from docx import Document
    from docx.shared import Pt
    today = today or clock.today()
    doc = Document()
    doc.add_heading(f"Workload matrix – {a['title']}", level=1)
    doc.add_paragraph(f"Generated from task records in Smart Task Manager on {today:%d %B %Y}.")
    data = table_rows(rows)
    headers = [h for _, h in COLUMNS]
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, h in zip(table.rows[0].cells, headers):
        cell.text = h
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for r in data:
        cells = table.add_row().cells
        for cell, h in zip(cells, headers):
            cell.text = str(r[h])
    doc.add_paragraph("")
    doc.add_paragraph("Agreed and signed by all group members:")
    for r in data:
        p = doc.add_paragraph(f"{r['Member']} ({r['Role']})\t\tSignature: ______________________\tDate: ____________")
        p.paragraph_format.space_after = Pt(14)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------- weekly summary to share ----------------
def weekly_summary(a: dict, today: date | None = None) -> str:
    """Plain text for the past 7 and next 7 days, short lines with emoji bullets (for a WhatsApp group)."""
    from core import meetings
    today = today or clock.today()
    week_ago, next_week = today - timedelta(days=7), today + timedelta(days=7)
    steps, roles = db.list_subtasks(a["id"]), db.list_roles(a["id"])
    who = lambda s: collab.owner_of_step(s, a, roles)
    done = [s for s in steps if s["status"] == "done" and s.get("completed_at")
            and week_ago.isoformat() < s["completed_at"][:10] <= today.isoformat()]
    late = [s for s in steps if s["status"] != "done" and s["planned_due"] < today.isoformat()]
    blocked = [s for s in steps if s["status"] == "blocked" and s not in late]
    due = sorted([s for s in steps if s["status"] != "done"
                  and today.isoformat() <= s["planned_due"] <= next_week.isoformat()], key=lambda s: s["planned_due"])
    lines = [f"📋 {a['title']} — weekly update ({week_ago + timedelta(days=1):%d %b}–{today:%d %b})", ""]
    lines.append(f"✅ Done this week ({len(done)}):")
    lines += [f"• {who(s)}: {s['title']}" for s in done] or ["• nothing yet"]
    lines += ["", f"⚠️ Late or blocked ({len(late) + len(blocked)}):"]
    for s in late:
        days = (today - date.fromisoformat(s["planned_due"])).days
        lines.append(f"• {who(s)}: {s['title']} — {days} day{'s' if days != 1 else ''} late"
                     + (f" (blocked: {s.get('blocked_reason')})" if s["status"] == "blocked" else ""))
    lines += [f"• {who(s)}: {s['title']} — blocked: {s.get('blocked_reason') or 'no reason given'}" for s in blocked]
    if not late and not blocked:
        lines.append("• none 🎉")
    lines += ["", f"📅 Due next 7 days ({len(due)}):"]
    lines += [f"• {who(s)}: {s['title']} ({date.fromisoformat(s['planned_due']):%a %d %b})" for s in due] or ["• nothing due"]
    upcoming = sorted([m for m in meetings.list_meetings(a["id"], ("tentative", "confirmed", "scheduled"))
                       if m["start_at"] and m["start_at"] >= clock.now().isoformat(timespec="minutes")],
                      key=lambda m: m["start_at"])
    lines.append("")
    if upcoming:
        m = upcoming[0]
        start = datetime.fromisoformat(m["start_at"])
        lines.append(f"🗓️ Next meeting: {m['title']} — {start:%a %d %b, %H:%M}"
                     + ("" if meetings.is_confirmed(m) else " (tentative)")
                     + (f" · {m['location']}" if m.get("location") else ""))
    else:
        lines.append("🗓️ Next meeting: none planned")
    st_ = turnitin.status(a)
    if st_["checks"]:
        last = st_["latest"]
        if not last:
            lines.append(f"🔍 Turnitin: not checked yet (target ≤ {st_['target']:g}%)")
        else:
            ok = last["similarity"] <= st_["target"]
            lines.append(f"🔍 Turnitin: {last['similarity']:g}% (target ≤ {st_['target']:g}%) "
                         + ("✅" if ok else "⚠️ above target"))
    return "\n".join(lines)


def post_summary(a: dict, actor: dict, text: str):
    """Log the summary in the team activity and notify every member."""
    collab.log(a["id"], actor, "posted the weekly summary")
    short = " · ".join(x.strip() for x in text.splitlines() if x.strip())[:400]
    for p in [a["owner"]] + [r["member"] for r in db.list_roles(a["id"]) if r["member"]]:
        collab.notify(p, "team", f"Weekly summary for “{a['title']}”: {short}", a["id"], actor=actor)
