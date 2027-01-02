import asyncio
import logging

from telegram import InputMediaPhoto, ReplyParameters
from telegram.error import TelegramError

from steward.framework import CommandInput, Feature, FeatureContext, subcommand
from steward.helpers.media import fetch_tg_file_bytes, media_group_chunks
from steward.helpers.photo_slideshow import slideshow_photos
from steward.helpers.screenshot import ScreenshotContent, render_screenshot

logger = logging.getLogger(__name__)


async def screenshot_pages(bot, source, *, caption: str | None = None):
    content = ScreenshotContent()
    body = content.message(source, caption=caption)
    if not body:
        return []

    previews = {}
    for index, file_id in enumerate(content.preview_ids):
        try:
            previews[f"preview:{index}"] = await fetch_tg_file_bytes(bot, file_id)
        except (TelegramError, OSError):
            logger.warning("Не удалось скачать превью для скриншота", exc_info=True)
    return await asyncio.to_thread(render_screenshot, body, previews)


class ScreenshotFeature(Feature):
    command = "screenshot"
    description = "Показать сообщение или опрос картинкой, а фото из карусели — альбомом"

    @subcommand(comment=True, description="Ответить на сообщение или добавить команду в подпись")
    async def screenshot(self, ctx: FeatureContext, content: CommandInput):
        target = content.current if content.current.attachments else content.reply
        if target is None:
            await ctx.reply("Отправь /screenshot в ответ на сообщение, которое хочешь увидеть картинкой.")
            return

        source = target.message
        reply_options = {
            "reply_parameters": ReplyParameters(message_id=source.message_id),
            "protect_content": source.has_protected_content,
        }
        photos = slideshow_photos(source)
        if photos:
            if len(photos) == 1:
                photo = photos[0]
                await ctx.message.reply_photo(photo.media, has_spoiler=photo.has_spoiler, **reply_options)
            else:
                for album in media_group_chunks(photos):
                    await ctx.message.reply_media_group(album, **reply_options)
            return

        caption = target.text if target is content.current else None
        pictures = await screenshot_pages(ctx.bot, source, caption=caption)
        if not pictures:
            await ctx.reply("Этот тип сообщения пока не поддерживается.")
            return

        if len(pictures) == 1:
            await ctx.message.reply_photo(photo=pictures[0], **reply_options)
            return

        pages = [InputMediaPhoto(picture) for picture in pictures]
        for album in media_group_chunks(pages):
            await ctx.message.reply_media_group(album, **reply_options)
