"""SUS usability questionnaire (FYP Objective 4) + results for the researcher."""
import pandas as pd
import plotly.express as px
import streamlit as st

from core import db
from core.sus import SCALE, STATEMENTS, grade, sus_score
from core.ui import esc, colors, current_user, page_header, show_chart

user = current_user()
page_header("Feedback", "Tell us how easy the Smart Task Manager was to use — 10 quick statements, "
                        "about 2 minutes.")


def admin_users() -> list[str]:
    try:
        admins = st.secrets.get("ADMIN_USERS", ["hongyu"])
    except Exception:                       # no secrets.toml at all
        admins = ["hongyu"]
    if isinstance(admins, str):
        admins = [admins]
    return [str(a).strip().lower() for a in admins]


# ---------------- thank-you after submitting ----------------
if done := st.session_state.pop("sus_done", None):
    st.success(f"Thank you for your feedback! Your SUS score is **{done:g} / 100** ({grade(done)}).",
               icon=":material/favorite:")
    st.balloons()

# ---------------- questionnaire ----------------
st.caption("Rate how much you agree with each statement, based on using the app just now. There are no right "
           "answers — your first reaction is best. System Usability Scale (Brooke, 1996): "
           "1 = Strongly disagree · 5 = Strongly agree.")

with st.form("sus"):
    answers = []
    for i, text in enumerate(STATEMENTS, start=1):
        answers.append(st.radio(f"**{i}.** {text}", list(SCALE), index=None, horizontal=True, key=f"sus_q{i}",
                                format_func=lambda v: f"{v} – {SCALE[v]}" if v in (1, 5) else str(v)))
    st.markdown("**About you** (optional)")
    c1, c2 = st.columns(2)
    programme = c1.text_input("Programme / course", placeholder="e.g. BSc Computer Science (Data Analytics)",
                              key="sus_programme")
    year = c2.selectbox("Year of study", key="sus_year", options=["", "Foundation", "Diploma", "Year 1", "Year 2", "Year 3", "Year 4",
                                          "Postgraduate", "Other"])
    comment = st.text_area("Any other comments or suggestions?", height=90, key="sus_comment")
    submitted = st.form_submit_button("Submit feedback", icon=":material/send:", type="primary",
                                      width="stretch")

if submitted:
    missing = [str(i) for i, a in enumerate(answers, start=1) if a is None]
    if missing:
        st.error(f"Please answer every statement — missing: {', '.join(missing)}.")
    else:
        score = sus_score(answers)
        db.save_sus(user["id"], answers, score, programme.strip(), year, comment.strip())
        for k in [k for k in st.session_state if k.startswith("sus_")]:     # empty form for the next tester
            del st.session_state[k]
        st.session_state["sus_done"] = score
        st.rerun()

# ---------------- results (researcher only) ----------------
if user["username"] not in admin_users():
    st.stop()
if not user.get("password_hash"):
    # the admin name is known (default 'hongyu'), so the results are only shown to a password-protected account
    st.info("You are an admin user, but your account has no password. Set one in **My profile → Password** to "
            "see the SUS results.", icon=":material/lock:")
    st.stop()

st.divider()
st.subheader(":material/analytics: SUS results")
st.caption("Only visible to the admin users listed in ADMIN_USERS (secrets.toml), with a password.")
if db.storage_is_temporary():
    st.warning("The data is stored in a SQLite file on a temporary disk, which is wiped when the app restarts or "
               "redeploys. Download the CSV below after each session, or set DATABASE_URL to a Postgres database "
               "(see README).", icon=":material/warning:")
rows = db.list_sus()
if not rows:
    st.info("No responses yet.")
    st.stop()

df = pd.DataFrame(rows)
scores = df["score"]
m1, m2, m3, m4, m5 = (col.container(border=True) for col in st.columns(5))
m1.metric("Responses", len(df), help=f"from {df['user_id'].nunique()} different user(s)")
m2.metric("Mean SUS", f"{scores.mean():.1f}")
m3.metric("Median", f"{scores.median():.1f}")
m4.metric("Min", f"{scores.min():g}")
m5.metric("Max", f"{scores.max():g}")
mean_grade = grade(scores.mean())
(st.success if scores.mean() >= 68 else st.warning)(
    f"Mean score **{scores.mean():.1f}** → **{mean_grade}**. A SUS score of 68 is the average across published "
    "studies; 80.3 or more is in the top 10% (Bangor et al., 2009; Sauro & Lewis, 2016).")

left, right = st.columns(2, gap="large")
with left:
    st.subheader("Score distribution")
    fig = px.histogram(df, x="score", nbins=10, range_x=[0, 100], labels={"score": "SUS score"},
                       color_discrete_sequence=[colors()["primary"]])
    fig.add_vline(x=68, line_dash="dash", line_color=colors()["muted"], annotation_text="average (68)")
    fig.add_vline(x=80.3, line_dash="dot", line_color=colors()["muted"], annotation_text="excellent (80.3)",
                  annotation_position="top left")
    fig.update_layout(yaxis_title="Responses", bargap=0.05)
    show_chart(fig, 320)
with right:
    st.subheader("Average per statement")
    items = pd.DataFrame({
        "#": range(1, 11),
        "Statement": STATEMENTS,
        "Tone": ["positive" if i % 2 == 1 else "negative" for i in range(1, 11)],
        "Average (1-5)": [round(df[f"q{i}"].mean(), 2) for i in range(1, 11)],
    })
    st.dataframe(items, hide_index=True, width="stretch", height=390,
                 column_config={"Average (1-5)": st.column_config.ProgressColumn(
                     "Average (1-5)", min_value=1, max_value=5, format="%.2f")})
    st.caption("Odd statements are positive (higher is better); even statements are negative (lower is better).")

if df["comment"].fillna("").str.strip().any():
    with st.expander("Comments", icon=":material/chat:"):
        for _, r in df[df["comment"].fillna("").str.strip() != ""].iterrows():
            st.markdown(f"- {esc(r['comment'])}  \n  <small>{esc(r['username'])} · {esc(r['programme'] or '-')} · "
                        f"{esc(r['year'] or '-')} · SUS {r['score']:g}</small>", unsafe_allow_html=True)

export = df[["id", "username", "created_at"] + [f"q{i}" for i in range(1, 11)]
            + ["score", "programme", "year", "comment"]]
st.download_button("Download CSV (all responses)", export.to_csv(index=False).encode("utf-8"),
                   file_name="sus_responses.csv", mime="text/csv", icon=":material/download:",
                   width="stretch")
