"""Small security helpers shared by the web UI (kept Streamlit-free for tests)."""

import hmac
from typing import Any

_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "token",
    "session",
    "api_hash",
    "apihash",
    "secret",
    "mongo_con_str",
    "connection_string",
)

REDACTED = "***REDACTED***"


def is_password_configured(password: str) -> bool:
    """A password must be set explicitly; the old default ``tgcf`` is rejected."""
    return bool(password) and password != "tgcf"


def verify_password(candidate: str, expected: str) -> bool:
    if not is_password_configured(expected) or not candidate:
        return False
    return hmac.compare_digest(candidate, expected)


def _is_secret_key(key: Any) -> bool:
    lowered = str(key).lower()
    return any(part in lowered for part in _SECRET_KEY_PARTS)


def redact_secrets(data: Any) -> Any:
    """Return a deep copy of ``data`` with secret-looking values redacted."""
    if isinstance(data, dict):
        return {
            key: (REDACTED if _is_secret_key(key) and value else redact_secrets(value))
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redact_secrets(item) for item in data]
    return data
