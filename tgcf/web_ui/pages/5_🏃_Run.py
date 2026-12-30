import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import streamlit as st

from tgcf.config import read_config, write_config
from tgcf.process_manager import (
    get_running_pid,
    is_configured,
    maybe_autostart,
    start_process,
    stop_process,
    tail_logs,
)
from tgcf.web_ui.password import check_password, password_configured
from tgcf.web_ui.utils import child_env, hide_st, set_page_config_once, switch_theme

CONFIG = read_config()

set_page_config_once(st, "Run", "🏃")
hide_st(st)
switch_theme(st, CONFIG)

if password_configured():
    maybe_autostart(CONFIG, write_config, extra_env=child_env())

if check_password(st):
    with st.expander("Configure Run", expanded=True):
        CONFIG.show_forwarded_from = st.checkbox(
            "Show 'Forwarded from' (plugin text changes like mediainfo/caption "
            "cannot apply in this mode)",
            value=CONFIG.show_forwarded_from,
        )
        CONFIG.autostart = st.checkbox(
            "Autostart / resume forwarding when the app wakes / page loads",
            value=CONFIG.autostart,
            help="Recommended on Streamlit Cloud: after the app sleeps, "
            "opening it again restarts forwarding automatically.",
        )
        mode = st.radio("Choose mode", ["live", "past"], index=CONFIG.mode)
        if mode == "past":
            CONFIG.mode = 1
            st.warning(
                "Only a user account can be used in past mode. If the app "
                "sleeps while past forwarding is running, opening the app "
                "again resumes it from the saved offset."
            )
            CONFIG.past.delay = st.slider(
                "Delay in seconds", 0, 100, value=CONFIG.past.delay
            )
        else:
            CONFIG.mode = 0
            CONFIG.live.delete_sync = st.checkbox(
                "Sync when a message is deleted", value=CONFIG.live.delete_sync
            )
            CONFIG.live.sequential_updates = st.checkbox(
                "Enforce sequential updates (slower, strict order)",
                value=CONFIG.live.sequential_updates,
            )
        if st.button("Save"):
            write_config(CONFIG)
            st.success("Saved.")

    running_pid = get_running_pid(CONFIG)
    if running_pid:
        CONFIG.pid = running_pid
        st.success(f"🟢 Forwarding is running (PID {running_pid}).")
        st.warning("Stop and re-run tgcf to apply config changes immediately "
                   "(reconnects also pick up new config automatically).")
        if st.button("Stop", type="primary"):
            # Manual stop also turns autostart off, otherwise the next
            # page load would immediately restart forwarding.
            CONFIG.autostart = False
            ok, message = stop_process(CONFIG)
            write_config(CONFIG)
            st.info(f"Stopped ({message}). Autostart turned off; "
                    "press Run or re-enable autostart to resume.")
            st.rerun()
    else:
        if CONFIG.pid:
            # Process died (e.g. Streamlit slept). Keep was_running so
            # autostart can resume past mode from the saved offset.
            CONFIG.pid = 0
            write_config(CONFIG)
        st.info("⚪ Forwarding is not running.")
        if not is_configured(CONFIG):
            st.warning(
                "Login or connections are not configured yet. Set them up in "
                "Telegram Login and Connections first."
            )
        if st.button("Run", type="primary"):
            CONFIG.autostart = True
            write_config(CONFIG)
            pid, message = start_process(CONFIG, mode, extra_env=child_env())
            write_config(CONFIG)
            if pid:
                st.success(f"Started (PID {pid}).")
            else:
                st.error(f"Could not start: {message}")
            st.rerun()

    if CONFIG.last_status:
        st.info(f"Last status (saved): {CONFIG.last_status}")
    saved_offsets = [
        f"{f.con_name or f.source}: offset {f.offset}"
        for f in CONFIG.forwards if f.use_this
    ]
    if saved_offsets:
        st.write("Saved offsets — " + " · ".join(saved_offsets))

    st.subheader("Logs")
    lines = st.slider("Lines of logs to show", min_value=50, max_value=1000,
                      value=200, step=50)
    logs = tail_logs(lines=lines)
    if logs:
        st.code(logs)
        st.download_button("Download logs", data=logs, file_name="tgcf_logs.txt")
    else:
        st.write("No local logs (they are lost when the app sleeps). "
                     "Use Last status / saved offsets above.")
    if st.button("Refresh logs"):
        st.rerun()
