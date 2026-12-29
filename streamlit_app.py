"""Streamlit Community Cloud entrypoint.

Deploy settings: main file ``streamlit_app.py``, Python 3.12.
Secrets: PASSWORD (required), MONGO_CON_STR (recommended, so config
survives app sleep/restart). See DEPLOY.md.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st

st.set_page_config(page_title="tgcf", page_icon="👋")

_WEB_UI = Path(__file__).resolve().parent / "tgcf" / "web_ui"

pages = [
    st.Page(str(_WEB_UI / "0_👋_Hello.py"), title="Hello", icon="👋", default=True),
    st.Page(str(_WEB_UI / "pages" / "1_🔑_Telegram_Login.py"),
            title="Telegram Login", icon="🔑"),
    st.Page(str(_WEB_UI / "pages" / "2_⭐_Admins.py"), title="Admins", icon="⭐"),
    st.Page(str(_WEB_UI / "pages" / "3_🔗_Connections.py"),
            title="Connections", icon="🔗"),
    st.Page(str(_WEB_UI / "pages" / "4_🔌_Plugins.py"), title="Plugins", icon="🔌"),
    st.Page(str(_WEB_UI / "pages" / "5_🏃_Run.py"), title="Run", icon="🏃"),
    st.Page(str(_WEB_UI / "pages" / "6_🔬_Advanced.py"),
            title="Advanced", icon="🔬"),
]

st.navigation(pages).run()
