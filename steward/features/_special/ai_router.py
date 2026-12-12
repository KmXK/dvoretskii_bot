"""Run explicit feature tools for a DM, addressed request or dialogue follow-up."""
import asyncio
import json
import logging
import re
from dataclasses import dataclass
from secrets import token_hex
from time import monotonic

from steward.features.admin_stats import agent_question, deliver_stats
from steward.features.ai import AIFeature, ask_streaming
from steward.features.remind import RemindFeature
from steward.features.reminder_dialogue import SUMMARY_REQUEST
from steward.framework import (
    INITIATOR_ONLY, Feature, FeatureContext, Keyboard, on_callback, on_message,
)
from steward.handlers.handler import Handler
from steward.helpers.agent_protocol import parse_action
from steward.helpers.ai import Model, get_prompt, make_text_query, uses_openai_functions
from steward.helpers.ai_address import BUTLER_ADDRESS, is_direct_request
from steward.helpers.ai_context import remember_ai_reply
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.openai_provider import FunctionSession, function_schema
from steward.helpers.tg_streaming import typing_status
from steward.helpers.tg_update_helpers import get_from_user, local_reply

logger = logging.getLogger(__name__)
ROUTER_PROMPT = get_prompt("router")
MAX_STEPS = 6
MAX_PENDING = 100
CONFIRM_TTL = 300
CONTROLS = {
    "chat": "Передать обычную беседу, поиск или работу с текстом разговорной модели.",
    "answer": "Короткий ответ по данным или уточняющий вопрос, до 3500 символов.",
}


def _functions(tools, controls):
    schemas = [function_schema(t.name, t.description, t.parameters()) for _, t in tools.values()]
    for name in controls:
        properties = {"text": {"type": "string"}} if name == "answer" else {}
        schemas.append(function_schema(name, CONTROLS[name], properties))
    return schemas


def _json_prompt(tools, controls):
    lines = [ROUTER_PROMPT, 'Верни один объект JSON без разметки. Поле "tool" содержит имя, остальные поля — аргументы.']
    lines.extend(t.describe() for _, t in tools.values())
    for name in controls:
        args = {"text": "..."} if name == "answer" else {}
        lines.append(json.dumps({"tool": name, **args}) + " — " + CONTROLS[name])
    return "\n".join(lines)


@dataclass(frozen=True)
class Proposal:
    name: str
    args: dict
    preview: str
    user_id: int
    chat_id: int
    expires: float


