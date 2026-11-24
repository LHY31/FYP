import re

import streamlit as st

from core import db
from core.ui import colors, html, icon, is_dark

c = colors()
# subtle light gradient behind the sign-in page only
gradient = ("linear-gradient(135deg, #1E1B4B 0%, #0F1115 45%, #0B2530 100%)" if is_dark()
            else "linear-gradient(135deg, #EEF2FF 0%, #F6F7F9 45%, #ECFEFF 100%)")
html(f"<style>[data-testid='stApp'] {{background: {gradient};}}"
     f"[data-testid='stHeader'] {{background: transparent;}}</style>")

FEATURES = [
    ("account_tree", "Auto breakdown",
     "Upload the brief — it is split into steps with hours and mini-deadlines."),
    ("monitoring", "Deadline risk",
     "A machine-learning model flags the assignments you are likely to fall behind on."),
    ("balance", "Workload balance",
     "Spots weeks with too much work and tells you what to start early."),
]

st.write("")
left, right = st.columns([1.15, 1], gap="large", vertical_alignment="center")
with left:
    html(f"<div style='display:flex;gap:10px;align-items:center;margin-bottom:22px'>"
         f"<span style='width:38px;height:38px;border-radius:10px;background:{c['primary']};display:inline-flex;"
         f"align-items:center;justify-content:center;color:#fff'>{icon('check', '#fff', '1.5rem')}</span>"
         f"<span style='font-weight:700;font-size:1.05rem'>Smart Task Manager</span></div>"
         f"<div style='font-size:2rem;font-weight:750;letter-spacing:-0.03em;line-height:1.15'>"
         f"Plan big assignments in minutes.</div>"
         f"<div class='stm-subtitle' style='font-size:1rem;margin:10px 0 26px'>See which ones are at risk, and "
         f"spread your workload before the deadlines pile up.</div>"
         + "".join(f"<div style='display:flex;gap:14px;align-items:flex-start;margin-bottom:18px'>"
                   f"<span style='min-width:38px;height:38px;border-radius:10px;background:{c['primary']}1a;"
                   f"display:inline-flex;align-items:center;justify-content:center'>"
                   f"{icon(ic, c['primary'], '1.3rem')}</span>"
                   f"<div><div style='font-weight:650'>{t}</div><div class='stm-muted' style='font-size:0.88rem'>"
                   f"{d}</div></div></div>" for ic, t, d in FEATURES))

with right.container(border=True):
    html("<div style='font-weight:700;font-size:1.2rem;margin-top:4px'>Sign in</div>"
         "<div class='stm-muted' style='margin-bottom:6px'>New here? Just pick a username to create your account.</div>")
    with st.form("login", border=False):
        username = st.text_input("Username", placeholder="e.g. hongyu")
        password = st.text_input("Password (optional)", type="password",
                                 help="New user: choose a password to protect your tasks, or leave it empty. "
                                      "Existing user: enter your password if you set one.")
        st.caption("Your username keeps your tasks separate. Set a password so nobody else can open them.")
        if st.form_submit_button("Continue", icon=":material/arrow_forward:", type="primary",
                                 width="stretch"):
            name = username.strip()
            if len(name) < 2:
                st.error("Please enter at least 2 characters.")
            elif password and len(password) < 4:
                st.error("The password needs at least 4 characters.")
            else:
                user = db.get_user_by_name(name)
                if user is None and not re.fullmatch(r"[a-z0-9._-]{2,30}", name.lower()):
                    st.error("Usernames can use letters, numbers, dots, dashes and underscores (2–30 characters).")
                    st.stop()
                if user is None:
                    user = db.create_user(name, password or None)
                elif user.get("password_hash"):
                    if not db.check_password(user, password):
                        st.error("Wrong password for this username.")
                        st.stop()
                elif password:
                    # An account without a password can't be given one from the sign-in form: otherwise anyone who
                    # knows the username could set a password and lock the real owner out. The owner sets it in
                    # My profile, after signing in.
                    st.session_state["flash"] = ("This account has no password yet, so the password you typed was "
                                                 "not saved. Set one in My profile → Password.")
                st.session_state["user_id"] = user["id"]
                st.rerun()
