import asyncio
import logging
from contextlib import nullcontext, suppress
from os import environ
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, unquote, urlparse

from pyrate_limiter import BucketFullException
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    ChosenInlineResultHandler,
    ContextTypes,
    ExtBot,
    InlineQueryHandler,
    MessageHandler,
    MessageReactionHandler,
    TypeHandler,
    filters,
)
from telethon import TelegramClient, connection
from telethon.errors import FloodWaitError

from steward.helpers.ai_usage import scope as usage_scope
from steward.bot.context import (
    BotActionContext,
    CallbackBotContext,
    ChatBotContext,
    ReactionBotContext,
)
from steward.avatar_watcher import AvatarWatcher
from steward.features.routing import SessionResult, select_route
from steward.features.ava_watch import GroupStoryCommand
from steward.birthday_checker import BirthdayChecker
from steward.joke_checker import JokeChecker
from steward.api.server import start_api_server
from steward.bot.delayed_action_handler import DelayedActionHandler
from steward.dynamic_rewards import DynamicRewardChecker, ensure_dynamic_rewards_exist
from steward.bot.inline_hints_updater import InlineHintsUpdater
from steward.data.repository import Repository
from steward.features.crypto import CryptoFeature
from steward.features.news import NewsFeature
from steward.handlers.handler import Handler
from steward.helpers.command_validation import ValidationArgumentsError, validate_command_msg
from steward.helpers.curse_debt import initialize_curse_debts, today_msk
from steward.helpers.tg_update_helpers import UnsupportedUpdateType, bot_usernames, get_from_user
from steward.metrics import ContextMetrics, MetricsEngine
from steward.session.session_registry import cleanup_stale_sessions

logger = logging.getLogger(__name__)


def _telethon_proxy() -> tuple[Any, type | None] | None:
    """Прокси для MTProto-соединения Telethon.

    Поддерживает два формата TELETHON_PROXY / DOWNLOAD_PROXY:
    - SOCKS5/SOCKS4/HTTP: `socks5://user:pass@host:port` — обычные прокси,
      возвращаем dict для python-socks, connection_class=None (Telethon
      использует ConnectionTcpFull по умолчанию).
    - MTProxy: `tg://proxy?server=...&port=...&secret=...` или
      `https://t.me/proxy?...` — родной Telegram-овский прокси,
      нужен ConnectionTcpMTProxyRandomizedIntermediate.

    SOCKS-прокси «общего назначения» нередко фильтруют raw-TCP к DC Telegram
    по IP — в таком случае MTProxy единственный рабочий вариант.
    """
    raw = environ.get("TELETHON_PROXY") or environ.get("DOWNLOAD_PROXY")
    if not raw:
        return None
    parsed = urlparse(raw)

    is_mtproxy_tg = parsed.scheme == "tg" and (
        parsed.netloc == "proxy" or parsed.path.lstrip("/") == "proxy"
    )
    is_mtproxy_https = (
        parsed.scheme in ("http", "https")
        and parsed.netloc == "t.me"
        and parsed.path.lstrip("/") == "proxy"
    )
    if is_mtproxy_tg or is_mtproxy_https:
        q = parse_qs(parsed.query)
        server = (q.get("server") or [None])[0]
        port_raw = (q.get("port") or [None])[0]
        secret = (q.get("secret") or [None])[0]
        if not server or not port_raw or not secret:
            logger.warning("MTProxy URL без server/port/secret: %s", raw)
            return None
        return (
            (server, int(port_raw), secret),
            connection.ConnectionTcpMTProxyRandomizedIntermediate,
        )

    if not parsed.hostname or not parsed.port:
        logger.warning("Не удалось разобрать прокси для Telethon: %s", raw)
        return None
    proxy_type = {
        "socks5": "socks5",
        "socks5h": "socks5",
        "socks4": "socks4",
        "http": "http",
        "https": "http",
    }.get((parsed.scheme or "socks5").lower(), "socks5")
    proxy: dict[str, Any] = {
        "proxy_type": proxy_type,
        "addr": parsed.hostname,
        "port": parsed.port,
        "rdns": True,
    }
    if parsed.username:
        proxy["username"] = unquote(parsed.username)
    if parsed.password:
        proxy["password"] = unquote(parsed.password)
    return (proxy, None)


