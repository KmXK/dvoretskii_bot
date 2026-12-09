import asyncio
import logging
import re

from pyrate_limiter import BucketFullException
from telegram.error import TelegramError

from steward.framework import Feature, FeatureContext, on_message
from steward.helpers.admin_agent import ADMIN_REQUIRED
from steward.helpers.analytics_chart import ChartReport
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.stats_agent import answer_stats_question
from steward.helpers.tg_streaming import send_thinking_placeholder, typing_status

logger = logging.getLogger(__name__)
_REPORT = "Статистика Дворецкого\n"
_USAGE = "Напиши вопрос, например «Сколько уникальных пользователей пользовались ботом за неделю?»"


async def _send_chart(ctx: FeatureContext, report: ChartReport) -> str | None:
    text = _REPORT + report.text
    short_caption = len(text.encode("utf-16-le")) // 2 <= 1024
    caption = text if short_caption else _REPORT + "\n".join(report.text.splitlines()[:2])[:440]
    try:
        await ctx.reply_photo(report.png, caption)
    except TelegramError:
        logger.warning("Could not deliver analytics chart", exc_info=True)
        return _REPORT + "График не удалось отправить.\n" + report.text
    return None if short_caption else text


async def deliver_stats(ctx: FeatureContext, question: str) -> bool:
    if ctx.message is None:
        return False
    status = None
    try:
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply(ADMIN_REQUIRED, markdown=False)
            return True
        try:
            if not question.strip():
                report = _USAGE
            else:
                check_limit(("admin_agent", ctx.user_id), 5, Duration.MINUTE)
                try:
                    status = await send_thinking_placeholder(ctx.message)
                except TelegramError:
                    logger.debug("Could not send agent status", exc_info=True)
                async with typing_status(ctx.message):
                    report = await asyncio.wait_for(answer_stats_question(ctx, question), timeout=90)
        except TimeoutError:
            report = "Расчёт занял слишком много времени. Попробуй сузить период."
        except BucketFullException:
            report = "Слишком много запросов. Попробуй чуть позже."
        except Exception:
            logger.exception("Admin statistics failed")
            report = "Не удалось подготовить отчёт. Попробуй позже."
        if not ctx.repository.is_admin(ctx.user_id):
            text = "Доступ к статистике отозван."
        elif isinstance(report, ChartReport):
            text = await _send_chart(ctx, report)
            if text is None:
                return True
            if not ctx.repository.is_admin(ctx.user_id):
                text = "Доступ к статистике отозван."
        else:
            text = _REPORT + report
        if status is not None:
            try:
                await status.edit_text(text, parse_mode=None, disable_web_page_preview=True)
            except TelegramError:
                logger.debug("Could not replace agent status", exc_info=True)
            else:
                status = None
                return True
            if not ctx.repository.is_admin(ctx.user_id):
                text = "Доступ к статистике отозван."
        await ctx.reply(text, markdown=False, disable_web_page_preview=True)
    except TelegramError:
        logger.exception("Could not deliver agent response")
    finally:
        if status is not None:
            try:
                await status.delete()
            except TelegramError:
                logger.debug("Could not remove agent status", exc_info=True)
    return True


def agent_question(msg, bot) -> str | None:
    if not msg or not msg.text:
        return None
    parts = msg.text.split(maxsplit=1)
    if not parts:
        return None
    name = parts[0].lower()
    agent_command = name == "/agent" or (
        name.startswith("/agent@") and name == f"/agent@{bot.username}".lower()
    )
    if name.startswith("/") and not agent_command:
        return None
    previous = msg.reply_to_message
    quoted = (previous.text or previous.caption) if previous else None
    if (
        previous and previous.from_user and previous.from_user.id == bot.id
        and isinstance(quoted, str) and quoted.startswith(_REPORT)
    ):
        return f"Предыдущий отчёт: {quoted}\nВопрос: {msg.text}"
    if agent_command:
        return parts[1] if len(parts) == 2 else ""
    address = re.match(r"^(дворецкий|уважаемый|@\w+)[\s,:]+", msg.text, re.I)
    if not address:
        return None
    trigger = address[1].lower()
    if trigger.startswith("@") and trigger != f"@{bot.username}".lower():
        return None
    question = msg.text[address.end():]
    if re.match(r"агент\b", question, re.I) or re.match(
        r"сколько\s+(?:уникальных\s+)?(?:пользователей|людей|человек)\s+"
        r"(?:пользовались|пользуется|пользуются|пользовалось)\s+ботом\b", question, re.I,
    ):
        return question
    return None


class AdminStatsFeature(Feature):
    excluded_from_ai_router = True

    @on_message
    async def conversation(self, ctx: FeatureContext) -> bool:
        question = agent_question(ctx.message, ctx.bot)
        if question is None:
            return False
        return await deliver_stats(ctx, question)
