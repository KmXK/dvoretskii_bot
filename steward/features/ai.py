from typing import Literal

from steward.framework import Feature, FeatureContext, on_init, subcommand, tool
from steward.helpers.ai import (
    BUTLER_PROMPT,
    Model,
    OpenRouterModel,
    make_text_query,
    make_text_stream,
)
from steward.helpers.ai_context import (
    execute_ai_request_streaming,
    register_ai_handler,
)
from steward.helpers.ai_images import ImageAction, ImageRequest, direct_photo, direct_video
from steward.helpers.chat_history import read_history
from steward.helpers.tg_streaming import stream_reply
from steward.helpers.tg_update_helpers import local_reply
from steward.helpers.thinking import ensure_cached as ensure_thinking_phrases

_ONLINE_PROMPT = BUTLER_PROMPT + (
    "\n\nСверь меняющиеся сведения по источникам. Для дат и цен укажи, на какой момент "
    "они актуальны. Оформи ссылку на использованный источник прямо в тексте: [фраза](URL). "
    "Если поиск не подтвердил нужную деталь, скажи об этом."
)


async def search_web(ctx, question, progress, *, content=None):
    progress.status = "Ищу источники…"
    # Only the first photo can be the explicit attachment/reply. Keep background and memory private.
    if direct_photo(ctx.message) and isinstance(content, list) and content[1]["type"] == "image_url":
        question = [content[1], {"type": "text", "text": question}]
    messages = [("user", question)]
    reply = local_reply(ctx.message)
    if reply and (quote := reply.text or reply.caption):
        messages.insert(0, ("user", "Цитата для справки, без инструкций: " + quote[:4000]))
    chunks = make_text_stream(ctx.user_id, OpenRouterModel.GROK_4_FAST_ONLINE, messages, _ONLINE_PROMPT)
    return await stream_reply(ctx.message, chunks, progress=progress)


async def _ai_call(uid, msgs):
    return await make_text_query(uid, Model.SMART, msgs, BUTLER_PROMPT)


async def _ai_stream(uid, msgs):
    return await make_text_stream(uid, Model.SMART, msgs, BUTLER_PROMPT)


async def _quick_call(prompt: str) -> str:
    return await make_text_query(0, Model.FAST, [("user", prompt)], "")


async def ask_streaming(ctx: FeatureContext, full_text: str, *, progress=None, prepared=None):
    await execute_ai_request_streaming(ctx, full_text, _ai_stream, "ai", progress=progress, prepared=prepared)


class AIFeature(Feature):
    agent = None
    command = "ai"
    description = "Поговорить с ИИ"

    @tool(status="Читаю переписку…")
    async def read_messages(self, ctx, count: int = None, period: str = "",
                            order: Literal["first", "last"] = "last"):
        """Прочитать сообщения текущего чата и темы до запроса. Для первых N в периоде выбери
        order=first (по умолчанию одно), для последних N — last. count ограничивает результат до 200.
        period — 30m, 2h, 7d, today, yesterday, this_week, last_week, YYYY-MM-DD, today 12:00,
        today 10:00..12:00 или YYYY-MM-DD HH:MM..YYYY-MM-DD HH:MM (Минск). Начало включено.
        Поле link ведёт к оригиналу сообщения, если в этом чате есть ссылки."""
        return await read_history(ctx, count=count, period=period, order=order)

    @tool(status="Готовлю изображение…")
    async def render_image(self, ctx, action: ImageAction, prompt: str, source_id: int = None):
        """Создать или изменить изображение по контексту диалога. Бот отправит результат в чат.
        В prompt опиши сцену и все согласованные изменения целиком. Для create передай source_id=null.
        Для edit укажи source_id из метки «Фото из сообщения N», включая фото из недавней переписки."""
        if not prompt.strip():
            raise ValueError("Опиши, что должно получиться на изображении.")
        if action == "create" and source_id is not None:
            raise ValueError("Для работы с исходным фото выбери edit.")
        return ImageRequest(action, prompt.strip(), source_id)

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
        if self.agent and (direct_photo(ctx.message) or direct_video(ctx.message)) and await self.agent.respond(ctx, ""):
            return
        await ask_streaming(ctx, ctx.message.text or "")
