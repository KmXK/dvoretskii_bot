import logging
import re

from telegram import MessageEntity, Update

from steward.data.repository import Repository
from steward.helpers.tg_update_helpers import get_from_user, matches_command

logger = logging.getLogger(__name__)


def validate_arguments(
    argument_string: str,
    argument_regex: str | re.Pattern,
) -> dict[str, str] | None:
    if isinstance(argument_regex, str):
        argument_regex = re.compile(argument_regex)
    match = argument_regex.fullmatch(argument_string.strip())

    logger.debug(
        "validate_arguments result (%s on template %s): %s",
        match,
        argument_string,
        argument_regex.pattern,
    )

    if match is None:
        return None

    return {k: v.strip() if v is not None else v for k, v in match.groupdict().items()}


class ValidationArgumentsError(BaseException):
    pass


_CAPTION_COMMAND = re.compile(r"^/[a-zA-Z0-9_]+(?:@[a-zA-Z0-9_]+)?(?=\s|$)")
_QUOTED = {"code", "pre", "blockquote", "expandable_blockquote"}


def caption_token(caption: str | None) -> str | None:
    """Some Telegram captions arrive without bot_command entities."""
    if isinstance(caption, str) and (match := _CAPTION_COMMAND.match(caption)):
        return match[0]
    return None


def command_token(message) -> str | None:
    """Recognize only the command on this message, including its optional @target."""
    body = message.text or message.caption
    if not isinstance(body, str) or not body.startswith("/"):
        return None
    entities = message.entities if message.text else message.caption_entities
    if any(e.offset == 0 and e.type in _QUOTED for e in entities or ()):
        return None
    if message.text:
        for entity in entities or ():
            if entity.offset == 0 and entity.type == MessageEntity.BOT_COMMAND:
                return body[:entity.length]
        return None
    return caption_token(body)


def command_body(message, commands: list[str]) -> str | None:
    """Return the raw argument tail, including line breaks. Empty is a valid invocation."""
    token = command_token(message)
    if not token or (not message.text and message.forward_origin):
        return None
    if not any(matches_command(token, f"/{cmd}", message.get_bot()) for cmd in commands):
        return None
    return (message.text or message.caption)[len(token):].strip()


def validate_command_msg(update: Update, command: str | list[str]) -> bool:
    message = update.effective_message
    return bool(message and command_body(message, [command] if isinstance(command, str) else command) is not None)


def validate_admin(update: Update, repository: Repository):
    from_user = get_from_user(update)
    return from_user and repository.is_admin(from_user.id)
