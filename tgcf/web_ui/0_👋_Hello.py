import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st

from tgcf.config import read_config, write_config
from tgcf.process_manager import get_running_pid, maybe_autostart
from tgcf.web_ui.password import check_password, password_configured
from tgcf.web_ui.utils import child_env, hide_st, set_page_config_once, switch_theme

CONFIG = read_config()

set_page_config_once(st, "Hello", "👋")
hide_st(st)
switch_theme(st, CONFIG)

# Wake-up autostart: Streamlit Cloud sleeps and kills the forwarding
# subprocess; when the app is opened again, restart forwarding here
# (before the password gate, so simply visiting the app revives it).
# Only when a real password is configured and autostart is enabled.
autostart_pid, autostart_msg = (None, "")
if password_configured():
    autostart_pid, autostart_msg = maybe_autostart(
        CONFIG, write_config, extra_env=child_env()
    )

if check_password(st):
    running_pid = get_running_pid(CONFIG)
    if running_pid:
        st.success(f"🟢 Forwarding is running (PID {running_pid}).")
    elif autostart_msg and autostart_msg not in ("already running",):
        st.info(
            f"Forwarding is not running ({autostart_msg}). "
            "Configure login + connections, then use the Run page."
        )
    st.write("# Welcome to tgcf 👋")
    st.markdown(
        """
        tgcf is the ultimate tool to automate custom telegram message forwarding.

        - Forward messages as "forwarded" or send a copy, from source to
          destination chats (group, channel, person or bot).
        - **Live mode** forwards new messages; **past mode** forwards history.
        - Plugins: filter, format, replace, caption, **mediainfo**,
          watermark, OCR.
        - With **autostart** on (Run page), live forwarding restarts by
          itself when this app wakes up or the connection drops.

        Setup: **Telegram Login → Connections → Plugins → Run**.
        Please press **Save** after changing any config.
        """
    )
    st.warning(
        "Streamlit Community Cloud sleeps after inactivity, which pauses "
        "forwarding until the app is opened again. Autostart revives it on "
        "wake; for true 24/7 forwarding run tgcf on an always-on host."
    )
