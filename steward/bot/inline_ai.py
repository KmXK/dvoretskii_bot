"""Deliver answers to a selected inline question or a guest mention."""

import asyncio
import logging
from dataclasses import dataclass
from uuid import uuid4

from pyrate_limiter import BucketFullException
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InlineQueryResultArticle, InputTextMessageContent
from telegram.constants import MessageLimit
from telegram.error import BadRequest, TelegramError

from steward.helpers.ai_usage import scope as usage_scope
from steward.bot import inline_agent
from steward.bot.inline_download import _safe_answer, guest_download
from steward.features._special.ai_router import check_ai_limit
from steward.features.gif import GifResult
from steward.framework import text
from steward.framework.markdown import rich_markdown
from steward.helpers.ai import make_text_query
from steward.helpers.analytics_chart import ChartReport
from steward.helpers.tg_update_helpers import split_long_message
from steward.metrics import ContextMetrics

logger = logging.getLogger(__name__)
_PREFIX = "inline:ai|"


@dataclass
class _Question:
    owner: int | str
    question: str
    metrics: ContextMetrics
    busy: bool = False
    answer: str = ""
    inline_id: str | None = None
    pages: list[str] | None = None


_pending: dict[str, _Question] = {}


def _remember(key, item):
    if len(_pending) >= 500:
        _pending.pop(next(iter(_pending)))
    _pending[key] = item
    asyncio.get_running_loop().call_later(300, _pending.pop, key, None)


async def offer_question(query, metrics):
    question = query.query.strip()
    if not question or query.offset:
        await _safe_answer(query, [], cache_time=0)
        return

    key = _PREFIX + uuid4().hex
    result = InlineQueryResultArticle(
        id=key,
        title="Спросить GPT",
        description="Текст, поиск, рисунки и GIF. Для разбора вложения отправь упоминание обычным сообщением.",
        input_message_content=InputTextMessageContent(f"💬 {question}\n\nГотовлю ответ…", disable_web_page_preview=True),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Получить ответ", callback_data=key)]]),
    )
    _remember(key, _Question(query.from_user.id, question, metrics))
    answered = False
    try:
        answered = await _safe_answer(query, [result], cache_time=0)
    finally:
        if not answered:
            _pending.pop(key, None)


async def _ask(item, bot, client, *, message=None):
    try:
        if message is None:
            check_ai_limit(item.owner)
        ctx = inline_agent.PublicRequest(bot, item.owner, message, item.metrics)
        async with asyncio.timeout(300):
            answer = await inline_agent.answer(ctx, item.question, make_text_query)
        if isinstance(answer, (bytes, GifResult, ChartReport)):
            from steward.bot.inline_media import edit_inline_media

            caption = "" if message else item.question
            if isinstance(answer, ChartReport):
                caption, answer = answer.text, answer.png
            try:
                await edit_inline_media(client, item.inline_id, answer, caption)
                return "", "media"
            except Exception as error:
                logger.warning("Cannot deliver generated media (%s)", type(error).__name__)
                return "Не удалось отправить медиа. Попробуй ещё раз или напиши мне в личку.", "media_error"
        if not answer or not answer.strip():
            raise ValueError("Empty inline answer")
        return answer.strip(), "sent"
    except BucketFullException:
        return "Слишком много запросов. Попробуй через минуту.", "limited"
    except TimeoutError:
        return "Не успел обработать запрос. Попробуй чуть позже.", "timeout"
    except Exception as error:
        logger.warning("Inline AI request failed (%s)", type(error).__name__)
        return "Не удалось получить ответ. Попробуй задать вопрос ещё раз.", "error"


