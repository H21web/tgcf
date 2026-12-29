"""Sender plugin: send forwarded messages from a different account."""

import logging

from telethon import TelegramClient

from tgcf import config as config_module
from tgcf.config import get_SESSION
from tgcf.plugins import TgcfMessage, TgcfPlugin


class TgcfSender(TgcfPlugin):
    id_ = "sender"

    def __init__(self, data) -> None:
        self.data = data
        self.sender = None

    async def __ainit__(self) -> None:
        sender = TelegramClient(
            get_SESSION(self.data, "tgcf_sender"),
            config_module.CONFIG.login.API_ID,
            config_module.CONFIG.login.API_HASH,
            auto_reconnect=True,
        )
        if self.data.user_type == 0:
            if not self.data.BOT_TOKEN:
                raise RuntimeError(
                    "[Sender] Bot token not found, but login type is set to bot."
                )
            await sender.start(bot_token=self.data.BOT_TOKEN)
        else:
            await sender.start()
        self.sender = sender
        logging.info("[Sender] sender account connected")

    async def modify(self, tm: TgcfMessage) -> TgcfMessage:
        if self.sender is None:
            return tm
        tm.client = self.sender
        if tm.file_type.value != "nofile":
            tm.new_file = await tm.get_file()
            tm.cleanup = True
        return tm
