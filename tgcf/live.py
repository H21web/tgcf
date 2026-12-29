"""The module responsible for operating tgcf in live mode.

``start_sync`` is a supervisor: if Telegram disconnects or the client
crashes, it reconnects with exponential backoff instead of exiting.
That (plus web-UI autostart after Streamlit sleep) is what keeps
forwarding alive for days instead of stopping silently.
"""

import asyncio
import logging
import time
from typing import Optional, Union

from telethon import TelegramClient, events, functions, types
from telethon import errors as telethon_errors
from telethon.tl.custom.message import Message

from tgcf import config, const
from tgcf import plugins as plugins_module
from tgcf import storage as st
from tgcf.bot import get_events
from tgcf.config import get_SESSION
from tgcf.plugins import apply_plugins, load_async_plugins
from tgcf.utils import clean_session_files, send_message

FloodWaitError = telethon_errors.FloodWaitError

_FATAL_ERROR_NAMES = (
    "AccessTokenInvalidError",
    "ApiIdInvalidError",
    "ApiIdPublishedFloodError",
    "AuthKeyUnregisteredError",
    "BotMethodInvalidError",
    "PhoneNumberInvalidError",
    "SessionPasswordNeededError",
    "UserDeactivatedBanError",
    "UserDeactivatedError",
)
FATAL_ERRORS = tuple(
    getattr(telethon_errors, name)
    for name in _FATAL_ERROR_NAMES
    if hasattr(telethon_errors, name)
)

_MIN_BACKOFF = 5.0
_MAX_BACKOFF = 300.0


async def _send_with_floodwait(dest, tm):
    """Send to one destination; wait out a short FloodWait once."""
    try:
        return await send_message(dest, tm)
    except FloodWaitError as err:
        if err.seconds > 120:
            logging.warning(
                f"FloodWait {err.seconds}s for dest {dest}, skipping this message"
            )
            raise
        logging.info(f"FloodWait {err.seconds}s for dest {dest}, waiting")
        await asyncio.sleep(err.seconds + 1)
        return await send_message(dest, tm)


async def new_message_handler(event: Union[Message, events.NewMessage]) -> None:
    """Process new incoming messages. One failing destination must not
    block the others, and a handler error must not kill forwarding."""
    try:
        chat_id = event.chat_id
        if chat_id not in config.from_to:
            return
        logging.info(f"New message received in {chat_id}")
        message = event.message
        event_uid = st.EventUid(event)

        while len(st.stored) >= const.KEEP_LAST_MANY and st.stored:
            st.stored.pop(next(iter(st.stored)))

        tm = await apply_plugins(message)
        if not tm:
            return
        try:
            reply_uid = None
            if event.is_reply and event.reply_to_msg_id:
                reply_uid = st.EventUid(st.DummyEvent(chat_id, event.reply_to_msg_id))
            st.stored[event_uid] = {}
            for dest in config.from_to.get(chat_id, []):
                tm.reply_to = None
                if reply_uid is not None and reply_uid in st.stored:
                    tm.reply_to = st.stored[reply_uid].get(dest)
                try:
                    forwarded = await _send_with_floodwait(dest, tm)
                except Exception as err:
                    logging.error(f"Could not forward to {dest}: {err}")
                    continue
                st.stored[event_uid][dest] = forwarded
        finally:
            tm.clear()
    except Exception as err:
        logging.exception(f"new_message_handler failed: {err}")


async def edited_message_handler(event) -> None:
    """Handle message edits."""
    try:
        chat_id = event.chat_id
        if chat_id not in config.from_to:
            return
        logging.info(f"Message edited in {chat_id}")
        message = event.message
        event_uid = st.EventUid(event)
        tm = await apply_plugins(message)
        if not tm:
            return
        try:
            forwarded_msgs = st.stored.get(event_uid)
            if forwarded_msgs:
                for dest, msg in list(forwarded_msgs.items()):
                    if msg is None or not hasattr(msg, "edit"):
                        continue
                    try:
                        if config.CONFIG.live.delete_on_edit == message.text:
                            await msg.delete()
                        else:
                            await msg.edit(tm.text)
                    except Exception as err:
                        logging.error(f"Could not sync edit to {dest}: {err}")
                if config.CONFIG.live.delete_on_edit == message.text:
                    try:
                        await message.delete()
                    except Exception:
                        pass
                return
            for dest in config.from_to.get(chat_id, []):
                try:
                    await _send_with_floodwait(dest, tm)
                except Exception as err:
                    logging.error(f"Could not forward edit to {dest}: {err}")
        finally:
            tm.clear()
    except Exception as err:
        logging.exception(f"edited_message_handler failed: {err}")


