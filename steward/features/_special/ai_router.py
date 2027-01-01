"""Run explicit feature tools for a DM, addressed request or dialogue follow-up."""
import asyncio
import json
import logging
import re
from dataclasses import dataclass
from secrets import token_hex
from time import monotonic

from steward.helpers.ai_usage import scope as usage_scope
from steward.data.chat_access import can_manage
from steward.features._direct_model import answer_model, model_request
from steward.features.admin_stats import agent_question, deliver_stats
from steward.features.ai import AIFeature, ask_streaming, search_web
from steward.features.remind import RemindFeature
from steward.features.reminder_dialogue import SUMMARY_REQUEST
from steward.framework import (
    INITIATOR_ONLY, Feature, FeatureContext, Keyboard, on_callback, on_message,
)
from steward.handlers.handler import Handler
from steward.helpers.agent_protocol import parse_action
from steward.helpers.ai import BUTLER_PROMPT, Model, get_prompt, make_text_query, uses_openai_functions
from steward.helpers.ai_address import BUTLER_ADDRESS, is_direct_request, is_original_request, mention_question
from steward.helpers.ai_avatar import AvatarPhoto
from steward.helpers.ai_context import prepare_dialogue, remember_ai_reply
from steward.helpers.ai_images import (
    EditSources, ImageRequest, direct_photo, direct_video, draw, jpeg_part, same_topic,
)
from steward.helpers.ai_mentions import send_mention_response
from steward.features.gif import GifResult
from steward.helpers.analytics_chart import ChartReport
from steward.helpers.chat_history import message_link, request_time
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.memory import topic_of
from steward.helpers.media import picture, video_attachment
from steward.helpers.openai_provider import FunctionSession, function_schema
from steward.helpers.tg_streaming import reply_progress
from steward.helpers.telegram_visuals import direct_sticker, sticker_of
from steward.helpers.tg_update_helpers import get_from_user, local_reply, matches_command

logger = logging.getLogger(__name__)
ROUTER_PROMPT = get_prompt("router") + "\n" + BUTLER_PROMPT
MAX_STEPS = 8
MAX_PENDING = 100
CONFIRM_TTL = 300
ACCESS_CHANGED = "Доступ к данным изменился. Повтори запрос."
LINK_REQUEST = re.compile(
    r"(?:а\s+)?(?:(?:дай|скинь|пришли|покажи)\s+)?(?:ссылк[ау]|линк)"
    r"(?:\s+(?:дай|скинь|пришли|покажи))?(?:\s+на (?:это |то )?сообщение)?[?!. ]*", re.I,
)
WEB_REQUEST = re.compile(
    r"^\s*(?:(?:а|ну|тогда|пожалуйста)[,\s]+)*"
    r"(?:(?:за|по)гугли(?:те)?|(?:поищи|найди|проверь|посмотри)(?:те)?(?:\s+это)?"
    r"(?:,?\s+пожалуйста,?)?\s+(?:в\s+(?:интернете|инете|сети|гугле)|по\s+сети|онлайн))\b", re.I,
)
FIND_HISTORY = re.compile(
    r"\b(?:найди|поищи|отыщи|вспомни|ищи)\b.{0,80}\b(?:в (?:чате|переписке|истории)|сообщени\w*|где я|когда мы)\b",
    re.I | re.S,
)
HISTORY_ACTIONS = {
    "reminder_create": r"напомни(?:те)?|(?:создай|поставь|добавь) напоминани\w*",
    "todo_add": r"добавь (?:в )?(?:задач\w*|туду|todo)",
    "memory_save": r"запомни|зафиксируй|сохрани в памяти",
    "create_poll": r"(?:создай|сделай|запусти) (?:опрос|голосование)",
}
HISTORY_REQUEST = re.compile(
    r"\b(?:контекст\w* (?:диалог|переписк|чат)\w*|(?:последн\w* )?\d+ сообщени\w*"
    r"|(?:проч[ит]\w*|почита\w*|перечит\w*|посмотр\w*|изуч\w*|учти|по)\b.{0,50}?"
    r"\b(?:контекст\w*|переписк\w*|диалог\w*|сообщени\w*|историю чата))\b", re.I | re.S,
)
WEB_INTENT = re.compile(
    r"\b(?:(?:за|по)гугл\w*|гугли\w*|(?:за)?рес[её]рч\w*|в (?:интернете|инете|сети|гугле)|по сети|онлайн)\b", re.I,
)
NO_WEB = re.compile(r"\b(?:не (?:надо )?(?:ищи|гугли|проверяй|используй поиск)|без (?:интернета|поиска))\b", re.I)
OPEN_CHART_REQUEST = re.compile(
    r"\s*(?:(?:а|ну|давай|пожалуйста)[,\s]+)*(?:(?:сделай|нарисуй|построй|покажи|пришли)\s+)?"
    r"(?:(?:какой[- ]?(?:то|нибудь)|любой|крутой|красивый|интересный|необычный|прикольный)\s+)+"
    r"график(?:\s+на (?:свой|твой) (?:вкус|выбор))?[.!? ]*", re.I,
)
CONTROLS = {
    "chat": "Передать обычную беседу или работу с текстом разговорной модели.",
    "search": "Искать в интернете. В query сформулируй самостоятельный вопрос по смыслу диалога без данных участников.",
    "answer": "Ответ по данным или уточняющий вопрос. В тексте можно использовать Markdown.",
}


