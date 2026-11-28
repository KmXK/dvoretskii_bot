import asyncio
import logging

from telegram import ReplyParameters
from telegram.error import TelegramError

from steward.framework import Feature, FeatureContext, subcommand
from steward.helpers.media import fetch_tg_file_bytes
from steward.helpers.screenshot import ScreenshotContent, render_screenshot

logger = logging.getLogger(__name__)


class ScreenshotFeature(Feature):
    command = "screenshot"
    description = "Показать сообщение или опрос картинкой"

    @subcommand("", description="Отправить в ответ на нужное сообщение")
    async def screenshot(self, ctx: FeatureContext):
        source = ctx.message.reply_to_message
        if source is None:
            await ctx.reply("Отправь /screenshot в ответ на сообщение, которое хочешь увидеть картинкой.")
            return

        content = ScreenshotContent()
        body = content.message(source)
        if not body:
            await ctx.reply("Этот тип сообщения пока не поддерживается.")
            return

        previews = {}
        for index, file_id in enumerate(content.preview_ids):
            try:
                previews[f"preview:{index}"] = await fetch_tg_file_bytes(ctx.bot, file_id)
            except (TelegramError, OSError):
                logger.warning("Не удалось скачать превью для скриншота", exc_info=True)
        pictures = await asyncio.to_thread(render_screenshot, body, previews)
        for picture in pictures:
            await ctx.message.reply_photo(
                photo=picture,
                reply_parameters=ReplyParameters(message_id=source.message_id),
                protect_content=source.has_protected_content,
            )
