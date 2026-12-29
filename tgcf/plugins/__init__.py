"""Subpackage of tgcf: plugins.

Contains all the first-party tgcf plugins.
"""

import inspect
import logging
import os
import shutil
import tempfile
from importlib import import_module
from typing import Any, Dict, Optional

from telethon.tl.custom.message import Message

from tgcf import config as config_module
from tgcf.plugin_models import ASYNC_PLUGIN_IDS, FileType
from tgcf.utils import cleanup


class TgcfMessage:
    def __init__(self, message: Message) -> None:
        self.message = message
        self.text = message.text or ""
        self.raw_text = message.raw_text or ""
        self.sender_id = message.sender_id
        self.file_type = self.guess_file_type()
        self.new_file: Optional[str] = None
        self.cleanup = False
        self.reply_to = None
        self.client = message.client
        self.file: Optional[str] = None
        self._temp_dir: Optional[str] = None

    async def get_file(self) -> str:
        """Download the file into a private temp dir and return its path."""
        if self.file_type == FileType.NOFILE:
            raise FileNotFoundError("No file exists in this message.")
        if self.file and os.path.exists(self.file):
            return self.file
        self._temp_dir = tempfile.mkdtemp(prefix="tgcf-")
        downloaded = await self.message.download_media(self._temp_dir)
        if not downloaded:
            raise FileNotFoundError("Telegram returned no file to download.")
        self.file = downloaded
        return self.file

    def guess_file_type(self) -> FileType:
        for file_type in FileType:
            if file_type == FileType.NOFILE:
                return file_type
            try:
                if getattr(self.message, file_type.value, None):
                    return file_type
            except Exception:
                continue
        return FileType.NOFILE

    def clear(self) -> None:
        if self.new_file and self.cleanup:
            cleanup(self.new_file)
            self.new_file = None
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None
            self.file = None


class TgcfPlugin:
    id_ = "plugin"

    def __init__(self, data: Dict[str, Any]) -> None:
        self.data = data

    async def __ainit__(self) -> None:
        """Asynchronous initialization here."""

    def modify(self, tm: TgcfMessage) -> TgcfMessage:
        """Modify the message here."""
        return tm


def load_plugins() -> Dict[str, TgcfPlugin]:
    """Load the plugins enabled in config. A broken plugin is skipped,
    never fatal."""
    loaded: Dict[str, TgcfPlugin] = {}
    for plugin_id, plugin_config in config_module.CONFIG.plugins:
        if not plugin_config.check:
            continue
        try:
            plugin_module = import_module("tgcf.plugins." + plugin_id)
        except Exception as err:
            logging.error(f"Could not load plugin {plugin_id}: {err}")
            continue
        plugin_class = getattr(plugin_module, f"Tgcf{plugin_id.title()}", None)
        if plugin_class is None or not (
            inspect.isclass(plugin_class) and issubclass(plugin_class, TgcfPlugin)
        ):
            logging.error(f"Plugin {plugin_id} has no valid plugin class.")
            continue
        try:
            plugin = plugin_class(plugin_config)
        except Exception as err:
            logging.error(f"Could not initialise plugin {plugin_id}: {err}")
            continue
        if plugin.id_ != plugin_id:
            logging.error(f"Plugin id for {plugin_id} does not match expected id.")
            continue
        logging.info(f"Loaded plugin {plugin_id}")
        loaded[plugin.id_] = plugin
    return loaded


plugins: Dict[str, TgcfPlugin] = {}
_async_loaded = False
_loaded = False


def reload_plugins() -> Dict[str, TgcfPlugin]:
    """(Re)load plugins from the current config. Called on every
    (re)connect so config changes apply without a manual restart."""
    global plugins, _async_loaded, _loaded
    plugins = load_plugins()
    _async_loaded = False
    _loaded = True
    return plugins


async def load_async_plugins() -> None:
    """Load async plugins defined in plugin_models (once per reload)."""
    global _async_loaded
    if _async_loaded:
        return
    if not _loaded:
        reload_plugins()
    for plugin_id in ASYNC_PLUGIN_IDS:
        if plugin_id in plugins:
            await plugins[plugin_id].__ainit__()
            logging.info(f"Plugin {plugin_id} asynchronously loaded")
    _async_loaded = True


async def apply_plugins(message: Message) -> Optional[TgcfMessage]:
    """Apply all loaded plugins. A failing plugin is skipped; only a
    plugin returning None (e.g. filter) drops the message."""
    if not _loaded:
        reload_plugins()
    tm = TgcfMessage(message)
    for plugin_id, plugin in plugins.items():
        try:
            if inspect.iscoroutinefunction(plugin.modify):
                new_tm = await plugin.modify(tm)
            else:
                new_tm = plugin.modify(tm)
        except Exception as err:
            logging.error(f"Failed to apply plugin {plugin_id}: {err}")
            continue
        if new_tm is None:
            tm.clear()
            return None
        tm = new_tm
    return tm
