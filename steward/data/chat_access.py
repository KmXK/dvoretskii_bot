"""Telegram grants last for one update. Delegations live in ChatSettings."""
from contextvars import ContextVar

from telegram.error import TelegramError

telegram_admin: ContextVar[tuple[int, int] | None] = ContextVar("telegram_admin", default=None)


async def can_manage(repo, bot, user_id: int, chat_id: int) -> bool:
    if repo.is_chat_admin(user_id, chat_id):
        return True
    if chat_id >= 0 or not bot or not user_id:
        return False
    try:
        # Telegram can list human administrators even when the bot is an ordinary member.
        admins = await bot.get_chat_administrators(chat_id)
    except TelegramError:
        return False
    return any(m.user.id == user_id and m.status in ("creator", "administrator") for m in admins)


def needs_telegram_admin(update, action, handlers):
    """Skip Telegram API calls for background traffic and ordinary commands."""
    if action == "callback":
        data = update.callback_query.data or ""
        return data.startswith(("settings:", "help:", "tunnel:", "rule:", "rules:", "settings_", "rule_"))
    if action != "chat":
        return False
    from steward.helpers.command_validation import command_token
    from steward.session.session_registry import try_get_session_handler

    token = command_token(update.effective_message)
    if not token:
        wizard = try_get_session_handler(update)
        return getattr(getattr(wizard, "_feature", wizard), "command", None) in ("settings", "help", "rules")
    command = token.partition("@")[0][1:].lower()
    if command in ("settings", "help", "tunnel", "rules", "rule"):
        return True
    return any(
        (getattr(h, "command", None) == command or command in getattr(h, "aliases", ())) and
        (h.only_for_chat_admin or any(sub.chat_admin for sub in getattr(h, "_subcommands", ())))
        for h in handlers
    )
