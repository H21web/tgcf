"""``tgcf-web`` entrypoint: launch the Streamlit UI (no shell)."""

import os
import subprocess
import sys
from pathlib import Path

from tgcf.config import CONFIG

PACKAGE_DIR = Path(__file__).resolve().parent


def main():
    path = PACKAGE_DIR / "0_👋_Hello.py"
    env = dict(os.environ)
    env["STREAMLIT_THEME_BASE"] = CONFIG.theme
    env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    env["STREAMLIT_SERVER_HEADLESS"] = "true"
    try:
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", str(path)],
            env=env,
            check=False,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
