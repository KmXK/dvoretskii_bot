"""Answer a Telegram inline question only after the sender publishes it."""

import asyncio
import logging
from dataclasses import dataclass
from uuid import uuid4

from pyrate_limiter import BucketFullException
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InlineQueryResultArticle, InputTextMessageContent
from telegram.constants import MessageLimit
from telegram.error import BadRequest, TelegramError

from steward.bot.inline_download import _safe_answer
from steward.features._special.ai_router import check_ai_limit
from steward.framework import text
from steward.helpers.ai import Model, make_text_query
from steward.metrics import ContextMetrics

logger = logging.getLogger(__name__)
_PREFIX = "inline:ai|"
_PROMPT = (
    "Ты Дворецкий. Ответь на вопрос для отправки в Telegram. Видишь только сам вопрос. "
    "Не повторяй его, он уже будет над ответом. Уложись в 3500 символов."
)


@dataclass
class _Question:
    owner: int
    question: str
    metrics: ContextMetrics
    busy: bool = False
    answer: str = ""


_pending: dict[str, _Question] = {}


async def offer_question(query, metrics):
    question = query.query.strip()
    if not question or query.offset:
        await _safe_answer(query, [], cache_time=0)
        return

    key = _PREFIX + uuid4().hex
    result = InlineQueryResultArticle(
        id=key,
        title="Спросить GPT",
        description=f"В чат отправятся вопрос и ответ · {question[:100]}",
        input_message_content=InputTextMessageContent(f"💬 {question}\n\nГотовлю ответ…", disable_web_page_preview=True),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Получить ответ", callback_data=key)]]),
    )
    if len(_pending) >= 500:
        _pending.pop(next(iter(_pending)))
    _pending[key] = _Question(query.from_user.id, question, metrics)
    answered = False
    try:
        answered = await _safe_answer(query, [result], cache_time=0)
    finally:
        if answered:
            asyncio.get_running_loop().call_later(300, _pending.pop, key, None)
        else:
            _pending.pop(key, None)


async def _ask(item):
    try:
        check_ai_limit(item.owner)
        async with asyncio.timeout(90):
            answer = await make_text_query(
                item.owner, Model.SMART, [("user", item.question)], _PROMPT, prefer_gpt=True,
            )
        if not answer or not answer.strip():
            raise ValueError("Empty inline answer")
        return answer.strip(), "sent"
    except BucketFullException:
        return "Слишком много запросов. Попробуй через минуту.", "limited"
    except Exception as error:
        logger.warning("Inline AI request failed (%s)", type(error).__name__)
        return "Не удалось получить ответ. Попробуй задать вопрос ещё раз.", "error"


async def _deliver(key, inline_id, bot):
    item = _pending.get(key)
    if not item or item.busy or not inline_id:
        return
    item.busy = True
    outcome = "retry"
    try:
        if not item.answer:
            item.answer, outcome = await _ask(item)
        limit = MessageLimit.MAX_TEXT_LENGTH - len(item.question) - 2
        answer = item.answer
        if len(answer) > limit:
            answer = answer[:limit - 1].rstrip() + "…"
        try:
            await bot.edit_message_text(
                inline_message_id=inline_id,
                text=text.join(text.bold(item.question), text.markdown(answer), sep="\n\n"),
                parse_mode="HTML", disable_web_page_preview=True,
            )
        except BadRequest:
            await bot.edit_message_text(
                inline_message_id=inline_id, text=f"{item.question}\n\n{answer}", disable_web_page_preview=True,
            )
        _pending.pop(key, None)
    except TelegramError as error:
        outcome = "edit_failed"
        logger.warning("Inline AI edit failed (%s)", type(error).__name__)
    finally:
        item.busy = False
        item.metrics.inc("bot_ai_inline_total", {"outcome": outcome})
        logger.info("Inline AI outcome=%s", outcome)


async def handle_chosen_question(chosen, bot):
    item = _pending.get(chosen.result_id)
    if not item:
        return False
    if chosen.from_user.id == item.owner:
        await _deliver(chosen.result_id, chosen.inline_message_id, bot)
    return True


async def handle_question_button(callback, bot):
    key = callback.data
    if not isinstance(key, str) or not key.startswith(_PREFIX):
        return False
    item = _pending.get(key)
    if not item or not callback.inline_message_id:
        await callback.answer("Запрос устарел. Задай вопрос ещё раз.")
    elif callback.from_user.id != item.owner:
        await callback.answer("Запустить ответ может только автор вопроса.")
    elif item.busy:
        await callback.answer("Уже готовлю ответ…")
    else:
        try:
            await callback.answer("Готовлю ответ…")
        except TelegramError:
            logger.info("Inline AI button acknowledgement failed")
        await _deliver(key, callback.inline_message_id, bot)
    return True