async def _check_manager(ctx, name, args):
    if name in ("history_index_set", "cancel_scheduled_task") or (
        name == "reply_action" and args["action"] == "pin"
    ):
        ctx.request_cache["chat_manager"] = await can_manage(ctx.repository, ctx.bot, ctx.user_id, ctx.chat_id)


def check_ai_limit(user_id):
    check_limit("ai_router", 15, Duration.MINUTE)
    check_limit("ai_router_user", 5, 30 * Duration.SECOND, name=str(user_id))


def _web_mode(ctx, question):
    if NO_WEB.search(question):
        return "disabled"
    if not is_original_request(ctx):
        return "auto"
    reply = local_reply(ctx.message)
    if HISTORY_REQUEST.search(question) or FIND_HISTORY.search(question):
        if WEB_INTENT.search(question):
            return "history"
        if reply and same_topic(ctx.message, reply):
            record = ctx.repository.db.ai_messages.get(f"{ctx.chat_id}_{reply.id}")
            if record and record.web_search:
                return "history"
        return "disabled"
    if WEB_REQUEST.match(question):
        if reply and ctx.client is not None and not direct_photo(ctx.message):
            return "dialogue"
        return "explicit"
    return "auto"


def _functions(tools, allow_search):
    schemas = [function_schema(t.name, t.description, t.parameters()) for _, t in tools.values()]
    if allow_search:
        schemas.append(function_schema("search", CONTROLS["search"], {"query": {"type": "string"}}))
    return schemas


def _json_prompt(tools, instructions, allow_search, allow_chat, required):
    lines = [instructions, 'Верни один объект JSON без разметки. Поле "tool" содержит имя, остальные поля — аргументы.']
    lines.extend(t.describe() for _, t in tools.values())
    controls = {}
    if allow_chat:
        controls["chat"] = {}
    if allow_search:
        controls["search"] = {"query": "..."}
    if not required:
        controls["answer"] = {"text": "..."}
    for name, args in controls.items():
        lines.append(json.dumps({"tool": name, **args}) + " — " + CONTROLS[name])
    return "\n".join(lines)


@dataclass(frozen=True)
class WebSearch:
    query: str
    history_note: str | None = None


@dataclass(frozen=True)
class Proposal:
    name: str
    args: dict
    preview: str
    user_id: int
    chat_id: int
    expires: float
    reads: tuple[str, ...] = ()
    topic: int | None = None
    source: int | None = None
    reply_target: int | None = None
    targets: tuple = ()


