"""Package tgcf.

The ultimate tool to automate custom telegram message forwarding.
https://github.com/aahnik/tgcf
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version(__package__)
except PackageNotFoundError:  # running from a source checkout (Streamlit)
    __version__ = "1.2.0"
