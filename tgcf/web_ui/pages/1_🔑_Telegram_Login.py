import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import streamlit as st

from tgcf.config import CONFIG, read_config, write_config
from tgcf.web_ui.password import check_password
from tgcf.web_ui.utils import set_page_config_once, hide_st, switch_theme

CONFIG = read_config()

set_page_config_once(st, "Telegram Login", "🔑")
hide_st(st)
switch_theme(st,CONFIG)
if check_password(st):
    api_id_text = st.text_input(
        "API ID", value=str(CONFIG.login.API_ID or ""), type="password"
    ).strip()
    try:
        CONFIG.login.API_ID = int(api_id_text) if api_id_text else 0
    except ValueError:
        st.error("API ID must be a number.")
        CONFIG.login.API_ID = 0
    CONFIG.login.API_HASH = st.text_input(
        "API HASH", value=CONFIG.login.API_HASH, type="password"
    )
    st.write("You can get api id and api hash from https://my.telegram.org.")

    user_type = st.radio(
        "Choose account type", ["Bot", "User"], index=CONFIG.login.user_type
    )
    if user_type == "Bot":
        CONFIG.login.user_type = 0
        CONFIG.login.BOT_TOKEN = st.text_input(
            "Enter bot token", value=CONFIG.login.BOT_TOKEN, type="password"
        )
    else:
        CONFIG.login.user_type = 1
        CONFIG.login.SESSION_STRING = st.text_input(
            "Enter session string", value=CONFIG.login.SESSION_STRING, type="password"
        )
        with st.expander("How to get session string ?"):
            st.markdown(
                """

            Link to repl: https://replit.com/@aahnik/tg-login?v=1

            _Click on the above link and enter api id, api hash, and phone no to generate session string._

            **Note from developer:**

            Due some issues logging in with a user account using a phone no is not supported in this web interface.

            I have built a command-line program named tg-login (https://github.com/aahnik/tg-login) that can generate the session string for you.

            You can run tg-login on your computer, or securely in this repl. tg-login is open source, and you can also inspect the bash script running in the repl.

            What is a session string ?
            https://docs.telethon.dev/en/stable/concepts/sessions.html#string-sessions

            """
            )

    if st.button("Save"):
        write_config(CONFIG)
        st.success("Saved.")
