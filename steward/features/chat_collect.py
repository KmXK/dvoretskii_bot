import asyncio
import logging
from datetime import datetime, timezone

from steward.data.models.chat import Chat
from steward.data.models.user import User
from steward.delayed_action.assistant import AssistantTask
from steward.framework import Feature, FeatureContext, collection, on_init, on_message
from steward.helpers import history_index
from steward.helpers.avatars import has_cached_avatar, try_fetch_from_bot

logger = logging.getLogger(__name__)

_JUNK_CHAT_NAMES = (None, "", "Unknown", "@None")


def _chat_display_name(chat) -> str:
    if chat.type == "private":
        who = chat.first_name or (f"@{chat.username}" if chat.username else str(chat.id))
        return f"ЛС: {who}"
    return chat.title or (f"@{chat.username}" if chat.username else str(chat.id))


class ChatCollectFeature(Feature):
    """Обновляет участников, имена чатов, аватары и время последнего сообщения."""

    chats = collection("chats")
    users = collection("users")

    _chat_ids: set[int]
    _users_by_id: dict[int, User]
    _avatar_attempted: set[int]

    @on_init
    def _populate_cache(self):
        self._avatar_attempted = set()
        self._update_cache()

    def _update_cache(self):
        self._chat_ids = set(c.id for c in self.chats)
        self._users_by_id = {u.id: u for u in self.users}

    def _kick_avatar_fetch(self, user_id: int) -> None:
        if user_id in self._avatar_attempted:
            return
        self._avatar_attempted.add(user_id)
        if has_cached_avatar(user_id):
            return

        async def _do():
            try:
                await try_fetch_from_bot(self.bot, user_id)
            except Exception:
                logger.exception("avatar background fetch for %s failed", user_id)

        asyncio.create_task(_do())

    async def message_edited(self, context):
        await history_index.observe(context.repository, context.message)
        return False

    @on_message
    async def collect(self, ctx: FeatureContext) -> bool:
        if ctx.message is None:
            return False
        message = ctx.message
        chat_id = message.chat.id
        changed = False
        await history_index.observe(ctx.repository, message)
        for job in ctx.repository.db.delayed_actions:
            if isinstance(job, AssistantTask) and job.kind == "summary" and job.chat_id == chat_id:
                job.latest_id = max(job.latest_id, message.id)

        if chat_id not in self._chat_ids:
            existing_chat = next((c for c in self.chats if c.id == chat_id), None)
            if existing_chat is None or existing_chat.name in _JUNK_CHAT_NAMES:
                name = _chat_display_name(message.chat)
                if existing_chat is None:
                    self.chats.add(Chat(chat_id, name))
                else:
                    existing_chat.name = name
                changed = True

        from_user = message.from_user
        if from_user is not None:
            user_id = from_user.id
            username = from_user.username
            first_name = from_user.first_name
            is_bot = from_user.is_bot
            existing_user = self._users_by_id.get(user_id)
            if existing_user is None:
                self.users.add(
                    User(
                        user_id,
                        username,
                        [chat_id],
                        first_name=first_name,
                        is_bot=is_bot,
                    )
                )
                changed = True
            else:
                if existing_user.username != username:
                    existing_user.username = username
                    changed = True
                if first_name and existing_user.first_name != first_name:
                    existing_user.first_name = first_name
                    changed = True
                if existing_user.is_bot != is_bot:
                    existing_user.is_bot = is_bot
                    changed = True
                if not hasattr(existing_user, "chat_ids"):
                    existing_user.chat_ids = []
                if chat_id not in existing_user.chat_ids:
                    existing_user.chat_ids.append(chat_id)
                    changed = True

        self.repository.db.last_message_at[chat_id] = datetime.now(timezone.utc)

        if changed:
            await self.users.save()
            self._update_cache()
        if from_user is not None:
            self._kick_avatar_fetch(from_user.id)
        return False
