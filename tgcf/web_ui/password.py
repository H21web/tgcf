"""Password gate for the web UI.

There is no default password anymore: until PASSWORD is set (env var or
Streamlit secret) the UI stays locked with setup instructions. Failed
attempts are rate-limited per session.
"""

import time

from tgcf.config import PASSWORD
from tgcf.security import is_password_configured, verify_password

_MAX_ATTEMPTS = 5
_LOCKOUT_SECONDS = 60


def password_configured() -> bool:
    return is_password_configured(PASSWORD)


def check_password(st) -> bool:
    """Returns True if the user had the correct password."""
    if not password_configured():
        st.error(
            "🔒 Web UI is locked: no PASSWORD is set.\n\n"
            "Set a strong password and restart/redeploy:\n"
            "- Streamlit Community Cloud: App settings → Secrets → "
            "`PASSWORD = \"your-long-password\"`\n"
            "- Local/Docker: put `PASSWORD=your-long-password` in `.env`\n\n"
            "The old default password no longer works."
        )
        return False

    if st.session_state.get("password_correct"):
        return True

    locked_until = st.session_state.get("password_locked_until", 0)
    remaining = locked_until - time.time()
    if remaining > 0:
        st.error(f"😕 Too many wrong attempts. Try again in {int(remaining) + 1}s.")
        return False

    def password_entered():
        if verify_password(st.session_state.get("password", ""), PASSWORD):
            st.session_state["password_correct"] = True
            st.session_state["password_attempts"] = 0
        else:
            st.session_state["password_correct"] = False
            attempts = st.session_state.get("password_attempts", 0) + 1
            st.session_state["password_attempts"] = attempts
            if attempts >= _MAX_ATTEMPTS:
                st.session_state["password_locked_until"] = (
                    time.time() + _LOCKOUT_SECONDS
                )
                st.session_state["password_attempts"] = 0
        st.session_state.pop("password", None)  # don't store password

    st.text_input(
        "Password", type="password", on_change=password_entered, key="password"
    )
    if st.session_state.get("password_correct") is False:
        st.error("😕 Password incorrect")
    return False
