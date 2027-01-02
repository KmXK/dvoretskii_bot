import asyncio
import logging
import re
from datetime import timedelta

from telegram.constants import MessageLimit
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError

from steward.framework import Button, Feature, FeatureContext, Keyboard, on_message, subcommand, text
from steward.helpers.media import album_messages
from steward.helpers.tg_update_helpers import local_reply, matches_command, message_text, split_long_message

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


def _caption_body(caption, bot):
    if not caption or not caption.startswith("/"):
        return None
    token = caption.split(maxsplit=1)[0]
    if matches_command(token, "/dmall", bot):
        return caption[len(token):].strip()
    return None


async def _prepare(ctx, entries):
    """Resolve albums once before delivery. Only the first command in an album sends it."""
    attachments = set()
    sections = []
    for source, body in entries:
        if not source.text and source.effective_attachment:
            attachments.add(source.message_id)
            if source.media_group_id:
                album = await album_messages(ctx.client, ctx.chat_id, source.message_id)
                captions = []
                for item in album:
                    attachments.add(item.id)
                    caption = body if item.id == source.message_id else item.raw_text
                    if source is ctx.message and item.id != source.message_id:
                        comment = _caption_body(caption, ctx.bot)
                        if comment is not None:
                            if item.id < source.message_id:
                                return None
                            caption = comment
                    if caption:
                        captions.append(caption)
                body = "\n".join(captions)
        sections.append((source, body))
    return _dm_parts(sections), sorted(attachments)


def _dm_parts(entries):
    parts = []
    for source, body in entries:
        author = source.sender_chat.title if source.sender_chat else source.from_user.full_name
        header = text.bold(author)
        if not parts:
            header = text.join("📢 ", text.bold(source.chat.title), "\n\n", header)
        block = text.join(header, "\n", body) if body else header
        if len(parts) == 1 and len(parts[0]) + 2 + len(block) <= MessageLimit.MAX_TEXT_LENGTH:
            parts[0] = text.join(parts[0], block, sep="\n\n")
        elif len(block) <= MessageLimit.MAX_TEXT_LENGTH:
            parts.append(block)
        else:
            # The global splitter counts raw HTML and can cut through an escaped character.
            parts.extend([header, *split_long_message(body)])
    return parts


async def _with_retry(send, *args, **options):
    try:
        return await send(*args, **options)
    except RetryAfter as error:
        delay = error.retry_after
        await asyncio.sleep(delay.total_seconds() if isinstance(delay, timedelta) else delay)
        return await send(*args, **options)


class DmAllFeature(Feature):
    command = "dmall"
    description = "Отправить сообщение всем участникам чата в личку"
    custom_help = (
        "/dmall [текст] — отправить сообщение всем участникам чата в личку. "
        "Если ответить на сообщение, отправлю его вместе с твоим комментарием. "
        "Чтобы добавить свои файлы, напиши /dmall в подписи. Вложения отправлю из обоих сообщений."
    )

    @on_message
    async def caption_command(self, ctx: FeatureContext) -> bool:
        comment = _caption_body(ctx.message.caption, ctx.bot)
        if comment is None:
            return False
        if any(e.offset == 0 and e.type in ("code", "pre", "blockquote", "expandable_blockquote")
               for e in ctx.message.caption_entities):
            return False
        await self._send(ctx, comment)
        return True

    @subcommand(re.compile(r".*", re.DOTALL))
    async def send(self, ctx: FeatureContext):
        # Keep spaces and line breaks, including after /dmall@botname.
        await self._send(ctx, ctx.message.text[ctx.message.entities[0].length:].strip())

    async def _send(self, ctx: FeatureContext, comment: str):
        message = ctx.message
        # An ordinary word can be a chat alias. Require an explicit command for mass DMs.
        if (message.forward_origin or message.sender_chat or not message.from_user or message.from_user.is_bot
                or getattr(ctx.tg_context, "alias_expanded", False) is True):
            return

        reply = local_reply(message)
        entries = []
        if reply:
            original = message_text(reply)
            if original.strip() or reply.effective_attachment:
                entries.append((reply, original))
        if comment or (not message.text and message.effective_attachment):
            entries.append((message, comment))
        if not entries:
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

        try:
            prepared = await _prepare(ctx, entries)
        except Exception:
            logger.exception("Could not resolve /dmall attachments for chat %s", ctx.chat_id)
            await ctx.reply("Не смог получить все вложения. Ничего не разослал.")
            return
        if prepared is None:
            return
        parts, attachments = prepared
        link = (reply or message).link
        markup = Keyboard.row(Button("Перейти к сообщению ↗", url=link)).to_markup() if link else None
        protected = any(source.has_protected_content is True for source, _ in entries)
        unreachable = []
        failed = 0
        incomplete = 0
        for user in users:
            try:
                for index, part in enumerate(parts):
                    await _with_retry(
                        text.send_text, ctx.bot, user.id, part, disable_web_page_preview=True,
                        protect_content=protected,
                        reply_markup=markup if index == len(parts) - 1 else None,
                    )
            except TelegramError as error:
                if isinstance(error, Forbidden) or (
                    isinstance(error, BadRequest) and "chat not found" in str(error).lower()
                ):
                    unreachable.append(user)
                else:
                    failed += 1
                continue
            if attachments:
                try:
                    copied = await _with_retry(
                        ctx.bot.copy_messages, chat_id=user.id, from_chat_id=ctx.chat_id,
                        message_ids=attachments, remove_caption=True, protect_content=protected,
                    )
                    # Telegram silently skips messages that cannot be copied.
                    if len(copied) != len(attachments):
                        incomplete += 1
                except TelegramError:
                    incomplete += 1

        if not unreachable and not failed and not incomplete:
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
        if incomplete:
            noun = "участнику" if incomplete % 10 == 1 and incomplete % 100 != 11 else "участникам"
            await ctx.reply(
                f"Не удалось отправить все вложения {incomplete} {noun}.",
                reply_to_message_id=message.message_id,
            )
