"""Allow ``python -m tgcf live`` (used by the web UI subprocess)."""

from tgcf.cli import app

if __name__ == "__main__":
    app()
