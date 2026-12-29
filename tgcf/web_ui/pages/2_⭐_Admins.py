import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import streamlit as st

from tgcf.config import CONFIG, read_config, write_config
from tgcf.web_ui.password import check_password
from tgcf.web_ui.utils import set_page_config_once, get_list, get_string, hide_st, switch_theme

CONFIG = read_config()

set_page_config_once(st, "Admins", "⭐")
hide_st(st)
switch_theme(st,CONFIG)
if check_password(st):

    CONFIG.admins = get_list(st.text_area("Admins", value=get_string(CONFIG.admins)))
    st.write("Add the usernames of admins. One in each line.")

    if st.button("Save"):
        write_config(CONFIG)
        st.success("Saved.")
