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

logger = logging.getLogger(__name__)
_REPORT = "Статистика Дворецкого\n"
_USAGE = "Напиши вопрос, например «Сколько уникальных пользователей пользовались ботом за неделю?»"


async def deliver_stats(ctx: FeatureContext, question: str) -> bool:
    try:
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply(ADMIN_REQUIRED, markdown=False)
            return True
        try:
            if not question.strip():
                report = _USAGE
            else:
                check_limit(("admin_agent", ctx.user_id), 5, Duration.MINUTE)
                report = await asyncio.wait_for(answer_stats_question(ctx, question), timeout=90)
        except TimeoutError:
            report = "Расчёт занял слишком много времени. Попробуй сузить период."
        except BucketFullException:
            report = "Слишком много запросов. Попробуй чуть позже."
        except Exception:
            logger.exception("Admin statistics failed")
            report = "Не удалось подготовить отчёт. Попробуй позже."
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply("Доступ к статистике отозван.", markdown=False)
            return True
        if isinstance(report, ChartReport):
            text = _REPORT + report.text
            short_caption = len(text.encode("utf-16-le")) // 2 <= 1024
            caption = text if short_caption else _REPORT + "\n".join(report.text.splitlines()[:2])[:440]
            try:
                await ctx.reply_photo(report.png, caption)
            except TelegramError:
                logger.warning("Could not deliver analytics chart", exc_info=True)
                text = _REPORT + "График не удалось отправить.\n" + report.text
            else:
                if short_caption:
                    return True
            if ctx.repository.is_admin(ctx.user_id):
                await ctx.reply(text, markdown=False, disable_web_page_preview=True)
        else:
            await ctx.reply(_REPORT + report, markdown=False, disable_web_page_preview=True)
    except TelegramError:
        logger.exception("Could not deliver agent response")
    return True


def agent_question(msg, bot) -> str | None:
    if not msg or not msg.text:
        return None
    previous = msg.reply_to_message
    quoted = (previous.text or previous.caption) if previous else None
    if (
        previous and previous.from_user and previous.from_user.id == bot.id
        and isinstance(quoted, str) and quoted.startswith(_REPORT)
    ):
        return f"Предыдущий отчёт: {quoted}\nВопрос: {msg.text}"
    parts = msg.text.split(maxsplit=1)
    if not parts:
        return None
    name = parts[0].lower()
    if name == "/agent" or (name.startswith("/agent@") and name == f"/agent@{bot.username}".lower()):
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