async def _safe_post_action(func: Callable[[], Awaitable[Any]]) -> None:
    try:
        await func()
    except BadRequest as e:
        msg = str(e).lower()
        if "query is too old" in msg or "query id is invalid" in msg:
            return
        raise


class Bot:
    def __init__(
        self,
        handlers: list[Handler],
        repository: Repository,
        metrics: MetricsEngine,
    ):
        self.handlers = handlers
        self.repository = repository
        self.metrics = metrics

        self.hints_updater = InlineHintsUpdater(repository, handlers)
        self.session_ttl_seconds = int(environ.get("SESSION_TTL_SECONDS", "14400"))

        self.bot: ExtBot[None] = None  # type: ignore
        self.delayed_action_handler: DelayedActionHandler

        for handler in handlers:
            handler.repository = repository
            handler._all_handlers = handlers

    async def _retry_telethon(self, wait_seconds: int) -> None:
        while True:
            await asyncio.sleep(wait_seconds)
            try:
                await self.client.start(
                    bot_token=environ.get("TELEGRAM_BOT_TOKEN", "")
                )
                logger.info("Telethon подключён после FloodWait")
                return
            except FloodWaitError as error:
                wait_seconds = error.seconds
                logger.error(
                    "Telethon повторно ограничен на %s секунд",
                    wait_seconds,
                )
            except Exception:
                logger.exception("Не удалось повторно подключить Telethon")
                return

    async def _watch_usernames(self) -> None:
        previous = None
        while True:
            names = bot_usernames(self.bot)
            if names != previous:
                self.metrics.set("bot_telegram_active_usernames", {"bot": self.bot.username}, len(names))
                logger.info("Telegram bot has %d active usernames", len(names))
                previous = names

            await asyncio.sleep(300)
            try:
                await self.bot.get_me(read_timeout=5)
            except Exception as error:
                self.metrics.inc("bot_telegram_profile_refresh_errors_total", {"error": type(error).__name__})
                logger.warning("Cannot refresh Telegram bot profile (%s)", type(error).__name__)

    def start(
        self,
        token: str,
        drop_pending_updates: bool,
        local_server: str | None = None,
    ):
        applicationBuilder = (
            Application.builder()
            .token(token)
            .read_timeout(300)
            .write_timeout(300)
            .pool_timeout(300)
            .connect_timeout(300)
            .media_write_timeout(300)
        )

        if local_server:
            applicationBuilder = (
                applicationBuilder.base_url(local_server + "/bot")
                .base_file_url(local_server + "/file/bot")
            )
        else:
            proxy = environ.get("DOWNLOAD_PROXY")
            if proxy:
                applicationBuilder = (
                    applicationBuilder.proxy(proxy)
                    .get_updates_proxy(proxy)
                )

        from steward.bot.message_splitter import patch_send_message
        patch_send_message()

        application = applicationBuilder.concurrent_updates(True).build()
        self.bot = application.bot

        avatar_watcher = AvatarWatcher(self.repository, self.bot)
        avatar_task = None
        hints_task = None
        usernames_task = None
        for handler in self.handlers:
            handler.bot = self.bot
            if isinstance(handler, GroupStoryCommand):
                handler.watcher = avatar_watcher

        # A departure can be sent by the departing member. Do not collect it as presence.
        application.add_handler(MessageHandler(filters.StatusUpdate.LEFT_CHAT_MEMBER, self._member_left))
        application.add_handler(ChatMemberHandler(self._member_left, ChatMemberHandler.CHAT_MEMBER))
        application.add_handler(MessageHandler(filters.UpdateType.GUEST_MESSAGE, self._guest_message, block=False))
        application.add_handler(MessageHandler(filters.ALL, self._chat, block=False))
        application.add_handler(MessageReactionHandler(self._chat, block=False))
        application.add_handler(CallbackQueryHandler(self._callback, block=False))
        application.add_handler(InlineQueryHandler(self._inline_query, block=False))
        application.add_handler(
            ChosenInlineResultHandler(self._chosen_inline_result, block=False)
        )
        application.add_handler(
            ChatMemberHandler(self._my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER, block=False)
        )

        # Last in the default handler group so other update types keep their routes.
        crypto = next((h for h in self.handlers if isinstance(h, CryptoFeature)), None)
        if crypto:
            application.add_handler(TypeHandler(Update, crypto.widget_update, block=False))

        async def update_commands():
            try:
                await self.hints_updater.start(application.bot)
            except Exception as error:
                logger.warning("Command menu update failed (%s)", type(error).__name__)

        async def post_init(*_):
            from steward.bot.guest import initialize_guest_mode

            nonlocal avatar_task, hints_task, usernames_task
            await self.repository.migrate()
            await initialize_guest_mode(application.bot, self.repository, self.metrics, self.client)
            usernames_task = asyncio.create_task(self._watch_usernames())

            if await initialize_curse_debts(self.repository, self.metrics, today_msk()):
                await self.repository.save()

            from steward.features.fuck import migrate_legacy_fuck_assets
            if migrate_legacy_fuck_assets(self.repository):
                await self.repository.save()

            if ensure_dynamic_rewards_exist(self.repository):
                await self.repository.save()

            for handler in self.handlers:
                if init_coro := handler.init():  # type: ignore
                    await init_coro

            avatar_task = asyncio.create_task(avatar_watcher.run())
            # Per-chat menu updates can take longer than the lifetime of a guest query.
            hints_task = asyncio.create_task(update_commands())

            from steward.features.db import DbFeature
            try:
                await application.bot.send_message(
                    DbFeature.TARGET_CHAT_ID,
                    "♻️ Бот перезапущен",
                )
            except BaseException as e:
                logging.exception(e)

        async def post_stop(*_):
            for task in (hints_task, usernames_task):
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            for handler in self.handlers:
                if isinstance(handler, NewsFeature):
                    await handler.stop()
            if avatar_task:
                avatar_task.cancel()
                with suppress(asyncio.CancelledError):
                    await avatar_task

        application.post_init = post_init
        application.post_stop = post_stop

        client_kwargs: dict[str, Any] = {}
        telethon_proxy = _telethon_proxy()
        if telethon_proxy is not None:
            proxy, conn_cls = telethon_proxy
            client_kwargs["proxy"] = proxy
            if conn_cls is not None:
                client_kwargs["connection"] = conn_cls
                logger.info("Telethon идёт через MTProxy %s:%s", proxy[0], proxy[1])
            else:
                logger.info(
                    "Telethon идёт через прокси %s:%s",
                    proxy["addr"],
                    proxy["port"],
                )
        self.client = TelegramClient(
            environ.get("TELETHON_SESSION_PATH", ".steward_session"),
            api_id=int(environ.get("TELEGRAM_API_ID", "")),
            api_hash=environ.get("TELEGRAM_API_HASH", ""),
            **client_kwargs,
        )
        client_context: Any = self.client
        try:
            self.client.start(bot_token=environ.get("TELEGRAM_BOT_TOKEN", ""))
        except FloodWaitError as error:
            logger.error(
                "Telethon недоступен ещё %s секунд, запускаем Bot API без него",
                error.seconds,
            )
            asyncio.ensure_future(self._retry_telethon(error.seconds))
            client_context = nullcontext()

        with client_context:
            self.delayed_action_handler = DelayedActionHandler(
                self.repository,
                self.bot,
                self.client,
                self.metrics,
            )
            asyncio.ensure_future(self.delayed_action_handler.start())

            self.birthday_checker = BirthdayChecker(self.repository, self.bot)
            asyncio.ensure_future(self.birthday_checker.start())

            self.dynamic_reward_checker = DynamicRewardChecker(self.repository, self.metrics)
            asyncio.ensure_future(self.dynamic_reward_checker.start())

            self.joke_checker = JokeChecker(self.repository, self.bot, self.client)
            asyncio.ensure_future(self.joke_checker.start())

            api_port = int(environ.get("API_PORT", "8080"))
            asyncio.ensure_future(
                start_api_server(self.repository, self.metrics, api_port, self.bot, self.handlers)
            )

            application.run_polling(
                allowed_updates=list(dict.fromkeys([*Update.ALL_TYPES, "widget_query"])),
                drop_pending_updates=drop_pending_updates,
                close_loop=False,
            )

    def _empty_metrics(self) -> ContextMetrics:
        return ContextMetrics(self.metrics, {})

    async def _inline_query(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.inline_query
        if query is None:
            return

        from steward.bot.inline_ai import offer_question
        from steward.bot.inline_download import handle_inline_download

        user = query.from_user
        metrics = ContextMetrics(self.metrics, {
            "chat_id": "inline",
            "chat_name": "inline",
            "user_id": str(user.id),
            "user_name": user.username or user.first_name or str(user.id),
        })
        try:
            if await handle_inline_download(query, self.bot, metrics, self.repository):
                return
            await offer_question(query, metrics)
        except BaseException as e:
            logger.exception(e)
            return

    async def _chosen_inline_result(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chosen = update.chosen_inline_result
        if chosen is None:
            return

        from steward.bot.inline_ai import handle_chosen_question
        from steward.bot.inline_download import handle_chosen_inline_result

        try:
            if await handle_chosen_question(chosen, self.bot, client=getattr(self, "client", None)):
                return
            await handle_chosen_inline_result(chosen, self.bot, self.repository)
        except BaseException as e:
            logger.exception(e)

    async def _guest_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = update.guest_message
        if message is None:
            return

        from steward.bot.guest import handle_guest_message

        sender = message.from_user or message.sender_chat
        user_id = str(sender.id) if sender is not None else "unknown"
        user_name = (
            sender.username or sender.first_name or user_id
            if message.from_user is not None else "guest"
        )
        metrics = ContextMetrics(self.metrics, {
            "chat_id": "guest",
            "chat_name": "guest",
            "user_id": user_id,
            "user_name": user_name,
        })
        await handle_guest_message(
            self.bot, message, metrics, client=getattr(self, "client", None),
        )

    async def _chat(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        from steward.features.rule_media import capture_reply

        if await capture_reply(update, self.bot):
            return
        logging.info("Got update")
        if update.message is not None:
            ctx = ChatBotContext(
                self.repository,
                self.bot,
                self.client,
                update,
                context,
                self._empty_metrics(),
                update.message,
            )

            await self._action(
                ctx,
                "chat",
                None,
            )
        elif update.edited_message is not None:
            ctx = ChatBotContext(
                self.repository,
                self.bot,
                self.client,
                update,
                context,
                self._empty_metrics(),
                update.edited_message,
            )
            await self._action(ctx, "message_edited", None)
        elif update.message_reaction:
            ctx = ReactionBotContext(
                self.repository,
                self.bot,
                self.client,
                update,
                context,
                self._empty_metrics(),
                update.message_reaction,
            )

            await self._action(
                ctx,
                "reaction",
                None,
            )
        else:
            return False

    async def _callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.callback_query is None:
            logger.warning(f"invalid callback call: {update}")
            return False

        from steward.bot.inline_ai import handle_question_button
        from steward.bot.inline_download import handle_pending_inline_callback

        try:
            if await handle_pending_inline_callback(update.callback_query, self.bot):
                return
            if await handle_question_button(
                update.callback_query, self.bot, client=getattr(self, "client", None),
            ):
                return
        except BaseException as e:
            logger.exception(e)
            return

        ctx = CallbackBotContext(
            self.repository,
            self.bot,
            self.client,
            update,
            context,
            self._empty_metrics(),
            update.callback_query,
        )

        await self._action(
            ctx,
            "callback",
            lambda: ctx.callback_query.answer(),
        )

    async def _action(
        self,
        context: BotActionContext,
        action: str,
        func: Callable[[], Awaitable[Any]] | None,
    ):
        from steward.data.chat_access import can_manage, needs_telegram_admin, telegram_admin
        from steward.features.settings.service import initialize_group
        from steward.helpers.bill_activity import bill_activity_actor

        user = context.update.effective_user
        chat = context.update.effective_chat
        grant = None
        if chat and chat.id < 0:
            initialize_group(self.repository, chat.id)
            if user and needs_telegram_admin(context.update, action, self.handlers):
                if await can_manage(self.repository, context.bot, user.id, chat.id):
                    grant = (user.id, chat.id)
        admin_token = telegram_admin.set(grant)
        token = bill_activity_actor.set(user.id if user else None)
        try:
            with usage_scope(action, user.id if user else None, chat.id if chat else None):
                return await self._dispatch_action(context, action, func)
        finally:
            bill_activity_actor.reset(token)
            telegram_admin.reset(admin_token)

    async def _dispatch_action(
        self,
        context: BotActionContext,
        action: str,
        func: Callable[[], Awaitable[Any]] | None,
    ):
        update = context.update
        user_id: int | None = None

        stale_count = cleanup_stale_sessions(self.session_ttl_seconds)
        if stale_count > 0:
            logger.info("Cleaned %s stale session(s)", stale_count)

        try:
            user = get_from_user(update)
            chat = update.effective_chat
            chat_id = str(chat.id) if chat else "unknown"
            chat_name = (chat.title or chat.username or chat.first_name or chat_id) if chat else "unknown"
            user_id = user.id if user else None
            user_id_str = str(user_id) if user_id is not None else "unknown"
            user_name = (user.username or user.first_name or user_id_str) if user else "unknown"
            context.metrics = ContextMetrics(self.metrics, {
                "chat_id": chat_id,
                "chat_name": chat_name,
                "user_id": user_id_str,
                "user_name": user_name,
            })
            context.metrics.inc("bot_messages_total", {"action_type": action})
        except UnsupportedUpdateType:
            context.metrics = ContextMetrics(self.metrics, {})

        eff_chat = update.effective_chat
        chat_id_int = eff_chat.id if eff_chat else None

        route = select_route(context, action, self.handlers)

        try:
            outcome = await route.dispatch_session(context, action, user_id, chat_id_int, self._validate_admin)
            if outcome is SessionResult.HANDLED:
                self._count_group_usage(context, action)
                if func is not None:
                    await _safe_post_action(func)
                return
            if outcome is SessionResult.WAIT_FOR_OWNER:
                return
        except UnsupportedUpdateType:
            pass
        except BaseException as e:
            logger.exception(e)

        for handler in route.handlers:
            logging.debug(f"Try handler {handler}")
            try:
                if not self._validate_admin(handler, user_id, chat_id_int):
                    continue
                cap_check = self._capability_check(handler, context, action)
                if cap_check == "skip":
                    continue
                if cap_check == "disabled_reply":
                    await self._reply_capability_disabled(context, handler)
                    break
                with usage_scope(handler.__class__.__name__):
                    handled = hasattr(handler, action) and await getattr(handler, action)(context)
                if handled:
                    logging.debug(f"Used handler {handler}")
                    self.metrics.inc("bot_handler_calls_total", {"handler": handler.__class__.__name__})
                    self._count_group_usage(context, action)
                    if func is not None:
                        await _safe_post_action(func)
                    break
            except ValidationArgumentsError as e:
                logging.warning(f"Validation error: {e} {update.message}")
                help_msg = handler.help()
                if update.effective_message and help_msg:
                    await update.effective_message.reply_text(
                        "Использование: " + help_msg
                    )
                    break
            except BucketFullException as e:
                logging.warning(f"Rate limit exceeded: {e} {update.message}")
                if update.effective_message:
                    await update.effective_message.reply_text("Слишком много запросов")
            except BaseException as e:
                logging.exception(e)

    @staticmethod
    def _count_group_usage(context: BotActionContext, action: str) -> None:
        if action != "chat":
            return
        chat = context.update.effective_chat
        user = context.update.effective_user
        if chat and chat.type in ("group", "supergroup") and user and not user.is_bot:
            context.metrics.inc("bot_handled_group_messages_total")

    def _validate_admin(self, handler: Handler, user_id: int | None, chat_id: int | None = None):
        if handler.only_for_admin:
            return user_id is not None and self.repository.is_admin(user_id)
        if getattr(handler, "only_for_chat_admin", False):
            return (
                user_id is not None
                and chat_id is not None
                and self.repository.is_chat_admin(user_id, chat_id)
            )
        return True

    def _capability_check(
        self,
        handler: Handler,
        context: "BotActionContext",
        action: str,
    ) -> str:
        """Return 'ok' if handler may run, 'skip' to silently bypass,
        or 'disabled_reply' to respond «функция выключена»."""
        from steward.features.registry import is_always_on

        if is_always_on(handler.__class__):
            return "ok"
        chat = context.update.effective_chat
        if chat is None:
            return "ok"
        cap = handler.capability
        if cap is None:
            return "ok"
        if self.repository.is_capability_enabled(chat.id, handler.__class__):
            return "ok"
        # capability is disabled — figure out if this is a slash-command invocation
        if action == "chat":
            msg = context.update.effective_message
            command = getattr(handler, "command", None)
            if command and msg and msg.text:
                aliases = getattr(handler, "aliases", ()) or ()
                names = [command, *aliases]
                if validate_command_msg(context.update, names):
                    return "disabled_reply"
        return "skip"

    async def _reply_capability_disabled(self, context: "BotActionContext", handler: Handler):
        msg = context.update.effective_message
        if msg is None:
            return
        try:
            from steward.features.registry import feature_slug
            await msg.reply_text("Функция выключена в этом чате.", reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("Настройки функции", callback_data=f"settings:card|{feature_slug(type(handler))}|direct")
            ]]))
        except BaseException as e:
            logging.exception(e)

    async def _member_left(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.chat_member is not None:
            member = update.chat_member.new_chat_member
            if member.status not in ("left", "kicked") and not (
                member.status == "restricted" and not member.is_member
            ):
                return
            user_id = member.user.id
        else:
            user_id = update.message.left_chat_member.id
        chat_id = update.effective_chat.id
        changed = False
        for user in self.repository.db.users:
            if user.id == user_id and chat_id in (user.chat_ids or []):
                user.chat_ids.remove(chat_id)
                changed = True
        for settings in self.repository.db.chat_settings:
            if settings.chat_id != chat_id:
                continue
            if user_id in settings.chat_admins:
                settings.chat_admins.discard(user_id)
                changed = True
            if user_id in settings.news_subscribers:
                settings.unsubscribe_news(user_id)
                changed = True
        if changed:
            await self.repository.save()

    async def _my_chat_member(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        from steward.features.settings.service import initialize_group

        cmu = update.my_chat_member
        if cmu is None:
            return
        new = cmu.new_chat_member
        old = cmu.old_chat_member
        bot_joined = (
            new is not None
            and new.status in ("member", "administrator")
            and (old is None or old.status in ("left", "kicked"))
        )
        if not bot_joined:
            return
        chat_id = cmu.chat.id
        if chat_id >= 0 or not initialize_group(self.repository, chat_id):
            return
        await self.repository.save()
        greeting = (
            "Привет! Обычные команды уже доступны в /help. "
            "Администраторы группы могут включить автоматические действия и другие функции."
        )
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "⚙ Открыть настройки",
                callback_data=f"settings:root|{chat_id}",
            )
        ]])
        try:
            await self.bot.send_message(chat_id, greeting, reply_markup=kb)
        except BaseException as e:
            logging.exception(e)
