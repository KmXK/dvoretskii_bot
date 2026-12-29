"""Receive a guest mention without passing its chat ID to regular chat handlers."""

import logging
from time import monotonic
from uuid import uuid4

from pyrate_limiter import BucketFullException
from telegram import InlineQueryResultArticle, InputTextMessageContent

from steward.features._special.ai_router import check_ai_limit
from steward.helpers.ai_address import strip_mention

logger = logging.getLogger(__name__)

_requests: dict[tuple[int, str], float] = {}


def _reserve(message):
    query_id = message.guest_query_id
    if not query_id:
        return False
    key = message.chat.id, query_id
    now = monotonic()
    while _requests and (len(_requests) >= 1000 or next(iter(_requests.values())) <= now):
        _requests.pop(next(iter(_requests)))
    if key in _requests:
        return False
    _requests[key] = now + 300
    return True


def guest_owner(message) -> int | str:
    if message.sender_chat:
        return f"chat:{message.sender_chat.id}"
    if message.from_user:
        return message.from_user.id
    return "guest:unknown"


async def handle_guest_message(bot, message, metrics, *, client=None) -> None:
    if not _reserve(message):
        return

    question = strip_mention(message.text or message.caption or "", bot.username)
    status, outcome = "Готовлю ответ…", None
    try:
        check_ai_limit(guest_owner(message))
    except BucketFullException:
        status, outcome = "Слишком много запросов. Попробуй через минуту.", "limited"
    else:
        if not question and not message.effective_attachment and not message.reply_to_message:
            status, outcome = "Напиши вопрос или ответь на сообщение, которое нужно разобрать.", "hint"

    result = InlineQueryResultArticle(
        id=uuid4().hex, title="Дворецкий",
        input_message_content=InputTextMessageContent(status, disable_web_page_preview=True),
    )
    try:
        sent = await bot.answer_guest_query(message.guest_query_id, result)
    except Exception as error:
        logger.warning("Guest acknowledgement failed (%s)", type(error).__name__)
        metrics.inc("bot_ai_guest_total", {"outcome": "ack_failed"})
        return

    if outcome:
        metrics.inc("bot_ai_guest_total", {"outcome": outcome})
        return
    try:
        from steward.bot.inline_ai import answer_guest

        await answer_guest(bot, message, question, sent.inline_message_id, metrics, client=client)
        metrics.inc("bot_ai_guest_total", {"outcome": "sent"})
    except Exception as error:
        logger.warning("Guest answer failed (%s)", type(error).__name__)
        metrics.inc("bot_ai_guest_total", {"outcome": "error"})
        try:
            await bot.edit_message_text(
                inline_message_id=sent.inline_message_id,
                text="Не удалось подготовить ответ. Попробуй ещё раз.",
                disable_web_page_preview=True,
            )
        except Exception as edit_error:
            logger.warning("Guest error reply failed (%s)", type(edit_error).__name__)
