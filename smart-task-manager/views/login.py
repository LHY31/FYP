import streamlit as st

from core import db

left, mid, right = st.columns([1, 2, 1])
with mid:
    st.title("✅ Smart Task Manager")
    st.markdown("##### Plan big assignments in minutes, see which ones are at risk, and spread your workload.")
    st.write("")
    c1, c2, c3 = st.columns(3)
    c1.markdown("**🧩 Auto breakdown**  \nDescribe an assignment and AI splits it into steps with mini-deadlines.")
    c2.markdown("**🎯 Deadline risk**  \nA machine-learning model flags the tasks you're likely to fall behind on.")
    c3.markdown("**⚖️ Workload balance**  \nSpots weeks with too many deadlines and tells you what to start early.")
    st.write("")
    with st.form("login"):
        username = st.text_input("Enter a username to continue", placeholder="e.g. hongyu")
        st.caption("No password needed. Your username keeps your tasks separate from other users.")
        if st.form_submit_button("Continue", type="primary", use_container_width=True):
            if len(username.strip()) < 2:
                st.error("Please enter at least 2 characters.")
            else:
                user = db.get_or_create_user(username)
                st.session_state["user_id"] = user["id"]
                st.rerun()
