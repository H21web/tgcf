"""Start/stop/supervise the tgcf forwarding subprocess from the web UI.

Streamlit Community Cloud sleeps after inactivity and kills child
processes, so forwarding must (a) auto-start when the app wakes and
(b) never run twice. A lock file + PID verification guard against
duplicates across Streamlit reruns and sessions.
"""

import logging
import os
import signal
import subprocess
import sys
import time
from collections import deque
from contextlib import contextmanager
from typing import Dict, Iterator, Optional, Tuple

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

LOG_FILE = "logs.txt"
PID_FILE = ".tgcf.pid"
LOCK_FILE = ".tgcf.lock"
MAX_LOG_BYTES = 5 * 1024 * 1024


@contextmanager
def _lock() -> Iterator[None]:
    if fcntl is None:
        yield
        return
    fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def pid_is_tgcf(pid: int) -> bool:
    """True only if ``pid`` is alive *and* is a tgcf forwarding process.

    Never signal a PID just because it is stored in the config: after a
    restart that PID may belong to an unrelated process.
    """
    if not pid or pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    cmdline_path = f"/proc/{pid}/cmdline"
    if os.path.exists(cmdline_path):
        try:
            with open(cmdline_path, "rb") as file:
                parts = [
                    part.decode(errors="replace")
                    for part in file.read().split(b"\0")
                    if part
                ]
        except OSError:
            return False
        joined = " ".join(parts)
        return ("-m tgcf" in joined) or any(
            os.path.basename(part) in ("tgcf", "tgcf.exe") for part in parts
        )
    # No /proc (macOS/Windows): liveness is the best we can do.
    return True


def _read_pid_file() -> int:
    try:
        with open(PID_FILE, encoding="utf8") as file:
            return int(file.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def get_running_pid(config=None) -> Optional[int]:
    """Return the verified tgcf PID, cleaning up stale records."""
    candidates = [_read_pid_file()]
    if config is not None and getattr(config, "pid", 0):
        candidates.append(int(config.pid))
    for pid in candidates:
        if pid and pid_is_tgcf(pid):
            return pid
    if os.path.exists(PID_FILE):
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
    return None


def rotate_logs(path: str = LOG_FILE, max_bytes: int = MAX_LOG_BYTES) -> None:
    try:
        if os.path.getsize(path) > max_bytes:
            os.replace(path, path + ".1")
    except OSError:
        pass


def tail_logs(path: str = LOG_FILE, lines: int = 200) -> str:
    try:
        with open(path, encoding="utf8", errors="replace") as file:
            return "".join(deque(file, maxlen=max(1, lines)))
    except OSError:
        return ""


def is_configured(config) -> bool:
    """Login + at least one usable forward are set."""
    login = config.login
    if not login.API_ID or not login.API_HASH:
        return False
    if login.user_type == 0 and not login.BOT_TOKEN:
        return False
    if login.user_type == 1 and not login.SESSION_STRING:
        return False
    for forward in config.forwards:
        if not forward.use_this:
            continue
        source = forward.source
        if isinstance(source, int) or str(source).strip():
            if any(isinstance(d, int) or str(d).strip() for d in forward.dest):
                return True
    return False


def start_process(
    config, mode: str = "live", extra_env: Optional[Dict[str, str]] = None
) -> Tuple[Optional[int], str]:
    """Start forwarding if not already running. Returns (pid, message)."""
    with _lock():
        running = get_running_pid(config)
        if running:
            config.pid = running
            return running, "already running"
        rotate_logs()
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["TGCF_LOG_FILE"] = os.path.abspath(LOG_FILE)
        if extra_env:
            env.update({k: v for k, v in extra_env.items() if v})
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "tgcf", "--loud", mode],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as err:
            logging.error(f"Could not start tgcf: {err}")
            return None, f"could not start: {err}"
        try:
            with open(PID_FILE, "w", encoding="utf8") as file:
                file.write(str(process.pid))
        except OSError:
            pass
        config.pid = process.pid
        config.was_running = True
        return process.pid, "started"


def stop_process(config, grace_seconds: float = 5.0) -> Tuple[bool, str]:
    """SIGTERM the verified tgcf process group, SIGKILL after the grace."""
    with _lock():
        pid = get_running_pid(config)
        config.pid = 0
        config.was_running = False
        if not pid:
            return True, "not running"
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pgid = None
        own_pgid = os.getpgid(0) if hasattr(os, "getpgid") else None

        def _signal(sig):
            if pgid and pgid != own_pgid and hasattr(os, "killpg"):
                os.killpg(pgid, sig)
            else:
                os.kill(pid, sig)

        try:
            _signal(signal.SIGTERM)
        except OSError as err:
            return False, f"could not stop: {err}"
        deadline = time.monotonic() + grace_seconds
        while time.monotonic() < deadline:
            if not pid_is_tgcf(pid):
                break
            time.sleep(0.2)
        else:
            try:
                _signal(signal.SIGKILL)
            except OSError:
                pass
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
        return True, "stopped"


def maybe_autostart(
    config, write_config, extra_env: Optional[Dict[str, str]] = None
) -> Tuple[Optional[int], str]:
    """Ensure forwarding is running when the web UI loads/wakes.

    Live mode autostarts when enabled. Past mode resumes only if it was
    running when the app slept/was killed (was_running), continuing from
    the saved offset instead of re-forwarding history. A manual Stop or
    a completed past run clears was_running.
    """
    if not getattr(config, "autostart", True):
        return None, "autostart disabled"
    if config.mode == 1 and not getattr(config, "was_running", False):
        return None, "past mode was not running"
    if not is_configured(config):
        return None, "not configured yet"
    mode = "past" if config.mode == 1 else "live"
    pid, message = start_process(config, mode, extra_env=extra_env)
    if pid and message == "started":
        try:
            write_config(config)
        except Exception as err:
            logging.warning(f"Could not persist autostart state: {err}")
    return pid, message
