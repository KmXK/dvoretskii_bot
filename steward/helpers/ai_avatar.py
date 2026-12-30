"""Resolve a current Telegram profile picture for a single agent request."""
import asyncio
import logging
from dataclasses import dataclass, field

from steward.helpers.ai_address import is_original_request
from steward.helpers.ai_images import MAX_IMAGES, load_telegram_jpeg, same_topic
from steward.helpers.tg_update_helpers import local_reply

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AvatarPhoto:
    source_id: int
    jpeg: bytes = field(repr=False)


def _target(ctx, user):
    target = user.strip().casefold()
    if target == "me":
        return ctx.user_id
    if ctx.chat_id >= 0:
        raise ValueError("В личке можно посмотреть только свою аватарку. Используй me.")
    if target == "reply":
        reply = local_reply(ctx.message)
        if (not reply or not same_topic(ctx.message, reply) or reply.sender_chat or
                not reply.from_user or reply.from_user.is_bot or reply.from_user.id <= 0):
            raise ValueError("Ответь на сообщение участника в этой теме.")
        return reply.from_user.id
    if not target or target.lstrip("@+-").isdecimal():
        raise ValueError("Укажи имя, @username или ответь на сообщение участника.")
    matches = set()
    for member in ctx.repository.users_in_chat(ctx.chat_id):
        username = (member.username or "").casefold()
        if target.startswith("@"):
            if username and target == "@" + username:
                matches.add(member.id)
        elif any(value and value.casefold() == target for value in
                 (username, member.first_name, member.stand_name, *member.stand_aliases)):
            matches.add(member.id)
    if len(matches) != 1:
        raise ValueError("Не удалось однозначно определить участника. Уточни @username или ответь на его сообщение.")
    return matches.pop()


async def read_avatar(ctx, user):
    if not is_original_request(ctx) or (ctx.chat_id >= 0 and ctx.chat_id != ctx.user_id):
        raise ValueError("Попроси об аватарке от своего имени.")
    uid = _target(ctx, user)
    cache = ctx.request_cache.setdefault("avatar_photos", {})
    if uid in cache:
        return cache[uid]
    if len(cache) >= MAX_IMAGES:
        raise ValueError("За запрос можно посмотреть до трёх аватарок.")
    try:
        async with asyncio.timeout(10):
            # A local roster can outlive group membership. Never fall back to an old disk copy.
            if uid != ctx.user_id:
                member = await ctx.bot.get_chat_member(ctx.chat_id, uid)
                if member.status not in ("creator", "administrator", "member") and not (
                    member.status == "restricted" and member.is_member
                ):
                    raise ValueError("Пользователь не состоит в чате.")
            photos = await ctx.bot.get_user_profile_photos(uid, limit=1)
            if not photos.photos or not photos.photos[0]:
                raise ValueError("Нет видимой фотографии профиля.")
            jpeg = await load_telegram_jpeg(ctx.bot, photos.photos[0][-1].file_id)
    except Exception as exc:
        # File download exceptions may carry a token. Do not feed them back to the model.
        logger.info("Profile photo unavailable (%s)", type(exc).__name__)
        raise ValueError("Аватарка недоступна. Попроси прислать фото в чат.") from None
    # Telegram message IDs are positive. Temporary IDs only live for this turn.
    result = AvatarPhoto(-1 - len(cache), jpeg)
    cache[uid] = result
    return result
