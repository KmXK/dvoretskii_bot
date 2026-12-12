import logging
import random

from steward.framework import Feature, FeatureContext, on_init, subcommand
from steward.helpers.ai import (
    BUTLER_PROMPT,
    Model,
    OpenRouterModel,
    make_text_query,
    make_text_stream,
)
from steward.helpers.ai_context import (
    dialogue_message_text,
    execute_ai_request_streaming,
    register_ai_handler,
)
from steward.helpers.tg_update_helpers import local_reply
from steward.helpers.thinking import ensure_cached as ensure_thinking_phrases, try_contextual_placeholder

logger = logging.getLogger(__name__)


_ONLINE_PHRASES = ("Ищу источники…", "Проверяю свежие данные…", "Сверяю сведения…")


_ONLINE_PROMPT = BUTLER_PROMPT + (
    "\n\nСверь меняющиеся сведения по источникам. Для дат и цен укажи, на какой момент "
    "они актуальны. Оформи ссылку на использованный источник прямо в тексте: [фраза](URL). "
    "Если поиск не подтвердил нужную деталь, скажи об этом."
)

_ROUTER_PROMPT = """Определи, нужен ли веб-поиск, чтобы ответить на сообщение.
Классифицируй последнюю реплику. Для уточнений вроде «а завтра?» учитывай предыдущую тему.
YES — нужны свежие или проверяемые внешние сведения, либо человек прямо попросил поискать.
NO — можно ответить по самому сообщению, переписке или устойчивым знаниям.
Например, «курс евро сегодня» — YES, «переведи “сегодня”» — NO.
Верни только YES или NO."""


async def _needs_web(text: str, previous: str = "") -> bool:
    snippet = (text or "").strip()
    if not snippet:
        return False
    messages = [("user", snippet[:1000])]
    if previous:
        messages.insert(0, ("user", "Предыдущая реплика для контекста:\n" + previous[:1000]))
    try:
        result = await make_text_query(
            0,
            OpenRouterModel.FAST,
            messages,
            _ROUTER_PROMPT,
            max_tokens=128,
            provider_timeout=8.0,
        )
    except Exception as e:
        logger.warning("ai router classifier failed, defaulting to offline: %s", e)
        return False
    return (result or "").strip().upper().split()[:1] == ["YES"]


def _last_user_text(msgs: list[tuple[str, str]]) -> str:
    for role, content in reversed(msgs):
        if role == "user":
            return dialogue_message_text(content)
    return ""


def _strip_command_prefix(text: str) -> str:
    stripped = (text or "").lstrip()
    if stripped.startswith("/ai"):
        rest = stripped[3:]
        if rest.startswith("@"):
            space = rest.find(" ")
            rest = rest[space + 1:] if space != -1 else ""
        return rest.strip()
    return stripped


async def _online_aware_placeholder(text: str, needs_web: bool) -> str | None:
    """Pick a fun phrase telling the user whether we're hitting the web."""
    if needs_web:
        return random.choice(_ONLINE_PHRASES)
    return await try_contextual_placeholder(text, _quick_call)


async def _online_stream(uid, msgs):
    return await make_text_stream(
        uid,
        OpenRouterModel.GROK_4_FAST_ONLINE,
        msgs,
        _ONLINE_PROMPT,
    )


async def _offline_stream(uid, msgs):
    return await make_text_stream(uid, Model.SMART, msgs, BUTLER_PROMPT)


async def _dialogue_needs_web(msgs):
    previous = dialogue_message_text(msgs[-2][1]) if len(msgs) >= 2 and msgs[-2][0] == "assistant" else ""
    return await _needs_web(_last_user_text(msgs), previous)


async def _ai_call(uid, msgs):
    if await _dialogue_needs_web(msgs):
        logger.info("ai router: routed to :online (non-stream)")
        return await make_text_query(
            uid,
            OpenRouterModel.GROK_4_FAST_ONLINE,
            msgs,
            _ONLINE_PROMPT,
        )
    return await make_text_query(uid, Model.SMART, msgs, BUTLER_PROMPT)


async def _ai_stream(uid, msgs):
    if await _dialogue_needs_web(msgs):
        return await _online_stream(uid, msgs)
    return await _offline_stream(uid, msgs)


async def _quick_call(prompt: str) -> str:
    return await make_text_query(0, Model.FAST, [("user", prompt)], "")


async def ask_streaming(ctx: FeatureContext, full_text: str):
    """Shared streaming entry for /ai. Classifies online/offline once, then
    feeds the right stream call and a matching placeholder phrase."""
    user_query = _strip_command_prefix(full_text)
    replied_to = local_reply(ctx.message) if ctx.message else None
    previous = (replied_to.text or replied_to.caption or "") if replied_to else ""
    needs_web = await _needs_web(user_query, previous)
    if needs_web:
        logger.info("ai router: routed to :online (stream/pre)")

    stream_call = _online_stream if needs_web else _offline_stream

    await execute_ai_request_streaming(
        ctx,
        full_text,
        stream_call,
        "ai",
        quick_call=_quick_call,
        placeholder_upgrade=lambda: _online_aware_placeholder(full_text, needs_web),
    )


class AIFeature(Feature):
    agent = None
    command = "ai"
    description = "Поговорить с ИИ"

    @on_init
    async def _register(self):
        register_ai_handler("ai", _ai_call, _ai_stream, quick_call=_quick_call)
        await ensure_thinking_phrases(
            lambda prompt: make_text_query(0, Model.SMART, [("user", prompt)], "")
        )

    @subcommand("<text:rest>", description="Запрос к ИИ", catchall=True)
    async def ask(self, ctx: FeatureContext, text: str):
        if self.agent and await self.agent.respond(ctx, text):
            return
        full_text = ctx.message.text if ctx.message else text
        await ask_streaming(ctx, full_text)

    @subcommand("", description="Без аргументов")
    async def empty(self, ctx: FeatureContext):
        await ask_streaming(ctx, ctx.message.text or "")
