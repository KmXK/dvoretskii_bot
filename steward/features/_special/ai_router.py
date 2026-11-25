import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from time import time

from telegram import MessageEntity

from steward.bot.context import ChatBotContext
from steward.features.remind import describe_reminder, parse_reminder_request
from steward.framework import (
    Feature,
    FeatureContext,
    INITIATOR_ONLY,
    Keyboard,
    on_callback,
    on_message,
)
from steward.handlers.handler import Handler
from steward.helpers.ai import Model, OpenRouterModel, get_prompt, make_chat_query, make_openrouter_query
from steward.helpers.command_validation import ValidationArgumentsError
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.reminder_time import MINSK

logger = logging.getLogger(__name__)

ROUTER_PROMPT = get_prompt("router")

TRIGGERS = ["дворецкий", "уважаемый"]
MAX_PENDING = 100


@dataclass
class _PendingExecution:
    commands: list[str]
    context: ChatBotContext
    user_id: int
    created_at: float = field(default_factory=time)


_pending: dict[str, _PendingExecution] = {}


def _cleanup_pending():
    if len(_pending) <= MAX_PENDING:
        return
    entries = sorted(_pending.items(), key=lambda x: x[1].created_at)
    for key, _ in entries[: len(entries) - MAX_PENDING]:
        del _pending[key]


