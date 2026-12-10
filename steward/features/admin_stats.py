import asyncio
import logging
import re

from pyrate_limiter import BucketFullException
from telegram import InputFile
from telegram.error import BadRequest, EndPointNotFound, TelegramError

from steward.framework import Feature, FeatureContext, on_message
from steward.framework import text as tg
from steward.helpers.admin_agent import ADMIN_REQUIRED
from steward.helpers.analytics_chart import ChartReport
from steward.helpers.analytics_tables import visible_report_text
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.stats_agent import TableReport, answer_stats_question
from steward.helpers.tg_streaming import send_thinking_placeholder, typing_status

logger = logging.getLogger(__name__)
_REPORT = "Статистика Дворецкого"
_USAGE = "Напиши вопрос, например «Сколько уникальных пользователей пользовались ботом за неделю?»"

# These questions concern recorded activity even when the game's launch
# command is absent from the current chat's command list.
_ACTIVITY_SOURCE = re.compile(
    r"\b(?:беларус[ьи]\s+дня|угадай\s+беларусь|belarus|"
    r"(?:игр[аеуы]|функци(?:я|ю|и|ей))\s+(?:(?:этого|нашего)\s+)?бота|"
    r"(?:этим|нашим)\s+ботом)\b", re.I,
)
_ACTIVITY_REPORT = re.compile(
    r"(?:(?:покажи|составь|построй)\s+)?(?:список\s+(?:игроков|участников|пользователей)|"
    r"(?:график|диаграмму|статистику)\s+(?:активности|участия|посещений|игроков))\b", re.I,
)
_PLAYER_QUESTION = re.compile(r"(?:(?:покажи|скажи)[,\s]+)?(?:кто|сколько)\b", re.I)
_RECORDED_ACTION = re.compile(
    r"\b(?:играл|сыграл|поиграл|участвовал|открывал|запускал|(?:вос)?пользовал)"
    r"[аио]?(?:сь|ся)?\b", re.I,
)


def _report_message(body: str) -> tg.Html:
    return tg.join(tg.bold(_REPORT), body, sep="\n\n")


async def _send_table(ctx: FeatureContext, report: TableReport) -> bool:
    message = ctx.message
    rich = {"html": f"<p>{_REPORT}</p>{report.html}"}
    params = {
        "chat_id": ctx.chat_id,
        "rich_message": rich,
        "reply_parameters": {"message_id": message.message_id, "allow_sending_without_reply": True},
        "message_thread_id": message.message_thread_id if message.is_topic_message else None,
        "business_connection_id": message.business_connection_id,
        "direct_messages_topic_id": message.direct_messages_topic.topic_id if message.direct_messages_topic else None,
    }
    if isinstance(report.fallback, ChartReport):
        chart = InputFile(report.fallback.png, filename="statistics.png", attach=True)
        rich["media"] = [{"id": "chart", "media": {"type": "photo", "media": chart.attach_uri}}]
        params[chart.attach_name] = chart
    try:
        await ctx.bot.do_api_request("sendRichMessage", api_kwargs=params)
    except (BadRequest, EndPointNotFound):
        logger.info("Rich statistics report rejected, using standard message", exc_info=True)
        return False
    return True


async def _send_chart(ctx: FeatureContext, report: ChartReport) -> str | None:
    text = _report_message(report.text)
    body = visible_report_text(tg.join(report.text))
    short_caption = len(_REPORT) + 2 + len(body.encode("utf-16-le")) // 2 <= 1024
    caption = text if short_caption else _report_message("\n".join(body.splitlines()[:2])[:440])
    try:
        await ctx.reply_photo(report.png, caption)
    except TelegramError:
        logger.warning("Could not deliver analytics chart", exc_info=True)
        return _report_message(tg.join("График не удалось отправить.", report.text, sep="\n\n"))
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
        if isinstance(report, TableReport) and ctx.repository.is_admin(ctx.user_id):
            if await _send_table(ctx, report):
                return True
            report = report.fallback
        if not ctx.repository.is_admin(ctx.user_id):
            text = "Доступ к статистике отозван."
        elif isinstance(report, ChartReport):
            text = await _send_chart(ctx, report)
            if text is None:
                return True
            if not ctx.repository.is_admin(ctx.user_id):
                text = "Доступ к статистике отозван."
        else:
            text = _report_message(report)
        if status is not None:
            try:
                await status.edit_text(
                    text, parse_mode=tg.parse_mode(text, html=False, markdown=False), disable_web_page_preview=True,
                )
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


def _rich_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_rich_text(item) for item in value)
    if isinstance(value, dict):
        return _rich_text(value.get("text"))
    return ""


def _report_lines(blocks):
    for block in blocks:
        if block["type"] == "table":
            for row in block["cells"]:
                yield " · ".join(_rich_text(cell.get("text")) for cell in row)
        elif block["type"] == "details":
            yield from _report_lines(block["blocks"])
        elif block.get("text"):
            yield _rich_text(block["text"])


def agent_question(msg, bot) -> str | None:
    if not msg or not msg.text:
        return None
    previous = msg.reply_to_message
    if previous and previous.from_user and previous.from_user.id == bot.id:
        quoted = previous.text or previous.caption
        if not quoted:
            blocks = (previous.to_dict().get("rich_message") or {}).get("blocks", [])
            if blocks and _rich_text(blocks[0].get("text")) == _REPORT:
                quoted = "\n".join(_report_lines(blocks))[:6000]
        if isinstance(quoted, str) and quoted.startswith(_REPORT + "\n"):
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
    if (
        _ACTIVITY_SOURCE.search(question)
        and (_ACTIVITY_REPORT.match(question)
             or (_PLAYER_QUESTION.match(question) and _RECORDED_ACTION.search(question)))
    ):
        return question
    return None


class AdminStatsFeature(Feature):
    """Обрабатывает запрос администратора к аналитике и продолжение отчёта."""

    excluded_from_ai_router = True

    @on_message
    async def conversation(self, ctx: FeatureContext) -> bool:
        question = agent_question(ctx.message, ctx.bot)
        if question is None:
            return False
        return await deliver_stats(ctx, question)
