import asyncio
import logging
import re
from datetime import timedelta

from telegram.constants import MessageLimit
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError

from steward.framework import Button, Feature, FeatureContext, Keyboard, subcommand, text
from steward.helpers.tg_update_helpers import local_reply, message_text, split_long_message

logger = logging.getLogger(__name__)

_START_HINT = (
    ", не смог написать вам в личку. Чтобы получать такие сообщения, "
    "отправьте мне /start в личку."
)


def _notices(users):
    tags = []
    length = len(_START_HINT)
    for user in users:
        tag = f"@{user.username}" if user.username else text.mention(user.id, user.first_name or str(user.id))
        if tags and (len(tags) == 50 or length + len(tag) > MessageLimit.MAX_TEXT_LENGTH):
            yield text.join(text.join(*tags, sep=" "), _START_HINT)
            tags = []
            length = len(_START_HINT)
        tags.append(tag)
        length += len(tag) + 1
    if tags:
        yield text.join(text.join(*tags, sep=" "), _START_HINT)


def _dm_parts(source, body):
    author = source.sender_chat.title if source.sender_chat else source.from_user.full_name
    header = text.join("📢 ", text.bold(source.chat.title), "\n\n", text.bold(author))
    message = text.join(header, "\n", body)
    if len(message) <= MessageLimit.MAX_TEXT_LENGTH:
        return [message]
    # The global splitter counts raw HTML and can cut through an escaped character.
    return [header, *split_long_message(body)]


async def _send_part(bot, user_id, part, **options):
    try:
        await text.send_text(bot, user_id, part, **options)
    except RetryAfter as error:
        delay = error.retry_after
        await asyncio.sleep(delay.total_seconds() if isinstance(delay, timedelta) else delay)
        await text.send_text(bot, user_id, part, **options)


class DmAllFeature(Feature):
    command = "dmall"
    description = "Отправить сообщение всем участникам чата в личку"
    custom_help = "/dmall [текст] — отправить сообщение всем участникам чата в личку. Можно ответом на сообщение."

    @subcommand(re.compile(r".*", re.DOTALL))
    async def send(self, ctx: FeatureContext):
        message = ctx.message
        # An ordinary word can be a chat alias. Require an explicit command for mass DMs.
        if (message.forward_origin or message.sender_chat or not message.from_user or message.from_user.is_bot
                or getattr(ctx.tg_context, "alias_expanded", False) is True):
            return

        # Keep spaces and line breaks, including after /dmall@botname.
        body = message.text[message.entities[0].length:].strip()
        source = message if body else local_reply(message)
        if not source:
            return
        body = body or message_text(source)
        if not body.strip():
            return
        if message.chat.type not in ("group", "supergroup"):
            await ctx.reply("Эта команда работает только в групповых чатах.")
            return

        try:
            participants = await ctx.client.get_participants(ctx.chat_id)
        except Exception:
            logger.exception("Could not list /dmall participants for chat %s", ctx.chat_id)
            participants = None
        if participants is None or (getattr(participants, "total", None) or 0) > len(participants):
            await ctx.reply("Не смог получить список участников чата.")
            return
        users = [u for u in participants if u.id != ctx.user_id and not u.bot and not u.deleted]
        if not users:
            await ctx.reply("Тут некому писать, кроме тебя.")
            return

        parts = _dm_parts(source, body)
        markup = Keyboard.row(Button("Перейти к сообщению ↗", url=source.link)).to_markup() if source.link else None
        unreachable = []
        failed = 0
        for user in users:
            try:
                for index, part in enumerate(parts):
                    await _send_part(
                        ctx.bot, user.id, part, disable_web_page_preview=True,
                        protect_content=source.has_protected_content is True,
                        reply_markup=markup if index == len(parts) - 1 else None,
                    )
            except TelegramError as error:
                if isinstance(error, Forbidden) or (
                    isinstance(error, BadRequest) and "chat not found" in str(error).lower()
                ):
                    unreachable.append(user)
                else:
                    failed += 1

        if not unreachable and not failed:
            await ctx.reply("Разослал всем в лс", reply_to_message_id=message.message_id)
            return
        for notice in _notices(unreachable):
            await ctx.reply(
                notice, reply_to_message_id=message.message_id,
                keyboard=Keyboard.row(Button("Написать Дворецкому ↗", url=ctx.bot.link)),
            )
        if failed:
            noun = "участнику" if failed % 10 == 1 and failed % 100 != 11 else "участникам"
            await ctx.reply(
                f"Не удалось отправить сообщение ещё {failed} {noun}. Попробуй позже.",
                reply_to_message_id=message.message_id,
            )