class AiRouterHandler(Feature):
    excluded_from_ai_router = True

    def __init__(self, handlers: list[Handler]):
        super().__init__()
        self._handlers = handlers

    @on_message
    async def route(self, ctx: FeatureContext) -> bool:
        chat_ctx = ctx.update and ChatBotContext(
            repository=ctx.repository,
            bot=ctx.bot,
            client=ctx.client,
            update=ctx.update,
            tg_context=ctx.tg_context,
            metrics=ctx.metrics,
            message=ctx.message,  # type: ignore[arg-type]
        )
        if ctx.message is None or not ctx.message.text:
            return False
        if ctx.message.text.startswith("/"):
            return False

        user_request, matched = self._extract_request(
            ctx.message.text, ctx.bot.username
        )
        if not matched and ctx.message.reply_to_message:
            reply_msg = ctx.message.reply_to_message
            # Реплай на текстовое сообщение бота → продолжение диалога,
            # реплай на медиа (тикток, голосовое, фото) → юзер комментирует
            # контент, бот не должен лезть с ответом.
            if (
                self._is_bot_message(reply_msg, ctx.bot)
                and not self._is_media_message(reply_msg)
            ):
                user_request = ctx.message.text
                matched = True
        if not matched or not user_request:
            return False

        if re.match(r"напомни(?:те)?\b", user_request, re.I):
            if await self._suggest_reminder(ctx, chat_ctx, user_request):
                return True

        reply_text = ""
        reply_context = ""
        if ctx.message.reply_to_message:
            reply_msg = ctx.message.reply_to_message
            parts = []
            sender_info = self._extract_sender_info(reply_msg)
            if sender_info:
                parts.append(f"Отправитель: {sender_info}")
            if reply_msg.text:
                reply_text = reply_msg.text
                parts.append(f"Текст: {self._restructure_debt_table(reply_text)}")
            reply_context = "\n".join(parts)

        if reply_text and "Кто кому должен" in reply_text:
            pay_commands = self._try_generate_pay_commands(user_request, reply_text)
            if pay_commands is not None:
                return await self._present_commands(ctx, chat_ctx, pay_commands)

        chat = ctx.update.effective_chat
        chat_id_for_caps = chat.id if chat else None
        commands_info, prompts_info = self._build_commands_info(ctx.user_id, chat_id_for_caps)
        prompt = ROUTER_PROMPT.format(commands=commands_info, prompts=prompts_info)

        check_limit("ai_router", 15, Duration.MINUTE)
        check_limit(
            "ai_router_user",
            5,
            30 * Duration.SECOND,
            name=str(ctx.user_id),
        )

        ai_input = user_request
        if reply_context:
            ai_input = f"Контекст сообщения: {reply_context}\n\nЗапрос: {user_request}"

        try:
            response = await make_chat_query(
                ctx.user_id,
                Model.SMART,
                [("user", ai_input)],
                prompt,
            )
        except Exception as e:
            logger.exception("AI router query failed (all providers): %s", e)
            return False

        response = response.strip().strip("`")
        if response.startswith("```"):
            response = re.sub(r"```\w*\n?", "", response).strip()

        commands: list[str] = []
        for line in response.split("\n"):
            stripped = line.strip()
            if stripped.startswith("/"):
                commands.append(stripped)
            elif commands and stripped:
                commands[-1] += "\n" + stripped

        if not commands:
            return await self._fallback_to_ai(chat_ctx, user_request)
        return await self._present_commands(ctx, chat_ctx, commands)

    async def _suggest_reminder(self, ctx: FeatureContext, chat_ctx: ChatBotContext, request: str) -> bool:
        if "remind" not in self._get_allowed_command_names(ctx.user_id, ctx.chat_id):
            await ctx.reply("Напоминания выключены в этом чате.")
            return True
        now = datetime.now(MINSK)
        prompt = (
            f"Сейчас в Минске {now:%Y-%m-%d %H:%M}, день недели ISO {now.isoweekday()} (пн=1). "
            "Преобразуй просьбу о напоминании в одну строку /remind <когда> <текст>. "
            "Для даты укажи ДД.ММ.ГГГГ ЧЧ:ММ, для интервала — 10m, 2h и т.п. "
            "Для повторов используй, например, /remind 9:00 x* пн-пт зарядка. "
            "Сохрани слова пользователя и цитаты в тексте. Отличай дату события от срока напоминания. "
            "Если просьба ссылается на сообщение, можно оставить текст пустым. "
            "Если нет срока, для календарной даты не указано время или просят несколько напоминаний, верни ?. "
            "Если просят также выполнить другую команду или просто ответить на вопрос, верни ROUTER. "
            "Отвечай только командой, знаком вопроса или ROUTER."
        )
        source = ctx.message.reply_to_message
        if source and re.fullmatch(r"напомни(?:те)?(?: мне)?[.!]?", request, re.I):
            source_text = source.text or source.caption
            if source_text:
                request += f"\nСообщение, о котором просят напомнить:\n{source_text}"
        try:
            response = await make_openrouter_query(
                ctx.user_id, OpenRouterModel.FAST, [("user", request)], prompt,
                max_tokens=1200, timeout_seconds=15,
            )
        except Exception:
            logger.warning("Reminder interpretation failed", exc_info=True)
            await ctx.reply("Сейчас не удалось разобрать фразу. Можно написать /remind завтра в 9 взять паспорт.")
            return True
        command = response.strip()
        if command == "ROUTER":
            return False
        name, _, args = command.partition(" ")
        try:
            if name != "/remind" or len(command) > 4096 or len(command.splitlines()) != 1:
                raise ValueError
            generator, text = parse_reminder_request(args, now, ctx.message.reply_to_message)
        except ValueError:
            await ctx.reply("Уточни, когда и о чём напомнить. Например, «Дворецкий, напомни завтра в 9 взять паспорт».")
            return True
        return await self._present_commands(
            ctx, chat_ctx, [command], reminder_preview=describe_reminder(generator, text),
        )

    async def _present_commands(
        self,
        ctx: FeatureContext,
        chat_ctx: ChatBotContext,
        commands: list[str],
        reminder_preview: str | None = None,
    ) -> bool:
        user_id = ctx.user_id
        chat = ctx.update.effective_chat
        chat_id_for_caps = chat.id if chat else None
        allowed = self._get_allowed_command_names(user_id, chat_id_for_caps)
        commands = [
            cmd
            for cmd in commands
            if cmd.split()[0].lstrip("/").split("@")[0].lower() in allowed
        ]
        if not commands:
            await ctx.reply("⛔ У вас нет прав для выполнения этих команд", markdown=False)
            return True
        key = uuid.uuid4().hex[:12]
        _pending[key] = _PendingExecution(
            commands=commands,
            context=chat_ctx,
            user_id=user_id,
        )
        _cleanup_pending()
        commands_text = "\n".join(
            f"```\n{cmd}\n```" if "\n" in cmd else f"`{cmd}`" for cmd in commands
        )
        cb = self.cb("airoute:confirm")
        keyboard = Keyboard.row(
            cb.button("✅ Напомнить" if reminder_preview else "✅ Выполнить", action="ok", initiator=user_id, key=key),
            cb.button("❌ Отмена", action="no", initiator=user_id, key=key),
        )
        if reminder_preview:
            await ctx.reply(f"🔔 Если подтвердить сейчас, напомню {reminder_preview}", keyboard=keyboard, markdown=False)
        else:
            await ctx.reply(f"🤖 {commands_text}", keyboard=keyboard)
        return True

    @on_callback(
        "airoute:confirm",
        schema="<action:literal[ok|no]>|<initiator:int>|<key:str>",
        access=INITIATOR_ONLY,
    )
    async def on_confirm(
        self,
        ctx: FeatureContext,
        action: str,
        initiator: int,
        key: str,
    ):
        pending = _pending.get(key)
        if pending is None:
            await ctx.toast("Запрос устарел")
            await ctx.delete_or_clear_keyboard()
            return
        if ctx.user_id != initiator:
            await ctx.toast("Только автор может подтвердить")
            return
        del _pending[key]
        if action == "no":
            await ctx.edit("❌ Отменено", markdown=False)
            return
        # action == "ok"
        await ctx.delete_or_clear_keyboard()
        pending_chat_id = (
            pending.context.message.chat_id if pending.context.message else None
        )
        for command in pending.commands:
            self._patch_message(pending.context.message, command)
            for handler in self._handlers:
                if handler is self:
                    continue
                if handler.only_for_admin and not self.repository.is_admin(pending.user_id):
                    continue
                if getattr(handler, "only_for_chat_admin", False) and not (
                    pending_chat_id is not None
                    and self.repository.is_chat_admin(pending.user_id, pending_chat_id)
                ):
                    continue
                try:
                    if hasattr(handler, "chat") and await handler.chat(pending.context):
                        break
                except ValidationArgumentsError:
                    continue
                except Exception as e:
                    logger.debug("Handler %s: %s", handler.__class__.__name__, e)

    @staticmethod
    def _extract_sender_info(message) -> str:
        origin = getattr(message, "forward_origin", None)
        if origin is not None:
            if hasattr(origin, "sender_user") and origin.sender_user:
                user = origin.sender_user
                if user.username:
                    return f"@{user.username} (id: {user.id})"
                name = user.first_name or ""
                if user.last_name:
                    name += f" {user.last_name}"
                return f"{name} (id: {user.id})"
            if hasattr(origin, "sender_user_name"):
                return origin.sender_user_name
        if message.from_user:
            user = message.from_user
            if user.username:
                return f"@{user.username} (id: {user.id})"
            name = user.first_name or ""
            if user.last_name:
                name += f" {user.last_name}"
            return f"{name} (id: {user.id})"
        return ""

    async def _fallback_to_ai(self, chat_ctx: ChatBotContext, user_request: str) -> bool:
        self._patch_message(chat_ctx.message, f"/ai {user_request}")
        for handler in self._handlers:
            if handler is self:
                continue
            try:
                if hasattr(handler, "chat") and await handler.chat(chat_ctx):
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    def _is_bot_message(message, bot) -> bool:
        if message.from_user and message.from_user.id == bot.id:
            return True
        origin = getattr(message, "forward_origin", None)
        if origin and hasattr(origin, "sender_user") and origin.sender_user:
            return origin.sender_user.id == bot.id
        return False

    @staticmethod
    def _is_video_message(message) -> bool:
        if getattr(message, "video", None) or getattr(message, "video_note", None):
            return True
        document = getattr(message, "document", None)
        mime_type = (getattr(document, "mime_type", "") or "").lower()
        return mime_type.startswith("video/")

    @staticmethod
    def _is_media_message(message) -> bool:
        """True для любого нетекстового сообщения — реплай на такое мы не
        трактуем как обращение к боту: юзер просто комментирует контент."""
        media_attrs = (
            "video", "video_note", "voice", "audio", "photo",
            "sticker", "animation", "document",
        )
        return any(getattr(message, a, None) for a in media_attrs)

    @staticmethod
    def _parse_debt_table(text: str) -> list[tuple[str, str, str]]:
        debts: list[tuple[str, str, str]] = []
        in_table = False
        for line in text.split("\n"):
            stripped = line.strip()
            if "Кто кому должен" in stripped:
                in_table = True
                continue
            if in_table:
                if "Должник" in stripped and "Кому" in stripped:
                    continue
                if stripped.startswith("-"):
                    continue
                if not stripped or stripped.startswith(("📊", "💸", "💳", "🔗", "/")):
                    in_table = False
                    continue
                parts = re.split(r"\s{2,}", stripped)
                if len(parts) >= 3:
                    debts.append((parts[0], parts[1], parts[2]))
        return debts

    @staticmethod
    def _try_generate_pay_commands(user_request: str, reply_text: str) -> list[str] | None:
        request_lower = user_request.lower().strip()
        pay_patterns = [
            r"^(\S+)\s+(?:всем\s+)?(?:заплатил|оплатил|рассчитался|отдал)",
            r"^(\S+)\s+(?:никому\s+)?(?:не\s+)?(?:больше\s+)?(?:не\s+)?должен",
            r"^(\S+)\s+(?:закрыл|погасил)",
        ]
        person = None
        for pattern in pay_patterns:
            m = re.search(pattern, request_lower)
            if m:
                person = m.group(1)
                break
        if not person:
            return None
        debts = AiRouterHandler._parse_debt_table(reply_text)
        if not debts:
            return None
        commands = []
        for debtor, creditor, amount_str in debts:
            if debtor.lower() == person:
                clean = amount_str.strip().replace(",", ".").replace("\u00a0", "").replace(" ", "")
                try:
                    amount = float(clean)
                    commands.append(f"/bill pay {debtor} {creditor} {amount:g}")
                except ValueError:
                    continue
        return commands if commands else None

    @staticmethod
    def _restructure_debt_table(text: str) -> str:
        if "Кто кому должен" not in text:
            return text
        lines = text.split("\n")
        result = []
        in_table = False
        for line in lines:
            stripped = line.strip()
            if "Кто кому должен" in stripped:
                in_table = True
                result.append(line)
                continue
            if in_table:
                if "Должник" in stripped and "Кому" in stripped:
                    continue
                if stripped.startswith("-"):
                    continue
                if not stripped or stripped.startswith(("📊", "💸", "💳", "🔗", "/")):
                    in_table = False
                    result.append(line)
                    continue
                parts = re.split(r"\s{2,}", stripped)
                if len(parts) >= 3:
                    result.append(f"{parts[0]} должен {parts[1]}: {parts[2]}")
                else:
                    result.append(line)
                continue
            result.append(line)
        return "\n".join(result)

    def _extract_request(self, text: str, bot_username: str | None) -> tuple[str, bool]:
        text_lower = text.lower()
        if bot_username and text_lower.startswith(f"@{bot_username.lower()}"):
            return text[len(bot_username) + 1:].strip(" ,:"), True
        for trigger in TRIGGERS:
            if text_lower.startswith(trigger):
                return text[len(trigger):].strip(" ,:"), True
        return "", False

    def _handler_visible(self, handler: Handler, user_id: int, chat_id: int | None) -> bool:
        if handler.only_for_admin and not self.repository.is_admin(user_id):
            return False
        if getattr(handler, "only_for_chat_admin", False) and not (
            chat_id is not None and self.repository.is_chat_admin(user_id, chat_id)
        ):
            return False
        if chat_id is None:
            return True
        from steward.features.registry import is_always_on
        if is_always_on(handler.__class__):
            return True
        cap = handler.capability
        if cap is None:
            return True
        return self.repository.is_capability_enabled(chat_id, handler.__class__)

    def _get_allowed_command_names(self, user_id: int, chat_id: int | None) -> set[str]:
        names: set[str] = set()
        for handler in self._handlers:
            if not self._handler_visible(handler, user_id, chat_id):
                continue
            h = handler.help()
            if h and h.startswith("/"):
                names.add(h.split()[0].lstrip("/").split("@")[0].lower())
        return names

    def _build_commands_info(self, user_id: int, chat_id: int | None) -> tuple[str, str]:
        helps = []
        prompts = []
        for handler in self._handlers:
            if not self._handler_visible(handler, user_id, chat_id):
                continue
            if getattr(handler, "excluded_from_ai_router", False):
                continue
            h = handler.help()
            if h:
                helps.append(h)
            p = handler.prompt()
            if p:
                prompts.append(p)
        helps.sort()
        return "\n".join(helps), "\n\n".join(prompts)

    @staticmethod
    def _patch_message(message, command: str):
        cmd_part = command.split()[0]
        entity = MessageEntity(
            type=MessageEntity.BOT_COMMAND,
            offset=0,
            length=len(cmd_part),
        )
        was_frozen = getattr(message, "_frozen", False)
        if was_frozen:
            object.__setattr__(message, "_frozen", False)
        message.text = command
        message.entities = (entity,)
        if was_frozen:
            object.__setattr__(message, "_frozen", True)

    def help(self):
        return None
