"""Private Telegram handoff for a Mini App draft. No client-supplied Telegram file IDs."""

import secrets
from dataclasses import dataclass, field
from time import monotonic

from telegram import ReactionTypeEmoji

from steward.data.models.rule import Response
from steward.framework import Button, Keyboard
from steward.framework.text import send_text
from steward.helpers.webapp import get_webapp_deep_link

TYPES = {
    "photo": "Фото",
    "video": "Видео",
    "audio": "Аудио",
    "animation": "GIF",
    "sticker": "Стикер",
    "voice": "Голосовое",
    "video_note": "Кружок",
    "document": "Файл",
}


@dataclass
class Draft:
    user: int
    chat: int
    expires: float = field(default_factory=lambda: monotonic() + 3600)
    attachments: dict[str, Response] = field(default_factory=dict)
    prompt: int = 0
    kind: str = ""
    form: dict | None = None
    received: list[str] = field(default_factory=list)

    def attach(self, response):
        key = secrets.token_hex(12)
        self.attachments[key] = response
        return describe(response, token=key)


drafts: dict[str, Draft] = {}


def prune():
    now = monotonic()
    for key in [k for k, d in drafts.items() if d.expires <= now]:
        del drafts[key]


def describe(response, **ref):
    if response.text is not None:
        return {"text": response.text, "weight": response.probability}
    label = (
        f"Реакция {response.reaction_emoji}"
        if response.reaction_emoji
        else TYPES.get(response.media_type, "Сообщение Telegram")
    )
    return dict(
        ref, label=label, media=response.media_type, caption=response.caption, weight=response.probability
    )


def from_message(msg):
    for kind in TYPES:
        item = getattr(msg, kind, None)
        if item:
            if kind == "photo":
                item = item[-1]
            return Response(
                msg.chat_id,
                msg.message_id,
                0,
                media_type=kind,
                file_id=item.file_id,
                caption=msg.caption or "",
            )
    return None


async def send_media(bot, chat, response, reply_to=None):
    kind = response.media_type
    if kind not in TYPES:
        raise ValueError("Неизвестный тип вложения")
    kwargs = {"reply_to_message_id": reply_to}
    if response.caption and kind not in ("sticker", "video_note"):
        kwargs["caption"] = response.caption
    return await getattr(bot, f"send_{kind}")(chat, response.file_id, **kwargs)


def return_button(bot, chat, key):
    link = get_webapp_deep_link(bot, f"rules_{chat}_{key}")
    return Keyboard.row(Button("Вернуться к правилу", url=link)).to_markup()


async def capture_reply(update, bot):
    if not drafts or not update.effective_chat or update.effective_chat.type != "private":
        return False
    reaction, msg = update.message_reaction, update.message
    if reaction:
        user, mid = reaction.user, reaction.message_id
    elif msg and msg.reply_to_message:
        user, mid = msg.from_user, msg.reply_to_message.message_id
    else:
        return False
    if not user or user.id != update.effective_chat.id:
        return False
    prune()
    for key, draft in drafts.items():
        if not mid or draft.user != user.id or draft.prompt != mid:
            continue
        if reaction and draft.kind == "reaction":
            emoji = next((r.emoji for r in reaction.new_reaction if isinstance(r, ReactionTypeEmoji)), None)
            if not emoji:
                return False
            answer = Response(0, 0, 0, reaction_emoji=emoji)
            draft.prompt = 0
        elif msg and draft.kind == "media":
            answer = from_message(msg)
            if not answer:
                await send_text(bot, user.id, "Ответьте на запрос бота файлом или стикером.")
                return True
        else:
            return False
        if len(draft.attachments) >= 50:
            await send_text(bot, user.id, "Лимит вложений для черновика исчерпан.")
            return True
        draft.received.append(draft.attach(answer)["token"])
        await send_text(
            bot,
            user.id,
            "Добавлено в черновик · " + describe(answer)["label"],
            reply_markup=return_button(bot, draft.chat, key),
        )
        return True
    return False