def _request(message, question):
    reply = local_reply(message)
    if not reply:
        return question
    origin = getattr(reply, "forward_origin", None)
    sender = getattr(origin, "sender_user", None) or reply.from_user
    author = getattr(origin, "sender_user_name", None)
    if not author and sender:
        author = f"@{sender.username}" if sender.username else sender.first_name
    quote = {"автор": author, "текст": (reply.text or reply.caption or "")[:4000]}
    return f"Цитата: {json.dumps(quote, ensure_ascii=False)}\nЗапрос: {question}"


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
        question = agent_question(ctx.message, ctx.bot)
        if question is not None:
            return await deliver_stats(ctx, question)
        text = ctx.message.text or ctx.message.caption or ""
        address = BUTLER_ADDRESS.match(text)
        if address:
            return await self.respond(ctx, text[address.end():].strip())

        # Commands, sessions, personas and other message handlers have first refusal.
        question = (ctx.message.text or "").strip()
        if not question or question.startswith("/") or not is_direct_request(ctx.message):
            return False
        if not ctx.repository.is_capability_enabled(ctx.chat_id, AIFeature):
            return False
        return await self.respond(ctx, question)

    async def respond(self, ctx: FeatureContext, question: str) -> bool:
        if not question:
            await self._reply(ctx, "Слушаю.")
            return True

        # The existing reminder dialogue owns poster parsing, drafts and confirmations.
        summary = SUMMARY_REQUEST.fullmatch(question)
        if summary or re.match(r"напомни(?:те)?\b", question, re.I):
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
        if not ctx.message.text:
            return False

        check_limit("ai_router", 15, Duration.MINUTE)
        check_limit("ai_router_user", 5, 30 * Duration.SECOND, name=str(ctx.user_id))
        request = _request(ctx.message, question)
        try:
            async with asyncio.timeout(60), typing_status(ctx.message):
                decision = await self._plan(ctx, request)
        except Exception:
            logger.exception("Agent request failed")
            await ctx.reply("Не удалось обработать обращение. Попробуй чуть позже.", markdown=False)
            return True

        if isinstance(decision, Proposal):
            await self._confirm(ctx, decision)
        elif decision == "chat":
            await ask_streaming(ctx, question)
        else:
            await self._reply(ctx, decision["text"])
        return True

    async def _reply(self, ctx, text):
        sent = await ctx.reply(text, markdown=False)
        await remember_ai_reply(ctx, sent, "ai")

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

    async def _plan(self, ctx, question):
        session = FunctionSession(ctx.user_id, question) if uses_openai_functions() else None
        history = [("user", question)]
        used = set()
        for _ in range(MAX_STEPS):
            offered = self._available(ctx)
            controls = ("answer",) if used else ("answer", "chat")
            if session:
                call = await session.next_call(ROUTER_PROMPT, _functions(offered, controls))
            else:
                prompt = _json_prompt(offered, controls)
                raw = await make_text_query(ctx.user_id, Model.SMART, history, prompt, provider_timeout=20)
                if not isinstance(raw, str):
                    return {"text": "Не удалось прочитать ответ модели. Попробуй позже."}
            current = self._available(ctx)
            if not used.issubset(current):
                return {"text": "Доступ к данным изменился. Повтори запрос."}
            try:
                name, args = call if session else parse_action(raw)
                if name == "chat" and not used and not args:
                    return name
                if name == "answer" and args.keys() == {"text"} and isinstance(args["text"], str):
                    if args["text"].strip() and len(args["text"]) <= 3500:
                        return args
                if name not in offered or name not in current:
                    raise ValueError("Инструмент недоступен. Уточни запрос или выбери доступное действие.")
                feature, tool = current[name]
                args = tool.arguments(args)
                if tool.confirm is not None:
                    preview = tool.preview(feature, ctx, args)
                    if not preview or len(preview) > 3500:
                        raise ValueError("Не удалось показать действие. Уточни запрос.")
                    return Proposal(name, args, preview, ctx.user_id, ctx.chat_id, monotonic() + CONFIRM_TTL)
                used.add(name)
                data = await tool.func(feature, ctx, **args)
                observation = json.dumps(data, ensure_ascii=False, allow_nan=False)
                if len(observation) > 6000:
                    observation = observation[:6000] + "… (результат сокращён)"
            except ValueError as exc:
                observation = f"Ошибка параметров: {exc}"[:300]
            if used and not used.issubset(self._available(ctx)):
                return {"text": "Доступ к данным изменился. Повтори запрос."}
            if session:
                session.observe(observation)
            else:
                history.extend([("assistant", raw[:3000]), ("user", "Результат инструмента:\n" + observation)])
        return {"text": "Не удалось собрать ответ. Попробуй уточнить запрос."}

    async def _confirm(self, ctx, proposal):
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
        await ctx.reply(proposal.preview, keyboard=keyboard, markdown=False)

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
        target = self._available(ctx).get(pending.name)
        if target is None:
            await ctx.edit("Действие больше недоступно.", markdown=False)
            return
        feature, tool = target
        try:
            if tool.preview(feature, ctx, pending.args) != pending.preview:
                raise ValueError("Данные изменились. Повтори запрос.")
            result = await tool.func(feature, ctx, **pending.args)
        except ValueError as exc:
            result = str(exc)
        except Exception:
            logger.exception("Confirmed tool %s failed", pending.name)
            result = "Не удалось подтвердить результат. Проверь состояние перед повтором."
        await ctx.edit(result, markdown=False)
