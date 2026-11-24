import json

import pandas as pd
import streamlit as st

from core import clock, db, meetings, semester
from core.risk import QUESTIONS, load_model, predict_student_risk
from core.ui import chip, current_user, html, page_header, risk_color

user = current_user()
_, meta = load_model()
saved = json.loads(user["profile_json"]) if user.get("profile_json") else {}

page_header("My profile", "Answer honestly — there are no right answers. The model uses these 15 study habits to "
                          "predict how likely you are to fall behind on deadlines. It takes about 1 minute.")

SLIDER_1_10 = {"procrastination_index", "consistency_score", "focus_score", "motivation_level",
               "revision_efficiency", "burnout_risk", "stress_level", "financial_stress"}

with st.form("profile"):
    answers = {}
    col1, col2 = st.columns(2, gap="large")
    for i, f in enumerate(meta["features"]):
        q, unit = QUESTIONS[f]
        col = col1 if i % 2 == 0 else col2
        default = saved.get(f, meta["feature_medians"].get(f))
        with col:
            if f in meta["categorical_features"]:
                opts = meta["categorical_options"][f]
                answers[f] = st.selectbox(q, opts, index=opts.index(saved.get(f, "Balanced")))
            elif f in SLIDER_1_10:
                answers[f] = st.slider(q, 1, 10, int(default))
            else:
                lo, hi = meta["feature_ranges"][f]
                if unit in ("%", "sessions"):
                    answers[f] = st.slider(f"{q} ({unit})", int(lo), int(hi), int(default),
                                           format="%d%%" if unit == "%" else "%d")
                else:
                    answers[f] = st.slider(f"{q} ({unit})", float(lo), float(hi), round(float(default) * 2) / 2, step=0.5,
                                           format="%.1f h")
    submitted = st.form_submit_button("Save and predict my risk", icon=":material/psychology:", type="primary",
                                      width="stretch")

if submitted:
    result = predict_student_risk(answers)
    db.save_profile(user["id"], answers, result["risk_level"], result["probabilities"],
                    daily_hours=float(answers["study_hours_per_day"]))
    st.session_state["last_prediction"] = result
    st.rerun()

result = st.session_state.get("last_prediction") or (predict_student_risk(saved) if saved else None)
if result:
    st.write("")
    level = result["risk_level"]
    with st.container(border=True):
        html(f"<div class='stm-section'><span>Your predicted deadline risk</span>"
             f"{chip(level + ' risk', risk_color(level), size='0.85rem')}</div>")
        p = result["probabilities"]
        m = st.columns(3)
        for col, lvl in zip(m, ("High", "Medium", "Low")):
            with col.container(border=True):
                st.metric(f"{lvl} risk", f"{p[lvl]:.0%}")

        f1, f2 = st.columns(2, gap="large")
        with f1:
            st.markdown("**What increases your risk**")
            for name, _ in result["factors"]["raise"] or [("Nothing stands out", 0)]:
                st.markdown(f":red[:material/trending_up:] {name.capitalize()}")
        with f2:
            st.markdown("**What protects you**")
            for name, _ in result["factors"]["lower"] or [("Nothing stands out", 0)]:
                st.markdown(f":green[:material/shield:] {name.capitalize()}")
    st.caption("How this works: a Logistic Regression model trained on 3,000 student profiles (test accuracy "
               f"{meta['test_metrics']['Accuracy']:.0%}). It is a planning aid, not a diagnosis. Your risk is combined "
               "with each assignment's workload and time left to rank your tasks.")

# ---------------- semester calendar (teaching weeks) ----------------
st.write("")
sem = semester.from_user(user)
with st.container(border=True):
    html("<div class='stm-section'><span>Semester calendar</span>"
         + (f"<span class='stm-muted'>Today: {semester.now_text(clock.today(), sem)}</span>" if sem.known else "")
         + "</div>")
    st.caption("Used for teaching weeks (\"Week 9 of 14\") and to turn \"submit in Week 10\" in a brief into a date. "
               "Without it, deadlines that are not written as a date are only estimated.")
    with st.form("semester", border=False):
        s1, s2 = st.columns([2, 1])
        start = s1.date_input("Semester start date (Monday of Week 1)", value=sem.start, format="DD/MM/YYYY")
        weeks = s2.number_input("Semester length in weeks", 1, 30, value=sem.weeks, step=1)
        b1, b2 = st.columns([1, 1])
        if b1.form_submit_button("Save semester", icon=":material/calendar_month:", type="primary"):
            if start is None:
                st.error("Pick the start date of Week 1.")
            else:
                monday = semester.monday_of(start)
                db.set_semester(user["id"], monday, int(weeks))
                st.session_state["sem_saved"] = (f"Saved: Week 1 starts on Monday {monday:%d %b %Y}"
                                                 + (f" (moved from {start:%a %d %b}, the week starts on Monday)"
                                                    if monday != start else "") + ".")
                st.rerun()
        if sem.known and b2.form_submit_button("Clear", icon=":material/close:"):
            db.set_semester(user["id"], None, int(weeks))
            st.rerun()
    if note := st.session_state.pop("sem_saved", None):
        st.success(note, icon=":material/check_circle:")

# ---------------- weekly availability (for group meetings) ----------------
st.write("")
with st.container(border=True):
    free = meetings.availability(user)
    html("<div class='stm-section'><span>When are you usually free?</span>"
         f"<span class='stm-muted'>{len(free)} of 21 slots ticked</span></div>")
    st.caption("Used to suggest group meeting times that suit everyone (morning 10:00, afternoon 14:00, "
               "evening 20:00). Teammates only see whether you are free in a suggested slot.")
    with st.form("availability", border=False):
        grid = pd.DataFrame([{"When": part, **{d: f"{d}-{part}" in free for d in meetings.DAYS}}
                             for part in meetings.PARTS])
        edited = st.data_editor(grid, hide_index=True, width="stretch", key="avail_grid",
                                column_config={"When": st.column_config.TextColumn("", disabled=True, width=90),
                                               **{d: st.column_config.CheckboxColumn(d, width=60)
                                                  for d in meetings.DAYS}})
        if st.form_submit_button("Save availability", icon=":material/event_available:"):
            db.set_availability(user["id"], [f"{d}-{r['When']}" for r in edited.to_dict("records")
                                             for d in meetings.DAYS if r[d]])
            st.session_state["sem_saved"] = "Availability saved."
            st.rerun()

# ---------------- password (the only place an existing account can get or change one) ----------------
st.write("")
has_pw = bool(user.get("password_hash"))
with st.expander("Password" + (" — set" if has_pw else " — not set: anyone who knows your username can open your "
                                                       "tasks"), icon=":material/lock:", expanded=not has_pw):
    with st.form("password", border=False):
        current = st.text_input("Current password", type="password") if has_pw else ""
        new_pw = st.text_input("New password", type="password", help="At least 4 characters.")
        again = st.text_input("Repeat the new password", type="password")
        if st.form_submit_button("Change password" if has_pw else "Set password", icon=":material/key:"):
            if has_pw and not db.check_password(user, current):
                st.error("The current password is wrong.")
            elif len(new_pw) < 4:
                st.error("The new password needs at least 4 characters.")
            elif new_pw != again:
                st.error("The two new passwords are different.")
            else:
                db.set_password(user["id"], new_pw)
                st.success("Password saved — you'll need it next time you sign in.", icon=":material/check_circle:")
