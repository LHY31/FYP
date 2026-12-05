import time

import streamlit as st

from core import db
from core.ui import colors, esc, html, icon, is_dark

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

MAX_TRIES, WAIT_S = 5, 30


def _locked() -> int:
    """Seconds left before another sign-in try is allowed (after 5 failed tries in this session)."""
    until = st.session_state.get("login_wait_until")
    left = int((until - time.time()) + 0.999) if until else 0
    return max(left, 0)


def _failed(msg: str):
    st.session_state["login_fails"] = st.session_state.get("login_fails", 0) + 1
    if st.session_state["login_fails"] >= MAX_TRIES:
        st.session_state["login_fails"] = 0
        st.session_state["login_wait_until"] = time.time() + WAIT_S
        msg += f" Too many tries — wait {WAIT_S} seconds before trying again."
    st.error(msg)


def _enter(user: dict, new: bool = False):
    st.session_state.pop("login_fails", None)
    st.session_state.pop("set_pw_for", None)
    st.session_state["user_id"] = user["id"]
    if new:
        st.session_state["go_onboarding"] = True
    st.rerun()


with right.container(border=True):
    pending = st.session_state.get("set_pw_for")          # old account without a password: set one first
    if pending:
        old = db.get_user(pending)
        html("<div style='font-weight:700;font-size:1.2rem;margin-top:4px'>Set a password to secure your account</div>"
             f"<div class='stm-muted' style='margin-bottom:6px'>The account <b>{esc(old['username'])}</b> has no "
             "password yet. Choose one now — you will need it next time you sign in.</div>")
        with st.form("set_pw", border=False):
            pw = st.text_input("New password", type="password", help=f"At least {db.MIN_PASSWORD} characters.")
            again = st.text_input("Confirm password", type="password")
            go = st.form_submit_button("Save and continue", icon=":material/lock:", type="primary", width="stretch")
        if st.button("Back to sign in", type="tertiary", icon=":material/arrow_back:"):
            st.session_state.pop("set_pw_for", None)
            st.rerun()
        if go:
            if len(pw) < db.MIN_PASSWORD:
                st.error(f"The password needs at least {db.MIN_PASSWORD} characters.")
            elif pw != again:
                st.error("The two passwords are different.")
            else:
                db.set_password(old["id"], pw)
                st.session_state["flash"] = "Password saved — your account is secured."
                _enter(db.get_user(old["id"]))
        st.stop()

    sign_in, create = st.tabs(["Sign in", "Create account"])
    with sign_in:
        with st.form("login", border=False):
            username = st.text_input("Username", placeholder="e.g. hongyu", key="li_user")
            password = st.text_input("Password", type="password", key="li_pw")
            go = st.form_submit_button("Sign in", icon=":material/arrow_forward:", type="primary", width="stretch")
        st.caption("New here? Open the **Create account** tab.")
        if go:
            wait = _locked()
            if wait:
                st.error(f"Too many failed tries — wait {wait} seconds before trying again.")
            elif not username.strip() or not password:
                st.error("Enter your username and password.")
            else:
                user = db.get_user_by_name(username)
                if user is None:
                    _failed("No account with this username. Create one in the Create account tab.")
                elif not user.get("password_hash"):
                    st.session_state["set_pw_for"] = user["id"]
                    st.rerun()
                elif not db.check_password(user, password):
                    _failed("Wrong password.")
                else:
                    _enter(user)

    with create:
        with st.form("register", border=False):
            new_name = st.text_input("Username", placeholder="e.g. hongyu", key="rg_user",
                                     help="3–30 characters: a–z, 0–9, dots, dashes, underscores. "
                                          "Your group leader adds you to a group with this username.")
            name_slot = st.empty()
            new_pw = st.text_input("Password", type="password", key="rg_pw",
                                   help=f"At least {db.MIN_PASSWORD} characters.")
            new_again = st.text_input("Confirm password", type="password", key="rg_pw2")
            made = st.form_submit_button("Create account", icon=":material/person_add:", type="primary",
                                         width="stretch")
        if made:
            problem = db.username_problem(new_name)
            if problem:
                name_slot.error(problem)
            elif db.username_taken(new_name):
                name_slot.error("This username is taken — try another.")
            elif len(new_pw) < db.MIN_PASSWORD:
                st.error(f"The password needs at least {db.MIN_PASSWORD} characters.")
            elif new_pw != new_again:
                st.error("The two passwords are different.")
            else:
                try:
                    _enter(db.register_user(new_name, new_pw), new=True)
                except db.UsernameTaken:                       # someone registered it a moment ago
                    name_slot.error("This username is taken — try another.")
                except ValueError as e:
                    st.error(str(e))
