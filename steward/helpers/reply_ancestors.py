"""Follow explicit replies in a group where the bot participates."""

import asyncio
import logging

from telethon.utils import get_peer_id

from steward.helpers.chat_history import HISTORY_ERRORS, in_topic
from steward.helpers.tg_update_helpers import history_text, local_reply

logger = logging.getLogger(__name__)

_MAX_ANCESTORS = 8
_TEXT_PER_MESSAGE = 1_600
_TEXT_BUDGET = 6_000


def _parent_id(record, chat_id):
    reply = record.reply_to
    peer = getattr(reply, "reply_to_peer_id", None)
    if peer is not None and get_peer_id(peer) != chat_id:
        return None
    mid = getattr(reply, "reply_to_msg_id", None)
    if getattr(reply, "forum_topic", False) and mid == getattr(reply, "reply_to_top_id", None):
        return None
    return mid


async def reply_ancestors(client, message) -> list[tuple[str, str]]:
    if (getattr(message, "guest_query_id", None) or message.chat.type not in ("group", "supergroup")
            or message.has_protected_content or not callable(getattr(client, "get_messages", None))):
        return []
    direct = local_reply(message)
    if not direct or direct.has_protected_content:
        return []

    chat_id = message.chat.id
    mid = direct.id
    seen = {message.id}
    chain = []
    remaining = _TEXT_BUDGET
    try:
        async with asyncio.timeout(2):
            # Telegram supplies the direct reply's content but omits its own parent.
            for _ in range(_MAX_ANCESTORS + 1):
                if not mid or mid in seen or (message.is_topic_message and mid == message.message_thread_id) or remaining <= 0:
                    break
                seen.add(mid)
                record = await client.get_messages(chat_id, ids=mid)
                if (not record or record.id != mid or record.chat_id != chat_id or not in_topic(message, record)
                        or getattr(record, "noforwards", False) or getattr(getattr(record, "media", None), "spoiler", False)):
                    break
                if mid != direct.id and (body := history_text(record).strip()):
                    body = body[:min(remaining, _TEXT_PER_MESSAGE)]
                    chain.append(("user", f"Предыдущая реплика в цепочке ответа:\n{body}"))
                    remaining -= len(body)
                mid = _parent_id(record, chat_id)
    except (*HISTORY_ERRORS, TypeError, ConnectionError) as error:
        logger.info("Reply chain stopped (%s)", type(error).__name__)
    return chain[::-1]
