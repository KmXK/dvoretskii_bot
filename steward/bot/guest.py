"""Receive a guest mention without passing its chat ID to regular chat handlers."""

import asyncio
import logging
import re
from os import environ
from time import monotonic
from uuid import uuid4

from pyrate_limiter import BucketFullException
from telegram import InlineQueryResultArticle, InputTextMessageContent
from telegram.error import BadRequest

from steward.features._special.ai_router import check_ai_limit
from steward.helpers.ai_address import strip_mention
from steward.helpers.tg_update_helpers import bot_usernames

logger = logging.getLogger(__name__)

_requests: dict[tuple[int, str], float] = {}


async def initialize_guest_mode(bot, repository, metrics, client=None):
    profile = bot.bot
    target = environ.get("INITIALIZE_GUEST_MODE_FOR", "")
    outcome = "observed"
    if target and target == profile.username and repository.db.guest_mode_initialized_for != profile.id:
        try:
            if not profile.supports_guest_queries:
                async with asyncio.timeout(12):
                    await bot.do_api_request("setMySettings", api_kwargs={"supports_guest_queries": True})
                    profile = await bot.get_me()
                outcome = "enabled" if profile.supports_guest_queries else "unconfirmed"
            if profile.supports_guest_queries:
                # Respect later changes made in BotFather.
                repository.db.guest_mode_initialized_for = profile.id
                await repository.save()
        except Exception as error:
            outcome = type(error).__name__
            if isinstance(error, BadRequest):
                # The settings request has no chat content. Keep only a plain Telegram error code.
                reason = re.sub("[^A-Za-z]+", "_", error.message).strip("_")[:100]
                outcome = f"BadRequest_{reason}"
                try:
                    profile = await bot.get_me(read_timeout=5)
                except Exception as refresh_error:
                    logger.warning("Guest Mode refresh failed (%s)", type(refresh_error).__name__)
            logger.warning("Guest Mode initialization failed (%s)", outcome)
    if client and client.is_connected():
        try:
            async with asyncio.timeout(5):
                account = await client.get_me()
            if account and account.id == profile.id:
                metrics.set("bot_telegram_guest_mtproto", {"bot": profile.username}, int(bool(account.bot_guestchat)))
                logger.info("Guest Mode MTProto flag=%s", bool(account.bot_guestchat))
        except Exception as error:
            logger.warning("Cannot check MTProto guest flag (%s)", type(error).__name__)
    enabled = profile.supports_guest_queries is True
    metrics.set("bot_telegram_guest_enabled", {"bot": profile.username}, int(enabled))
    metrics.set("bot_telegram_guest_setup", {"outcome": outcome}, 1)
    logger.info("Telegram bot @%s supports_guest_queries=%s setup=%s", profile.username, enabled, outcome)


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

    question = strip_mention(message.text or message.caption or "", bot_usernames(bot))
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


async def answer_mention(ctx, question):
    """Telegram delivers mentions to member bots as regular messages, without a guest query ID."""
    from steward.bot.inline_agent import PublicRequest, answer
    from steward.features.ai import AIFeature
    from steward.features.gif import GifResult
    from steward.helpers.ai import make_text_query
    from steward.helpers.ai_address import is_original_request
    from steward.helpers.ai_avatar import read_avatar
    from steward.helpers.ai_context import remember_ai_reply
    from steward.helpers.analytics_chart import ChartReport
    from steward.helpers.reply_ancestors import reply_ancestors
    from steward.helpers.tg_streaming import reply_progress

    check_ai_limit(ctx.user_id)
    request = PublicRequest(ctx.bot, ctx.user_id, ctx.message, ctx.metrics, emoji_client=ctx.client)
    outcome = "error"
    async with reply_progress(ctx.message, metrics=ctx.metrics) as progress:
        def access_error():
            if not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
                return "Помощник выключен в этом чате. Проверь /settings."

        if is_original_request(ctx) and (ctx.chat_id < 0 or ctx.chat_id == ctx.user_id):
            request.avatar_reader = lambda user: read_avatar(ctx, user)
            request.avatar_allowed = lambda: not access_error()
        progress.publish_error = access_error
        progress.status = "Готовлю ответ…"
        try:
            async with asyncio.timeout(300):
                ancestors = await reply_ancestors(ctx.client, ctx.message)
                result = await answer(request, question, make_text_query, ancestors=ancestors)
            sent = None
            if isinstance(result, GifResult):
                try:
                    if error := access_error():
                        return await progress.finish(error)
                    await result.send(ctx.message)
                    await progress.discard()
                finally:
                    await result.resources.aclose()
            elif isinstance(result, ChartReport):
                sent = await progress.finish_photo(result)
            elif isinstance(result, bytes):
                sent = await progress.finish_image(result, fallback="Не удалось отправить изображение.")
            else:
                sent = await progress.finish(result, markdown=True)
            outcome = "blocked" if access_error() else "sent"
            if sent is not None and outcome == "sent":
                await remember_ai_reply(ctx, sent, "mention", progress=progress)
        except BucketFullException:
            outcome = "limited"
            await progress.finish("Слишком много запросов. Попробуй через минуту.")
        except Exception as error:
            logger.warning("Member mention failed (%s)", type(error).__name__)
            if not progress.finished:
                await progress.finish("Не удалось подготовить ответ. Попробуй ещё раз.")
        finally:
            ctx.metrics.inc("bot_ai_mention_total", {"outcome": outcome})
            logger.info("Member mention outcome=%s", outcome)
