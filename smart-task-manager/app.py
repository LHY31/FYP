"""Smart Task Manager — entry point.  Run with:  streamlit run app.py"""
import streamlit as st

from core import db
from core.ui import RISK_COLORS, current_user

st.set_page_config(page_title="Smart Task Manager", page_icon="✅", layout="wide")
db.init_db()

st.markdown("""
<style>
.block-container {padding-top: 2rem; max-width: 1200px;}
div[data-testid="stMetric"] {background: var(--secondary-background-color); padding: 14px 16px; border-radius: 12px;}
</style>
""", unsafe_allow_html=True)

user = current_user()

if user is None:
    pg = st.navigation([st.Page("views/login.py", title="Sign in", icon="👋")], position="hidden")
else:
    pages = {
        "Overview": [st.Page("views/dashboard.py", title="Dashboard", icon="📊", default=True)],
        "Plan": [st.Page("views/new_assignment.py", title="New Assignment", icon="➕"),
                 st.Page("views/my_tasks.py", title="My Tasks", icon="✅"),
                 st.Page("views/workload.py", title="Workload Balancer", icon="⚖️"),
                 st.Page("views/history.py", title="History", icon="📚")],
        "Me": [st.Page("views/onboarding.py", title="My Profile", icon="🧭")],
    }
    pg = st.navigation(pages)
    with st.sidebar:
        st.markdown(f"**Signed in as:** {user['username']}")
        if user.get("risk_level"):
            c = RISK_COLORS[user["risk_level"]]
            st.markdown(f"Student risk: <b style='color:{c}'>{user['risk_level']}</b>", unsafe_allow_html=True)
        if st.button("Sign out", use_container_width=True):
            st.session_state.clear()
            st.rerun()

pg.run()
