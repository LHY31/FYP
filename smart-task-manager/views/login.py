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
        username = st.text_input("Username", placeholder="e.g. hongyu")
        password = st.text_input("Password (optional)", type="password",
                                 help="New user: choose a password to protect your tasks, or leave it empty. "
                                      "Existing user: enter your password if you set one.")
        st.caption("Your username keeps your tasks separate. Set a password so nobody else can open them.")
        if st.form_submit_button("Continue", type="primary", use_container_width=True):
            name = username.strip()
            if len(name) < 2:
                st.error("Please enter at least 2 characters.")
            elif password and len(password) < 4:
                st.error("The password needs at least 4 characters.")
            else:
                user = db.get_user_by_name(name)
                if user is None:
                    user = db.create_user(name, password or None)
                elif user.get("password_hash"):
                    if not db.check_password(user, password):
                        st.error("Wrong password for this username.")
                        st.stop()
                elif password:                       # old account without a password -> protect it now
                    db.set_password(user["id"], password)
                    st.session_state["flash"] = "Password set — you'll need it next time you sign in."
                st.session_state["user_id"] = user["id"]
                st.rerun()