async def deleted_message_handler(event):
    """Handle message deletes."""
    try:
        chat_id = event.chat_id
        if chat_id is None or chat_id not in config.from_to:
            return
        logging.info(f"Message deleted in {chat_id}")
        forwarded_msgs = st.stored.get(st.EventUid(event))
        if not forwarded_msgs:
            return
        for dest, msg in list(forwarded_msgs.items()):
            if msg is None or not hasattr(msg, "delete"):
                continue
            try:
                await msg.delete()
            except Exception as err:
                logging.error(f"Could not sync delete to {dest}: {err}")
    except Exception as err:
        logging.exception(f"deleted_message_handler failed: {err}")


def _event_handlers():
    handlers = {
        "new": (new_message_handler, events.NewMessage()),
        "edited": (edited_message_handler, events.MessageEdited()),
    }
    if config.CONFIG.live.delete_sync:
        handlers["deleted"] = (deleted_message_handler, events.MessageDeleted())
    handlers.update(get_events())
    return handlers


async def _heartbeat() -> None:
    """Periodic liveness log so worker hosts/logs show tgcf is alive."""
    while True:
        await asyncio.sleep(600)
        logging.info(
            f"tgcf heartbeat: alive, {len(config.from_to)} source(s) forwarding"
        )


async def _run_once() -> None:
    """One connection attempt. Raises on disconnect/failure so the
    supervisor can reconnect with a fresh client and handlers."""
    config.refresh_config()
    plugins_module.reload_plugins()
    await load_async_plugins()

    login = config.CONFIG.login
    if not login.API_ID or not login.API_HASH:
        raise RuntimeError("API ID / API HASH not set. Configure them in the web UI.")
    session = get_SESSION()
    client = TelegramClient(
        session,
        login.API_ID,
        login.API_HASH,
        sequential_updates=config.CONFIG.live.sequential_updates,
        auto_reconnect=True,
        connection_retries=5,
        retry_delay=2,
        request_retries=3,
        flood_sleep_threshold=60,
    )
    try:
        if login.user_type == 0:
            if not login.BOT_TOKEN:
                raise RuntimeError(
                    "Bot token not found, but login type is set to bot."
                )
            await client.start(bot_token=login.BOT_TOKEN)
        else:
            await client.start()
        config.is_bot = await client.is_bot()
        logging.info(f"config.is_bot={config.is_bot}")
        await config.load_admins(client)
        for key, (handler, event) in _event_handlers().items():
            client.add_event_handler(handler, event)
            logging.info(f"Added event handler for {key}")
        if config.is_bot and const.REGISTER_COMMANDS:
            try:
                await client(
                    functions.bots.SetBotCommandsRequest(
                        scope=types.BotCommandScopeDefault(),
                        lang_code="en",
                        commands=[
                            types.BotCommand(command=key, description=value)
                            for key, value in const.COMMANDS.items()
                        ],
                    )
                )
            except Exception as err:
                logging.warning(f"Could not register bot commands: {err}")
        config.from_to = await config.load_from_to(client, config.CONFIG.forwards)
        if not config.from_to:
            logging.warning(
                "No usable forwards configured. Add a connection in the web UI; "
                "tgcf will keep retrying and pick it up on reconnect."
            )
        logging.info("tgcf live forwarding is running")
        heartbeat = asyncio.create_task(_heartbeat())
        try:
            await client.run_until_disconnected()
        finally:
            heartbeat.cancel()
        logging.warning("Telegram client disconnected")
    finally:
        try:
            if client.is_connected():
                await client.disconnect()
        except Exception:
            pass


async def start_sync() -> None:
    """Start tgcf live sync, reconnecting forever with backoff."""
    clean_session_files()
    backoff = _MIN_BACKOFF
    while True:
        started = time.monotonic()
        try:
            await _run_once()
        except asyncio.CancelledError:
            logging.info("tgcf live sync cancelled")
            raise
        except FATAL_ERRORS as err:
            logging.error(
                f"Fatal Telegram login error, not retrying: {err}. "
                "Fix the login details in the web UI and run again."
            )
            return
        except RuntimeError as err:
            # Configuration problems (missing token/session/API keys):
            # retry slowly so fixing config in the UI recovers without
            # a manual restart, but don't hammer Telegram.
            logging.error(f"tgcf cannot start yet: {err}")
            backoff = max(backoff, 60.0)
        except FloodWaitError as err:
            logging.warning(f"FloodWait {err.seconds}s before reconnecting")
            backoff = max(backoff, min(float(err.seconds) + 1, 900.0))
        except Exception as err:
            logging.exception(f"tgcf live sync crashed, will reconnect: {err}")
        if time.monotonic() - started > 60:
            backoff = _MIN_BACKOFF
        logging.info(f"Reconnecting in {backoff:.0f}s")
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, _MAX_BACKOFF)
