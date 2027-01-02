"""Select handlers before session dispatch. Isolated report replies are read-only."""
import logging
from dataclasses import dataclass
from enum import Enum, auto

from steward.bot.context import ChatBotContext
from steward.features._direct_model import model_request
from steward.features.admin_stats import AdminStatsFeature, agent_question
from steward.features.ban import BanEnforcerFeature
from steward.features.chat_collect import ChatCollectFeature
from steward.features.silence import SilenceEnforcerFeature
from steward.features.summarize import SummarizeFeature
from steward.handlers.handler import Handler
from steward.helpers.ai_address import mention_question
from steward.helpers.command_validation import command_token, validate_command_msg
from steward.session.session_registry import (
    deactivate_session,
    has_active_session_in_chat,
    try_get_session_handler,
)

logger = logging.getLogger(__name__)


class SessionResult(Enum):
    CONTINUE = auto()
    HANDLED = auto()
    WAIT_FOR_OWNER = auto()


@dataclass(frozen=True)
class Route:
    handlers: list[Handler]
    allow_session: bool

    async def dispatch_session(self, context, action, user_id, chat_id, allowed):
        if not self.allow_session:
            return SessionResult.CONTINUE
        active = try_get_session_handler(context.update) if user_id is not None else None
        if active is not None:
            if not allowed(active, user_id, chat_id):
                deactivate_session(context.update)
                logger.warning("Dropped session for non-admin user %s", user_id)
            elif hasattr(active, action) and await getattr(active, action)(context):
                return SessionResult.HANDLED
        elif action == "chat" and chat_id is not None and has_active_session_in_chat(chat_id):
            return SessionResult.WAIT_FOR_OWNER
        return SessionResult.CONTINUE


def select_route(context, action: str, handlers: list[Handler]) -> Route:
    if action != "chat" or not isinstance(context, ChatBotContext):
        return Route(handlers, True)
    if model_request(context) or mention_question(context) is not None:
        from steward.features._special.ai_router import AiRouterHandler

        target = AiRouterHandler
    elif agent_question(context.message, context.bot) is not None:
        target = SummarizeFeature if validate_command_msg(context.update, SummarizeFeature.command) else AdminStatsFeature
    else:
        return _ordinary_route(context, handlers)
    permitted = (SilenceEnforcerFeature, BanEnforcerFeature, target)
    return Route([handler for handler in handlers if isinstance(handler, permitted)], False)


def _ordinary_route(context: ChatBotContext, handlers: list[Handler]) -> Route:
    token = command_token(context.message)
    if not token:
        return Route(handlers, True)

    # Keep catalog order and session priority. A disabled, forwarded or
    # foreign-addressed command must never fall through to passive handlers.
    name = token[1:].partition("@")[0].lower()
    targets = [h for h in handlers if getattr(h, "command", None) == name or name in getattr(h, "aliases", ())]
    if not targets:
        return Route(handlers, True)
    if not validate_command_msg(context.update, name):
        targets = []
    monitors = (ChatCollectFeature, SilenceEnforcerFeature, BanEnforcerFeature)
    return Route([h for h in handlers if isinstance(h, monitors) or h in targets], True)