async def _edit_answer(bot, key, item, page=0):
    question, answer = item.question, item.answer
    prefix = f"{question}\n\n" if question else ""
    limit = MessageLimit.MAX_TEXT_LENGTH - len(prefix)
    rich = None if item.pages else rich_markdown(answer, force=len(answer) > limit)
    if rich:
        try:
            await bot.do_api_request("editMessageText", api_kwargs={
                "inline_message_id": item.inline_id,
                "rich_message": {"markdown": f"<p>{text.bold(question)}</p>\n\n{rich}" if question else rich},
            })
            return
        except BadRequest:
            logger.info("Inline rich answer rejected, falling back (%d chars)", len(answer))
            item.metrics.inc("bot_ai_reply_fallback_total", {"format": "inline_rich"})

    # Inline queries expose only an editable message ID, never a chat for follow-up sends.
    markup = None
    if len(answer) > limit:
        item.pages = item.pages or [part for part in split_long_message(answer, limit) if part.strip()]
        answer = item.pages[page]
        buttons = [
            InlineKeyboardButton(f"{label} · {index + 1}/{len(item.pages)}", callback_data=f"{key}|page:{index}")
            for label, index in (("‹ Назад", page - 1), ("Далее ›", page + 1)) if 0 <= index < len(item.pages)
        ]
        markup = InlineKeyboardMarkup([buttons]) if buttons else None
    try:
        await bot.edit_message_text(
            inline_message_id=item.inline_id, reply_markup=markup,
            text=text.join(text.bold(question), text.markdown(answer), sep="\n\n") if question else text.markdown(answer),
            parse_mode="HTML", disable_web_page_preview=True,
        )
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return
        await bot.edit_message_text(
            inline_message_id=item.inline_id, reply_markup=markup,
            text=prefix + answer, disable_web_page_preview=True,
        )


async def answer_guest(bot, message, question, inline_id, metrics, *, client=None):
    from steward.bot.guest import guest_owner

    if await guest_download(bot, inline_id, question, message, metrics):
        return
    item = _Question(guest_owner(message), question, metrics, inline_id=inline_id)
    with usage_scope("guest", item.owner, "guest"):
        item.answer, outcome = await _ask(item, bot, client, message=message)
    metrics.inc("bot_ai_guest_answer_total", {"outcome": outcome})
    logger.info("Guest AI outcome=%s", outcome)
    if item.answer:
        item.question = ""
        key = _PREFIX + uuid4().hex
        await _edit_answer(bot, key, item)
        if item.pages:
            _remember(key, item)


async def _deliver(key, inline_id, bot, client):
    item = _pending.get(key)
    if not item or item.busy or not inline_id or item.pages:
        return
    item.busy = True
    item.inline_id = inline_id
    outcome = "retry"
    try:
        if not item.answer:
            with usage_scope("inline", item.owner, "inline"):
                item.answer, outcome = await _ask(item, bot, client)
        if item.answer:
            await _edit_answer(bot, key, item)
        if not item.pages:
            _pending.pop(key, None)
    except TelegramError as error:
        item.pages = None
        outcome = "edit_failed"
        logger.warning("Inline AI edit failed (%s)", type(error).__name__)
    finally:
        item.busy = False
        item.metrics.inc("bot_ai_inline_total", {"outcome": outcome})
        logger.info("Inline AI outcome=%s", outcome)


async def handle_chosen_question(chosen, bot, *, client=None):
    item = _pending.get(chosen.result_id)
    if not item:
        return False
    if chosen.from_user.id == item.owner:
        await _deliver(chosen.result_id, chosen.inline_message_id, bot, client)
    return True


async def handle_question_button(callback, bot, *, client=None):
    key = callback.data
    if not isinstance(key, str) or not key.startswith(_PREFIX):
        return False
    key, _, page = key.partition("|page:")
    item = _pending.get(key)
    if not item or not callback.inline_message_id:
        await callback.answer("Запрос устарел. Задай вопрос ещё раз.")
    elif callback.from_user.id != item.owner:
        await callback.answer("Запустить ответ может только автор вопроса.")
    elif item.busy:
        await callback.answer("Уже готовлю ответ…")
    elif item.pages:
        if (callback.inline_message_id != item.inline_id or not page.isdecimal()
                or int(page) >= len(item.pages)):
            await callback.answer("Страница недоступна.")
        else:
            await callback.answer()
            await _edit_answer(bot, key, item, int(page))
    else:
        try:
            await callback.answer("Готовлю ответ…")
        except TelegramError:
            logger.info("Inline AI button acknowledgement failed")
        await _deliver(key, callback.inline_message_id, bot, client)
    return True
