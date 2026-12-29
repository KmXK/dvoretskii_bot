"""Replace a selected inline answer with generated Telegram media."""

import asyncio
import base64
import binascii
import logging
import struct
from contextlib import nullcontext

from telethon import functions, types, utils
from telegram.constants import MessageLimit

from steward.features.gif import GifResult

logger = logging.getLogger(__name__)

_PHOTO_LIMIT = 10 * 1024 * 1024
_ANIMATION_LIMIT = 50 * 1024 * 1024
_UPLOAD_TIMEOUT = 120


class InlineMediaError(RuntimeError):
    pass


def _inline_message_id(value):
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, TypeError, UnicodeEncodeError):
        raw = b""
    if len(raw) == struct.calcsize("<iqq"):
        dc_id, message_id, access_hash = struct.unpack("<iqq", raw)
        if not 1 <= dc_id <= 5:
            raise InlineMediaError("Telegram вернул некорректный ID inline-сообщения.")
        return types.InputBotInlineMessageID(dc_id, message_id, access_hash)
    if len(raw) != struct.calcsize("<iqiq"):
        raise InlineMediaError("Не удалось разобрать ID inline-сообщения.")

    dc_id, owner_id, message_id, access_hash = struct.unpack("<iqiq", raw)
    if not 1 <= dc_id <= 5:
        raise InlineMediaError("Telegram вернул некорректный ID inline-сообщения.")
    return types.InputBotInlineMessageID64(dc_id, owner_id, message_id, access_hash)


def _caption(question):
    result = []
    size = 0
    for character in question.strip():
        character_size = len(character.encode("utf-16-le")) // 2
        if size + character_size > MessageLimit.CAPTION_LENGTH - 1:
            return "".join(result).rstrip() + "…"
        result.append(character)
        size += character_size
    return "".join(result)


def _photo_filename(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "generated.jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "generated.png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "generated.webp"
    raise InlineMediaError("Не удалось определить формат сгенерированного изображения.")


def _read_animation(data):
    if isinstance(data, bytes):
        return data
    if not hasattr(data, "read"):
        raise InlineMediaError("Не удалось прочитать сгенерированную GIF-анимацию.")
    if hasattr(data, "seek"):
        data.seek(0)
    return data.read(_ANIMATION_LIMIT + 1)


async def _upload(client, media):
    if isinstance(media, GifResult):
        data = await asyncio.to_thread(_read_animation, media.data)
        if not data or len(data) > _ANIMATION_LIMIT:
            raise InlineMediaError("Размер GIF-анимации превышает лимит Telegram.")
        upload = types.InputMediaUploadedDocument(
            file=await client.upload_file(data, file_name="generated.mp4"),
            mime_type="video/mp4",
            attributes=[types.DocumentAttributeAnimated(), types.DocumentAttributeFilename("generated.mp4")],
        )
    else:
        if not media or len(media) > _PHOTO_LIMIT:
            raise InlineMediaError("Размер сгенерированного изображения превышает лимит Telegram.")
        upload = types.InputMediaUploadedPhoto(await client.upload_file(media, file_name=_photo_filename(media)))

    # An inline edit needs an existing Telegram file. Upload without sending it to a staging chat.
    result = await client(functions.messages.UploadMediaRequest(peer=types.InputPeerEmpty(), media=upload))
    return utils.get_input_media(result)


async def edit_inline_media(client, inline_id, media, question):
    async with media.resources if isinstance(media, GifResult) else nullcontext():
        if client is None:
            raise InlineMediaError("Загрузка медиа для inline-сообщения недоступна.")
        message_id = _inline_message_id(inline_id)
        try:
            async with asyncio.timeout(_UPLOAD_TIMEOUT):
                attachment = await _upload(client, media)
                await client.edit_message(message_id, message=_caption(question), file=attachment, parse_mode=None)
        except InlineMediaError:
            raise
        except Exception as error:
            logger.warning("Inline media edit failed (%s)", type(error).__name__)
            raise InlineMediaError("Не удалось обновить inline-сообщение медиа.") from None
