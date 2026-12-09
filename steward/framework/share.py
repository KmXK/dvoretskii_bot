"""Stage a PNG for sharing from a Telegram Mini App."""
from contextlib import suppress


async def upload_share_image(bot, user_id: int, png: bytes, *, filename: str | None = None) -> str:
    if filename is None:
        message = await bot.send_photo(chat_id=user_id, photo=png, disable_notification=True)
        file_id = message.photo[-1].file_id
    else:
        message = await bot.send_document(chat_id=user_id, document=png, filename=filename, disable_notification=True)
        file_id = message.document.file_id
    with suppress(Exception):
        await bot.delete_message(chat_id=user_id, message_id=message.message_id)
    return file_id


async def prepare_share(bot, user_id: int, result):
    return await bot.save_prepared_inline_message(
        user_id, result, allow_user_chats=True, allow_group_chats=True,
        allow_channel_chats=True, allow_bot_chats=False,
    )
