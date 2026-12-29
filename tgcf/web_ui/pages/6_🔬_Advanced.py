import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import json

import streamlit as st

from tgcf.config import read_config, write_config
from tgcf.security import redact_secrets
from tgcf.utils import platform_info
from tgcf.web_ui.password import check_password
from tgcf.web_ui.utils import hide_st, set_page_config_once, switch_theme

CONFIG = read_config()

set_page_config_once(st, "Advanced", "🔬")
hide_st(st)
switch_theme(st, CONFIG)

if check_password(st):
    st.warning("This page is for developers and advanced users.")
    if st.checkbox("I agree"):
        with st.expander("Version & Platform"):
            st.code(platform_info())

        with st.expander("Configuration (secrets redacted)"):
            # Works for both file and Mongo config; tokens/session strings
            # are never displayed or downloadable from here.
            data = redact_secrets(CONFIG.model_dump(mode="json"))
            dumped = json.dumps(data, indent=3)
            st.download_button(
                "Download config json (redacted)",
                data=dumped,
                file_name="tgcf.config.redacted.json",
            )
            st.json(data)

        with st.expander("Special Options for Live Mode"):
            CONFIG.live.delete_on_edit = st.text_input(
                "Delete a message when source edited to",
                value=CONFIG.live.delete_on_edit or "",
            )
            st.write(
                "When you edit a message in the source to this exact text, "
                "it will be deleted in both source and destinations."
            )
            if st.checkbox("Customize Bot Messages"):
                st.info(
                    "For userbots, commands start with `.` instead of `/`, "
                    "like `.start` and not `/start`"
                )
                CONFIG.bot_messages.start = st.text_area(
                    "Bot's reply to /start command",
                    value=CONFIG.bot_messages.start,
                )
                CONFIG.bot_messages.bot_help = st.text_area(
                    "Bot's reply to /help command",
                    value=CONFIG.bot_messages.bot_help,
                )
            if st.button("Save"):
                write_config(CONFIG)
                st.success("Saved.")
