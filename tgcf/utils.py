"""Utility functions to smoothen your life."""

import logging
import os
import platform
import re
import sys
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from telethon.client import TelegramClient
from telethon.hints import EntityLike
from telethon.tl.custom.message import Message

from tgcf import __version__
from tgcf import config as config_module
from tgcf.plugin_models import STYLE_CODES

if TYPE_CHECKING:
    from tgcf.plugins import TgcfMessage

_MAX_REGEX_PATTERN = 500
_MAX_REGEX_TEXT = 100_000


def platform_info():
    nl = "\n"
    return (
        f"Running tgcf {__version__}"
        f"\nPython {sys.version.replace(nl, '')}"
        f"\nOS {os.name}"
        f"\nPlatform {platform.system()} {platform.release()}"
        f"\n{platform.architecture()} {platform.processor()}"
    )


async def send_message(recipient: EntityLike, tm: "TgcfMessage") -> Message:
    """Forward or send a copy, depending on config.

    Note: with "show forwarded from" on, Telegram forwards the original
    message, so plugin text changes (caption/mediainfo/...) cannot apply.
    """
    client: TelegramClient = tm.client
    if config_module.CONFIG.show_forwarded_from:
        return await client.forward_messages(recipient, tm.message)
    if tm.new_file:
        return await client.send_file(
            recipient, tm.new_file, caption=tm.text, reply_to=tm.reply_to
        )
    tm.message.text = tm.text
    return await client.send_message(recipient, tm.message, reply_to=tm.reply_to)


def cleanup(*files: Optional[str]) -> None:
    """Delete the file names passed as args."""
    for file in files:
        if not file:
            continue
        try:
            os.remove(file)
        except OSError:
            logging.debug(f"File {file} does not exist, so can't delete it.")


def stamp(file: str, user: str) -> str:
    """Stamp the filename with the datetime, and user info."""
    now = str(datetime.now())
    outf = safe_name(f"{user} {now} {file}")
    try:
        os.rename(file, outf)
        return outf
    except OSError as err:
        logging.warning(f"Stamping file name failed for {file} to {outf}: {err}")
        return file


def safe_name(string: str) -> str:
    """Return a safe file name."""
    return re.sub(pattern=r"[-!@#$%^&*()\s]", repl="_", string=string)


def _compile(pattern: str):
    if len(pattern) > _MAX_REGEX_PATTERN:
        logging.warning("Regex pattern too long, ignoring it.")
        return None
    try:
        return re.compile(pattern)
    except re.error as err:
        logging.warning(f"Invalid regex {pattern!r}: {err}")
        return None


def match(pattern: str, string: str, regex: bool) -> bool:
    string = string or ""
    if regex:
        compiled = _compile(pattern)
        if compiled is None:
            return False
        return bool(compiled.search(string[:_MAX_REGEX_TEXT]))
    return pattern in string


def replace(pattern: str, new: str, string: str, regex: bool) -> str:
    if not string:
        return string
    if regex:
        compiled = _compile(pattern)
        if compiled is None:
            return string
        text = string[:_MAX_REGEX_TEXT]
        rest = string[_MAX_REGEX_TEXT:]
        if new in STYLE_CODES:
            style = STYLE_CODES[new]
            return compiled.sub(lambda m: f"{style}{m.group(0)}{style}", text) + rest
        try:
            return compiled.sub(new, text) + rest
        except re.error as err:
            logging.warning(f"Invalid replacement {new!r}: {err}")
            return string
    return string.replace(pattern, new)


def clean_session_files():
    """Remove only tgcf's own stale session journals (locks left by a
    crashed process). The session files themselves are kept so restarts
    do not need a fresh login."""
    for name in ("tgcf_bot", "tgcf_sender"):
        for suffix in (".session-journal",):
            try:
                os.remove(name + suffix)
            except OSError:
                pass
