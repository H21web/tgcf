import os
import sys
from pathlib import Path
from typing import Dict, List

# Make `import tgcf` work when Streamlit runs a page file directly from a
# source checkout (repo root is three levels up from tgcf/web_ui/).
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from streamlit.components.v1 import html  # noqa: E402

from tgcf.config import MONGO_CON_STR, PASSWORD, write_config  # noqa: E402

PACKAGE_DIR = Path(__file__).resolve().parent


def child_env() -> Dict[str, str]:
    """Secrets the forwarding subprocess needs (it cannot read st.secrets).
    Values are passed via environment only, never printed."""
    env = {}
    if PASSWORD:
        env["PASSWORD"] = PASSWORD
    if MONGO_CON_STR:
        env["MONGO_CON_STR"] = MONGO_CON_STR
    return env


def set_page_config_once(st, title: str, icon: str) -> None:
    """st.set_page_config that also works under st.navigation, where the
    entrypoint already set it."""
    try:
        st.set_page_config(page_title=title, page_icon=icon)
    except Exception:
        pass


def get_list(string: str):
    return [line.strip() for line in string.splitlines() if line.strip()]


def get_string(my_list: List):
    return "".join(f"{item}\n" for item in my_list)


def dict_to_list(dictionary: Dict):
    return [f"{key}: {val}" for key, val in dictionary.items()]


def list_to_dict(my_list: List):
    result = {}
    for item in my_list:
        key, val = item.split(":", 1)
        result[key.strip()] = val.strip()
    return result


def apply_theme(st, CONFIG, hidden_container):
    """Apply theme using browser's local storage"""
    if st.session_state.theme == "☀️":
        theme = "Light"
        CONFIG.theme = "light"
    else:
        theme = "Dark"
        CONFIG.theme = "dark"
    write_config(CONFIG)
    script = (
        "<script>localStorage.setItem('stActiveTheme-/-v1', "
        f"'{{\"name\":\"{theme}\"}}');"
    )
    pages_dir = PACKAGE_DIR / "pages"
    if pages_dir.is_dir():
        for page in sorted(os.listdir(pages_dir)):
            script += (
                f"localStorage.setItem('stActiveTheme-/{page[4:-3]}-v1', "
                f"'{{\"name\":\"{theme}\"}}');"
            )
    script += "parent.location.reload()</script>"
    with hidden_container:  # prevents the layout from shifting
        html(script, height=0, width=0)


def switch_theme(st, CONFIG):
    """Display the option to change theme (Light/Dark)"""
    with st.sidebar:
        leftpad, content, rightpad = st.columns([0.27, 0.46, 0.27])
        with content:
            st.radio(
                "Theme:",
                ["☀️", "🌒"],
                horizontal=True,
                label_visibility="collapsed",
                index=1 if CONFIG.theme == "dark" else 0,
                on_change=apply_theme,
                key="theme",
                args=[st, CONFIG, leftpad],
            )


def hide_st(st):
    if os.getenv("DEV"):
        return
    hide_streamlit_style = """
            <style>
            #MainMenu {visibility: hidden;}
            footer {visibility: hidden;}
            </style>
            """
    st.markdown(hide_streamlit_style, unsafe_allow_html=True)
