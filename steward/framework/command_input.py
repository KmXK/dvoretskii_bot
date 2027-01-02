"""Telegram content available to every slash command. No file downloads here."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from telegram import Chat, Message, User
from telethon.tl.custom import Message as HistoryMessage

from steward.helpers.command_validation import caption_token
from steward.helpers.media import album_messages, picture
from steward.helpers.tg_update_helpers import local_reply, message_text

if TYPE_CHECKING:
    from steward.framework.types import FeatureContext


@dataclass(frozen=True)
class Attachment:
    """A standalone Bot API message or one ordered member of a Telethon album."""

    message_id: int
    source: Message | HistoryMessage
    caption: str


@dataclass(frozen=True)
class MessageContent:
    message: Message
    text: str
    attachments: tuple[Attachment, ...] = ()

    @property
    def message_id(self) -> int:
        return self.message.message_id

    @property
    def full_text(self) -> str:
        """Include sibling captions for display, never for argument parsing."""
        if len(self.attachments) > 1:
            return "\n".join(a.caption for a in self.attachments if a.caption)
        return self.text

    @property
    def author(self) -> User | Chat | None:
        return self.message.sender_chat or self.message.from_user

    @property
    def protected(self) -> bool:
        return self.message.has_protected_content is True

    @property
    def message_ids(self) -> list[int]:
        return [a.message_id for a in self.attachments] or [self.message.message_id]


def album_has_command(album) -> bool:
    """Also protect uncaptioned siblings from automatic forwarding."""
    return any(caption_token(item.raw_text) for item in album)


class AlbumUnavailable(Exception):
    pass


class ConflictingAlbumCommands(Exception):
    pass


async def _part(
    ctx: "FeatureContext", message: Message, body: str, sibling_body: Callable[[str, str], str] | None = None,
) -> MessageContent | None:
    group = getattr(message, "media_group_id", None)
    if not isinstance(group, str) or not group:
        # A text message with a link preview is still just text.
        attachments = ()
        if not message.text and getattr(message, "effective_attachment", None):
            attachments = (Attachment(message.message_id, message, body),)
        return MessageContent(message, body, attachments)

    try:
        album = await album_messages(ctx.client, ctx.chat_id, message.message_id)
    except Exception as exc:
        raise AlbumUnavailable from exc

    items = []
    for item in album:
        caption = item.raw_text or ""
        if item.id == message.message_id:
            caption = body
        elif sibling_body and (token := caption_token(caption)):
            if item.id < message.message_id:
                return None  # Only the first command-bearing update runs.
            caption = sibling_body(token, caption[len(token):].strip())
        items.append(Attachment(item.id, item, caption))
    return MessageContent(message, body, tuple(items))


@dataclass(frozen=True)
class CommandInput:
    current: MessageContent
    reply: MessageContent | None = None

    @classmethod
    async def resolve(
        cls, ctx: "FeatureContext", body: str, sibling_body: Callable[[str, str], str],
    ) -> "CommandInput | None":
        """Resolve album references after authorization. Never interpret a reply as a command."""
        reply = local_reply(ctx.message)
        original = await _part(ctx, reply, message_text(reply)) if reply else None
        current = await _part(ctx, ctx.message, body, sibling_body)
        return cls(current, original) if current is not None else None

    @property
    def sources(self) -> tuple[MessageContent, ...]:
        """Prefer the user's upload when looking for one compatible file."""
        return (self.current, self.reply) if self.reply else (self.current,)

    def first_image(self) -> Message | None:
        return next((part.message for part in self.sources if picture(part.message)), None)

    @property
    def parts(self) -> tuple[MessageContent, ...]:
        """Original then comment, omitting empty parts for relays and broadcasts."""
        return tuple(p for p in reversed(self.sources) if p.attachments or p.text.strip())

    @property
    def attachments(self) -> tuple[Attachment, ...]:
        return tuple(a for p in self.parts for a in p.attachments)

    @property
    def empty(self) -> bool:
        return not self.parts
