"""Telegram invitations published by game rooms in multiple chats."""
import asyncio
import logging
from weakref import WeakValueDictionary

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from steward.framework.text import Html, send_text
from steward.helpers.webapp import get_webapp_deep_link

logger = logging.getLogger(__name__)


class RoomInvitations:
    def __init__(self, bot, button_label: str):
        self.bot = bot
        self.button_label = button_label
        self._messages: dict[str, dict[int, int]] = {}
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def _markup(self):
        link = get_webapp_deep_link(self.bot)
        if link:
            return InlineKeyboardMarkup([[InlineKeyboardButton(self.button_label, url=link)]])
        return None

    async def send(self, room: str, chats, text: Html) -> int:
        async with self._locks.setdefault(room, asyncio.Lock()):
            messages = self._messages.setdefault(room, {})
            markup = self._markup()
            sent = 0
            for chat in dict.fromkeys(chats):
                if chat in messages:
                    continue
                try:
                    message = await send_text(self.bot, chat, text, reply_markup=markup)
                except Exception:
                    logger.warning("Failed to send room invitation to %s", chat, exc_info=True)
                    continue
                messages[chat] = message.message_id
                sent += 1
            if not messages:
                self._messages.pop(room)
            return sent

    async def update(self, room: str, text: Html) -> int:
        async with self._locks.setdefault(room, asyncio.Lock()):
            markup = self._markup()
            updated = 0
            for chat, message in self._messages.get(room, {}).items():
                try:
                    await self.bot.edit_message_text(chat_id=chat, message_id=message, text=text,
                                                     parse_mode="HTML", reply_markup=markup)
                    updated += 1
                except Exception:
                    logger.debug("Failed to update room invitation in %s", chat, exc_info=True)
            return updated

    async def delete(self, room: str) -> int:
        async with self._locks.setdefault(room, asyncio.Lock()):
            deleted = 0
            messages = self._messages.get(room, {})
            for chat, message in list(messages.items()):
                try:
                    await self.bot.delete_message(chat_id=chat, message_id=message)
                except Exception:
                    logger.debug("Failed to delete room invitation in %s", chat, exc_info=True)
                    continue
                del messages[chat]
                deleted += 1
            if not messages:
                self._messages.pop(room, None)
            return deleted
