import json

import streamlit as st

from core import db
from core.risk import QUESTIONS, load_model, predict_student_risk
from core.ui import RISK_COLORS, current_user

user = current_user()
_, meta = load_model()
saved = json.loads(user["profile_json"]) if user.get("profile_json") else {}

st.title("🧭 My Profile")
st.write("Answer honestly — there are no right answers. The model uses these 15 study habits to predict how likely "
         "you are to fall behind on deadlines. It takes about 1 minute.")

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
    submitted = st.form_submit_button("Save and predict my risk", type="primary", use_container_width=True)

if submitted:
    result = predict_student_risk(answers)
    db.save_profile(user["id"], answers, result["risk_level"], result["probabilities"],
                    daily_hours=float(answers["study_hours_per_day"]))
    st.session_state["last_prediction"] = result
    st.rerun()

result = st.session_state.get("last_prediction") or (predict_student_risk(saved) if saved else None)
if result:
    st.divider()
    level = result["risk_level"]
    c = RISK_COLORS[level]
    st.markdown(f"### Your predicted deadline risk: <span style='color:{c}'>{level}</span>", unsafe_allow_html=True)
    p = result["probabilities"]
    m1, m2, m3 = st.columns(3)
    m1.metric("High risk", f"{p['High']:.0%}")
    m2.metric("Medium risk", f"{p['Medium']:.0%}")
    m3.metric("Low risk", f"{p['Low']:.0%}")

    f1, f2 = st.columns(2, gap="large")
    with f1:
        st.markdown("**What increases your risk**")
        for name, _ in result["factors"]["raise"] or [("Nothing stands out", 0)]:
            st.markdown(f"🔺 {name.capitalize()}")
    with f2:
        st.markdown("**What protects you**")
        for name, _ in result["factors"]["lower"] or [("Nothing stands out", 0)]:
            st.markdown(f"🟢 {name.capitalize()}")
    st.caption("How this works: a Logistic Regression model trained on 3,000 student profiles (test accuracy "
               f"{meta['test_metrics']['Accuracy']:.0%}). It is a planning aid, not a diagnosis. Your risk is combined "
               "with each assignment's workload and time left to rank your tasks.")
