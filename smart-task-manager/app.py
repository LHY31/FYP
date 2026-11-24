"""Smart Task Manager — entry point.  Run with:  streamlit run app.py"""
from pathlib import Path

import streamlit as st

from core import db
from core.ui import esc, MODULE_PALETTE, colors, current_user, is_dark, mode, risk_color

ASSETS = Path(__file__).parent / "assets"
st.set_page_config(page_title="Smart Task Manager", page_icon=str(ASSETS / "icon.svg"), layout="wide")
db.init_db()


# ---------------- all custom CSS lives here (kept small) ----------------
def inject_css():
    c = colors()
    dark = is_dark()
    tints = "\n".join(                          # module-tinted step cards: st.container(key="mod{i}-...")
        f'[class*="st-key-mod{i}-"] {{background:{(d if dark else l)}1a !important; border-radius:10px; '
        f'padding:6px 8px 2px; border:1px solid {(d if dark else l)}26;}}'
        for i, (l, d) in enumerate(MODULE_PALETTE))
    accents = "\n".join(                        # risk accent on My Tasks cards: st.container(key="acc-High-...")
        f'[class*="st-key-acc-{lvl}-"] {{border-left:4px solid {risk_color(lvl)} !important;}}'
        for lvl in ("High", "Medium", "Low", "Done"))
    st.markdown(f"""
<style>
.block-container {{padding-top: 3.4rem; padding-bottom: 3rem; max-width: 1180px;}}
h1, h2, h3, h4 {{letter-spacing: -0.015em;}}
/* cards = st.container(border=True): white surface, soft border, rounded */
/* in Streamlit 1.67 a bordered st.container is the stVerticalBlock directly under a stLayoutWrapper */
[data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"]:not(.st-key-nadetails) {{
    background: {c['card']}; border-color: {c['border']} !important; border-radius: 14px;}}
[data-testid="stForm"] {{background: {c['card']}; border-color: {c['border']} !important; border-radius: 14px;}}
[data-testid="stMetric"] {{padding: 2px 2px;}}
[data-testid="stMetricLabel"] p {{font-size: 0.8rem; color: {c['muted']}; font-weight: 500;}}
.stm-title {{font-size: 1.6rem; font-weight: 700; letter-spacing: -0.02em; margin: 0; padding: 0;}}
.stm-subtitle {{color: {c['muted']}; font-size: 0.92rem; margin-top: 2px;}}
.stm-kicker {{color: {c['muted']}; font-size: 0.78rem; font-weight: 500; margin-bottom: 2px;}}
.stm-muted {{color: {c['muted']}; font-size: 0.82rem;}}
.stm-section {{display:flex; justify-content:space-between; align-items:center; font-weight:650;
              font-size:1.02rem; margin: 2px 0 6px;}}
.stm-phase {{display:flex; justify-content:space-between; align-items:baseline; margin:14px 0 4px;
             font-size:0.72rem; font-weight:700; letter-spacing:.05em; text-transform:uppercase; color:{c['primary']};
             border-bottom:1px solid {c['border']}; padding-bottom:3px;}}
.stm-phase .stm-muted {{text-transform:none; letter-spacing:0; font-weight:500;}}
[class*="st-key-split_"] button {{min-height:0; height:28px; padding:0 6px;}}
.stm-chip {{display:inline-block; padding:1px 8px; border-radius:999px; font-weight:600; line-height:1.55;
           white-space:nowrap; vertical-align:middle;}}
.stm-icon {{font-family:'Material Symbols Rounded'; font-weight:normal; font-style:normal; line-height:1;
           vertical-align:-0.18em; display:inline-block; -webkit-font-smoothing:antialiased;}}
.stm-row {{display:flex; justify-content:space-between; align-items:flex-start; gap:10px;
          padding:9px 0; border-top:1px solid {c['border']};}}
.stm-row:first-of-type {{border-top:none;}}
.stm-why {{background:{c['subtle']}; border-radius:8px; padding:7px 10px; font-size:0.8rem; color:{c['muted']};}}
{tints}
{accents}
[class*="st-key-day-today-"] {{border: 1.5px solid {c['primary']} !important;}}
[class*="st-key-day-"] {{min-height: 160px; padding: 10px 7px !important; gap: 8px;}}
[class*="st-key-mod"] {{padding: 6px 7px 2px !important; gap: 3px;}}
[class*="st-key-mod"] label {{gap: 5px;}}
/* Streamlit gives HTML-only markdown a -16px bottom margin; inside the week strip that overlaps the checkbox */
[class*="st-key-mod"] [data-testid="stMarkdownContainer"],
[class*="st-key-day-"] [data-testid="stMarkdownContainer"] {{margin-bottom: 0 !important;}}
[class*="st-key-mod"] label p {{font-size: 0.78rem; line-height: 1.3; word-break: normal; overflow-wrap: break-word; hyphens: manual;}}
.stm-dayhead {{display:flex; justify-content:space-between; align-items:baseline; font-size:0.66rem;
              font-weight:700; letter-spacing:.04em; color:{c['muted']};}}
.stm-ellipsis {{white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}}
.stm-step {{width:26px; height:26px; border-radius:50%; border:1.5px solid {c['border']}; display:inline-flex;
           align-items:center; justify-content:center; font-size:0.78rem; font-weight:700; color:{c['muted']};}}
/* sidebar user block */
.stm-user {{display:flex; gap:10px; align-items:center; padding:6px 2px;}}
.stm-avatar {{width:34px; height:34px; border-radius:50%; background:{c['primary']}22; color:{c['primary']};
             display:flex; align-items:center; justify-content:center; font-weight:700; font-size:0.8rem;}}
@media (max-width: 640px) {{
  .block-container {{padding-left: 1rem; padding-right: 1rem; padding-top: 1.2rem;}}
  .stm-title {{font-size: 1.35rem;}}
  [class*="st-key-day-"] {{min-height: 0;}}
}}
</style>
""", unsafe_allow_html=True)


inject_css()
user = current_user()

if user is None:
    pg = st.navigation([st.Page("views/login.py", title="Sign in", icon=":material/login:")], position="hidden")
else:
    st.logo(str(ASSETS / f"logo_{mode()}.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
    pages = {
        "Plan": [st.Page("views/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
                 st.Page("views/new_assignment.py", title="New assignment", icon=":material/add_task:"),
                 st.Page("views/my_tasks.py", title="My tasks", icon=":material/checklist:"),
                 st.Page("views/workload.py", title="Workload", icon=":material/balance:"),
                 st.Page("views/history.py", title="History", icon=":material/history:")],
        "Me": [st.Page("views/onboarding.py", title="My profile", icon=":material/person:"),
               st.Page("views/feedback.py", title="Feedback", icon=":material/rate_review:")],
    }
    pg = st.navigation(pages)
    with st.sidebar:
        initials = "".join(p[0] for p in user["username"].replace("_", " ").split()[:2]).upper() or "?"
        risk = (f"<div style='color:{risk_color(user['risk_level'])};font-size:0.75rem;font-weight:600'>"
                f"{user['risk_level']} deadline risk</div>") if user.get("risk_level") else \
            f"<div style='color:{colors()['muted']};font-size:0.75rem'>Profile not filled in</div>"
        st.markdown(f"<div class='stm-user'><div class='stm-avatar'>{esc(initials[:2])}</div>"
                    f"<div><div style='font-weight:600;font-size:0.88rem'>{esc(user['username'])}</div>{risk}</div></div>",
                    unsafe_allow_html=True)
        if st.button("Sign out", icon=":material/logout:", type="tertiary"):
            st.session_state.clear()
            st.rerun()

pg.run()