class AiRouterHandler(Feature):
    """Ведёт диалог с инструментами фич и подтверждает изменения."""

    def __init__(self, handlers: list[Handler]):
        super().__init__()
        self._handlers = handlers
        self._pending: dict[str, Proposal] = {}

    @on_message
    async def route(self, ctx: FeatureContext) -> bool:
        if ctx.message is None:
            return False
        if request := model_request(ctx):
            if not is_original_request(ctx) or getattr(ctx.message.via_bot, "is_bot", None) is True:
                return False
            if not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
                return False
            await answer_model(ctx, *request)
            return True
        if (question := mention_question(ctx)) is not None:
            if not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
                await ctx.reply("Помощник выключен в этом чате. Включить его можно в /settings.", markdown=False)
                return True
            from steward.bot.guest import answer_mention

            await answer_mention(ctx, question)
            return True
        question = agent_question(ctx.message, ctx.bot)
        if question is not None:
            return await deliver_stats(ctx, question)
        text = ctx.message.text or ctx.message.caption or ""
        media = picture(ctx.message) or video_attachment(ctx.message)
        if media and not ctx.message.text:
            if ctx.message.forward_origin:
                return False
            if text.startswith("/"):
                command, *args = text.split(maxsplit=1)
                if not matches_command(command, "/ai", ctx.bot):
                    return False
                return await self.respond(ctx, args[0] if args else "")
        address = BUTLER_ADDRESS.match(text)
        if address:
            return await self.respond(ctx, text[address.end():].strip())

        # Commands, sessions, personas and other message handlers have first refusal.
        question = (text if media else ctx.message.text or "").strip()
        if not question and sticker_of(ctx.message) and is_direct_request(ctx.message):
            question = "Что выражает этот стикер?"
        if not question or question.startswith("/") or not is_direct_request(ctx.message):
            return False
        if not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
            return False
        return await self.respond(ctx, question)

    async def respond(self, ctx: FeatureContext, question: str) -> bool:
        video = direct_video(ctx.message)
        if not question and direct_sticker(ctx.message):
            question = "Что выражает этот стикер?"
        if not question and video:
            question = "Что происходит на видео?"
        if not question and direct_photo(ctx.message):
            question = "Что на фото?"
        if not question:
            await remember_ai_reply(ctx, await ctx.reply("Слушаю.", markdown=False), "ai")
            return True

        # The existing reminder dialogue owns poster parsing, drafts and confirmations.
        summary = SUMMARY_REQUEST.fullmatch(question)
        if summary and not local_reply(ctx.message) and not ctx.message.forward_origin:
            reminder = next((h for h in self._handlers if isinstance(h, RemindFeature)), None)
            if not reminder or not reminder._forward_batch(ctx):
                summary = None
        if summary or (re.match(r"напомни(?:те)?\b", question, re.I)
                       and not (FIND_HISTORY.search(question) or HISTORY_REQUEST.search(question))):
            if ctx.message.forward_origin:
                return False
            feature = next((h for h in self._handlers if isinstance(h, RemindFeature)), None)
            if feature is None or not feature.available_to(ctx):
                await ctx.reply("Напоминания выключены в этом чате.")
                return True
            if summary:
                return await feature.summarize(ctx)
            if await feature.start_reminder(ctx, question, source=local_reply(ctx.message)):
                return True
        if not (ctx.message.text or picture(ctx.message) or video_attachment(ctx.message) or sticker_of(ctx.message)):
            return False

        media = video or direct_photo(ctx.message) or direct_sticker(ctx.message)
        if media and not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
            await ctx.reply("Функция выключена в этом чате. /settings", markdown=False)
            return True

        check_ai_limit(ctx.user_id)
        async with reply_progress(ctx.message, metrics=ctx.metrics) as progress:
            try:
                source = EditSources()
                stage, limit = "dialogue", 240
                async with asyncio.timeout(limit):
                    drawing = await self._run(ctx, question, progress, source)
                if isinstance(drawing, ImageRequest):
                    # A terminal image response has its own deadline and never re-enters the planner.
                    stage, limit = "image", 180
                    async with asyncio.timeout(limit):
                        sent = await draw(progress, drawing, source)
                        await remember_ai_reply(ctx, sent, "ai")
            except TimeoutError:
                logger.warning("Agent timeout stage=%s limit=%ss", stage, limit, exc_info=True)
                if not progress.finished:
                    await progress.finish("Не успел обработать запрос. Попробуй чуть позже.")
            except Exception:
                logger.exception("Agent request failed")
                if not progress.finished:
                    await progress.finish("Не удалось обработать обращение. Попробуй чуть позже.")
        return True

    async def _repeat_source(self, ctx, question, progress):
        reply = local_reply(ctx.message)
        if not reply or not LINK_REQUEST.fullmatch(question.strip()) or not same_topic(ctx.message, reply):
            return False
        record = ctx.repository.db.ai_messages.get(f"{ctx.chat_id}_{reply.id}")
        if not record or not record.history_source_id:
            return False
        link = message_link(ctx.message, record.history_source_id)
        if not link:
            return False

        def check_link_access():
            if "read_messages" not in self._available(ctx):
                return ACCESS_CHANGED

        progress.publish_error = check_link_access
        sent = await progress.finish(link)
        if not progress.publish_error():
            await remember_ai_reply(ctx, sent, "ai", history_source_id=record.history_source_id)
        return True

    async def _run(self, ctx, question, progress, source) -> ImageRequest | None:
        if await self._repeat_source(ctx, question, progress):
            return
        reply = local_reply(ctx.message)
        if reply and same_topic(ctx.message, reply) and is_original_request(ctx):
            ctx.request_cache["reply_target"] = reply.id
        web_mode = _web_mode(ctx, question)
        if web_mode == "explicit":
            sent = await search_web(ctx, question, progress)
            await remember_ai_reply(ctx, sent, "ai", web_search=True, progress=progress)
            return
        if OPEN_CHART_REQUEST.fullmatch(question) and is_original_request(ctx) and not local_reply(ctx.message):
            target = self._available(ctx).get("discover_chart")
            if not target:
                await progress.finish("Статистика в этом чате недоступна. Проверь /settings.")
                return
            feature, tool = target
            progress.status = tool.status
            progress.publish_error = lambda: None if tool.name in self._available(ctx) else ACCESS_CHANGED
            report = await tool.func(feature, ctx)
            sent = await progress.finish_photo(report)
            await remember_ai_reply(ctx, sent, "ai")
            return
        prepared = await prepare_dialogue(
            ctx, question, edit_source=source,
            include_photos=ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature),
        )
        messages, candidates = prepared
        session = FunctionSession(ctx.user_id, messages, shared_prompt=ROUTER_PROMPT) if uses_openai_functions() else None
        # Both planners need the proposal a short follow-up refers to, even without an attachment.
        history = messages.copy()
        if not session and len(messages) == 2 and isinstance(messages[-1][1], str):
            history = [("user", question)]
        decision = await self.plan(
            ctx, history, progress, session, candidates, web_mode,
            available=lambda: self._available(ctx), allow_image=is_original_request(ctx), sources=source,
            original=question if is_original_request(ctx) else "",
        )
        if isinstance(decision, ImageRequest):
            return decision
        if isinstance(decision, Proposal):
            await self._confirm(ctx, decision, progress)
            return
        if decision == "chat":
            await ask_streaming(ctx, question, progress=progress, prepared=prepared)
            return
        source_id = decision.get("history_source_id") if isinstance(decision, dict) else None
        if isinstance(decision, GifResult):
            if progress.publish_error():
                await decision.resources.aclose()
                await progress.finish(ACCESS_CHANGED, markdown=False)
                return
            await decision.send(ctx.message)
            await progress.discard()
            return
        if isinstance(decision, ChartReport):
            sent = await progress.finish_photo(decision)
        elif isinstance(decision, WebSearch):
            sent = await search_web(ctx, decision.query, progress, images=source.images, history_note=decision.history_note)
        elif candidates:
            # Telegram only notifies a mentioned person on a new message.
            await progress.discard()
            text = progress.publish_error() or decision["text"]
            sent = await send_mention_response(ctx.message, text, candidates)
        else:
            sent = await progress.finish(decision["text"], markdown=True)
        if source_id and progress.publish_error():
            source_id = None
        searched = isinstance(decision, WebSearch) and not progress.publish_error()
        await remember_ai_reply(ctx, sent, "ai", history_source_id=source_id, web_search=searched, progress=progress)

    def _available(self, ctx):
        result = {}
        actor = get_from_user(ctx.update)
        if not actor or actor.is_bot is True or actor.id <= 0 or (ctx.chat_id >= 0 and ctx.chat_id != actor.id):
            return result
        for feature in self._handlers:
            if not isinstance(feature, Feature) or not feature._tools or feature.excluded_from_ai_router:
                continue
            if not feature.available_to(ctx):
                continue
            for tool in feature._tools:
                if not tool.allowed(ctx):
                    continue
                if tool.name in result or tool.name in CONTROLS or tool.name == "analytics":
                    raise ValueError(f"Duplicate agent tool: {tool.name}")
                result[tool.name] = (feature, tool)
        return result

    @staticmethod
    async def plan(ctx, history, progress, session, candidates, web_mode, *, available, allow_image, sources,
                   instructions_prompt=ROUTER_PROMPT, query_model=None, original=""):
        used = set()
        history_note = None
        authorized = {name for name, pattern in HISTORY_ACTIONS.items()
                      if re.search(rf"\b(?:{pattern})\b", original, re.I)}
        if re.search(r"\bне (?:надо |нужно )?(?:напом|запом|созда|сохран|постав|добав|дела|став|запуска)", original, re.I):
            authorized.clear()
        history_tool = "search_messages" if FIND_HISTORY.search(original) else "read_messages"
        source_row = None
        clock = f"Время запроса в Минске: {request_time(ctx.message):%Y-%m-%d %H:%M %a}."

        def publish_error():
            if used and not used.issubset(available()):
                return ACCESS_CHANGED

        progress.publish_error = publish_error
        for _ in range(MAX_STEPS):
            offered = available()
            need_history = web_mode == "history" and history_note is None
            if history_note is not None or web_mode == "dialogue":
                # Only the original request can allow a specific confirmed proposal after history.
                offered = {k: v for k, v in offered.items() if history_note is not None
                           and k in authorized and v[1].confirm is not None and web_mode != "history"}
            elif need_history:
                if history_tool not in offered:
                    return {"text": "Чтение переписки в этом чате недоступно. Проверь /settings."}
                offered = {history_tool: offered[history_tool]}
            if not allow_image:
                offered.pop("render_image", None)
                offered.pop("combine_images", None)
                offered.pop("view_avatar", None)
            allow_search = web_mode in ("auto", "dialogue") and not used
            allow_chat = web_mode in ("auto", "disabled") and not used
            required = need_history or web_mode == "dialogue"
            instructions = clock
            if need_history:
                instructions += f" Сначала вызови {history_tool} с запрошенной выборкой, чтобы уточнить тему поиска."
            elif web_mode == "history":
                allow_search = True
                instructions += (
                    " Восстанови вопрос по прочитанному и вызови search для проверки в интернете. "
                    "Если тема неясна или просили только разбор переписки, ответь текстом."
                )
            if session:
                # After a read, buffer the reply until access has been checked again.
                preview = None if used or candidates else progress.preview
                call = await session.next_call(
                    instructions, _functions(offered, allow_search), preview,
                    required=required,
                )
            else:
                prompt = _json_prompt(offered, instructions_prompt + "\n" + instructions, allow_search, allow_chat, required)
                raw = await (query_model or make_text_query)(ctx.user_id, Model.SMART, history, prompt, provider_timeout=20)
                if not isinstance(raw, str):
                    return {"text": "Не удалось прочитать ответ модели. Попробуй позже."}
            current = available()
            if not used.issubset(current):
                return {"text": ACCESS_CHANGED}
            photo = None
            try:
                name, args = call if session else parse_action(raw)
                if name != "answer":
                    progress.partial = ""
                if name == "search" and allow_search:
                    query = args.get("query")
                    if (args.keys() != {"query"} or not isinstance(query, str) or not query.strip()
                            or len(query) > 800 or re.search(r"@|\bt\.me/|tg://|\n", query, re.I)):
                        raise ValueError("Нужен один короткий вопрос без имён, ссылок на чат и переписки.")
                    return WebSearch(query.strip(), history_note)
                if name == "chat" and not session and allow_chat and not args:
                    return name
                if name == "answer" and required and not session:
                    raise ValueError("Сначала вызови указанный инструмент.")
                if name == "answer" and args.keys() == {"text"} and isinstance(args["text"], str):
                    if args["text"].strip():
                        if source_row:
                            link = source_row["link"]
                            if link not in args["text"]:
                                args["text"] += "\n\n" + link
                            args["history_source_id"] = source_row["id"]
                        return args
                if name not in offered or name not in current:
                    raise ValueError("Инструмент недоступен. Уточни запрос или выбери доступное действие.")
                feature, tool = current[name]
                args = tool.arguments(args)
                if tool.confirm is not None:
                    ctx.request_cache.pop("proposal_targets", None)
                    await _check_manager(ctx, name, args)
                    if source_row:
                        ctx.request_cache["agent_source"] = source_row["id"]
                    preview = tool.preview(feature, ctx, args)
                    if not preview or len(preview) > 3500:
                        raise ValueError("Не удалось показать действие. Уточни запрос.")
                    return Proposal(name, args, preview, ctx.user_id, ctx.chat_id, monotonic() + CONFIRM_TTL,
                                    tuple(used), topic_of(ctx.message),
                                    ctx.request_cache.get("agent_source", ctx.message.id),
                                    ctx.request_cache.get("reply_target"),
                                    ctx.request_cache.get("proposal_targets", ()))
                used.add(name)
                progress.status = tool.status
                try:
                    with usage_scope(name):
                        data = await tool.func(feature, ctx, **args)
                finally:
                    progress.status = "Готовлю ответ…"
                if isinstance(data, (ImageRequest, GifResult)):
                    return data
                if isinstance(data, ChartReport):
                    # Only the trusted renderer can produce a final chart. Never send its bytes to the model.
                    return data
                if isinstance(data, AvatarPhoto):
                    if data.source_id not in sources.images:
                        sources.images[data.source_id] = data.jpeg
                        photo = jpeg_part(data.jpeg)
                    data = {"source_id": data.source_id, "type": "avatar"}
                observation = json.dumps(data, ensure_ascii=False, allow_nan=False)
                # read_messages budgets the whole transcript before encoding, preserving valid JSON.
                if name in ("read_messages", "search_messages"):
                    history_note = ""
                    if data["partial"]:
                        history_note = f"Прочитано сообщений: {data['returned']}. " + " ".join(data["limitations"]) + "\n\n"
                    if not data["returned"]:
                        authorized.clear()
                        web_mode = "disabled"
                    if ((name == "search_messages" or data["requested"] == 1) and data["returned"] == 1
                            and not data["partial"] and data["messages"][0].get("link")):
                        source_row = data["messages"][0]
                elif name == "transcribe_reply":
                    history_note = ""
                    web_mode = "disabled"
                    authorized.clear()
                elif len(observation) > 6000:
                    observation = observation[:6000] + "… (результат сокращён)"
            except ValueError as exc:
                observation = f"Ошибка параметров: {exc}"[:300]
            if error := publish_error():
                return {"text": error}
            if session:
                session.observe([{"type": "text", "text": observation}, photo] if photo else observation)
            else:
                result = "Результат инструмента:\n" + observation
                content = [{"type": "text", "text": result}, photo] if photo else result
                history.extend([("assistant", raw[:3000]), ("user", content)])
        return {"text": "Не удалось собрать ответ. Попробуй уточнить запрос."}

    async def _confirm(self, ctx, proposal, progress):
        key = token_hex(8)
        now = monotonic()
        self._pending = {k: p for k, p in self._pending.items() if p.expires > now}
        if len(self._pending) >= MAX_PENDING:
            self._pending.pop(next(iter(self._pending)))
        self._pending[key] = proposal
        cb = self.cb("airoute:confirm")
        keyboard = Keyboard.row(
            cb.button("✅ Выполнить", action="ok", initiator=ctx.user_id, key=key),
            cb.button("❌ Отмена", action="no", initiator=ctx.user_id, key=key),
        )
        await progress.finish(proposal.preview, keyboard=keyboard)

    @on_callback(
        "airoute:confirm",
        schema="<action:literal[ok|no]>|<initiator:int>|<key:str>",
        access=INITIATOR_ONLY,
    )
    async def on_confirm(self, ctx: FeatureContext, action: str, initiator: int, key: str):
        pending = self._pending.get(key)
        if pending is None or pending.expires <= monotonic():
            self._pending.pop(key, None)
            await ctx.toast("Запрос устарел")
            return
        if pending.user_id != ctx.user_id or initiator != ctx.user_id or pending.chat_id != ctx.chat_id:
            await ctx.toast("Подтверждение доступно только автору в исходном чате.")
            return

        del self._pending[key]  # Consume before the first await, including cancellation.
        if action != "ok":
            await ctx.edit("Отменено", markdown=False)
            return
        allowed = self._available(ctx)
        target = allowed.get(pending.name)
        msg = ctx.callback_query.message
        topic = topic_of(msg)
        ctx.request_cache["agent_source"] = pending.source
        ctx.request_cache["reply_target"] = pending.reply_target
        if target is None or topic != pending.topic or not set(pending.reads).issubset(allowed):
            await ctx.edit("Действие больше недоступно.", markdown=False)
            return
        feature, tool = target
        try:
            await _check_manager(ctx, pending.name, pending.args)
            if not {pending.name, *pending.reads}.issubset(self._available(ctx)):
                raise ValueError(ACCESS_CHANGED)
            if (tool.preview(feature, ctx, pending.args) != pending.preview
                    or ctx.request_cache.get("proposal_targets", ()) != pending.targets):
                raise ValueError("Данные изменились. Повтори запрос.")
            result = await tool.func(feature, ctx, **pending.args)
        except ValueError as exc:
            result = str(exc)
        except Exception:
            logger.exception("Confirmed tool %s failed", pending.name)
            result = "Не удалось подтвердить результат. Проверь состояние перед повтором."
        await ctx.edit(result, markdown=False)
