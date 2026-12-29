import base64
import struct
from contextlib import AsyncExitStack
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from telethon import functions, types

from steward.bot.inline_media import InlineMediaError, _inline_message_id, edit_inline_media
from steward.features.gif import GifResult


def _inline_id(dc_id=2, message_id=31, peer_id=42, access_hash=53):
    return base64.urlsafe_b64encode(
        struct.pack("<iqq", dc_id, (peer_id << 32) | message_id, access_hash)
    ).decode().rstrip("=")


def _inline_id64(dc_id=3, owner_id=-100_000_123, message_id=57, access_hash=68):
    return base64.urlsafe_b64encode(
        struct.pack("<iqiq", dc_id, owner_id, message_id, access_hash)
    ).decode().rstrip("=")


def _client():
    client = AsyncMock()
    client.upload_file = AsyncMock(return_value=object())
    client.edit_message = AsyncMock(return_value=True)
    client.return_value = types.MessageMediaPhoto(photo=types.Photo(
        id=11, access_hash=12, file_reference=b"photo-ref", date=None,
        sizes=[types.PhotoSize("x", 1, 1, 1)], dc_id=2,
    ))
    return client


@pytest.mark.parametrize("peer_id", [42, -100123])
def test_legacy_inline_id_preserves_packed_user_or_channel_id(peer_id):
    value = _inline_id(peer_id=peer_id)
    resolved = _inline_message_id(value)
    assert isinstance(resolved, types.InputBotInlineMessageID)
    assert (resolved.dc_id, resolved.id, resolved.access_hash) == (2, (peer_id << 32) | 31, 53)


def test_64_bit_inline_id_keeps_large_owner_id():
    resolved = _inline_message_id(_inline_id64())

    assert isinstance(resolved, types.InputBotInlineMessageID64)
    assert (resolved.dc_id, resolved.owner_id, resolved.id, resolved.access_hash) == (3, -100_000_123, 57, 68)


@pytest.mark.parametrize(("data", "filename"), [
    (b"\xff\xd8\xff" + b"jpeg", "generated.jpg"),
    (b"\x89PNG\r\n\x1a\n" + b"png", "generated.png"),
    (b"RIFF1234WEBP" + b"webp", "generated.webp"),
])
async def test_photo_replaces_inline_result_without_a_chat_upload(data, filename):
    client = _client()
    await edit_inline_media(client, _inline_id(), data, "Что здесь?")

    client.upload_file.assert_awaited_once_with(data, file_name=filename)
    upload, = client.await_args.args
    assert isinstance(upload, functions.messages.UploadMediaRequest)
    assert isinstance(upload.peer, types.InputPeerEmpty)
    assert isinstance(upload.media, types.InputMediaUploadedPhoto)
    target, = client.edit_message.await_args.args
    kwargs = client.edit_message.await_args.kwargs
    assert isinstance(target, types.InputBotInlineMessageID)
    assert kwargs["message"] == "Что здесь?"
    assert kwargs["parse_mode"] is None
    assert isinstance(kwargs["file"], types.InputMediaPhoto)
    assert kwargs["file"].id == types.InputPhoto(11, 12, b"photo-ref")
    client.edit_message.assert_awaited_once()


async def test_generated_gif_upload_is_an_animated_document_and_closes_resources():
    client = _client()
    document = types.Document(
        id=21, access_hash=22, file_reference=b"animation-ref", date=None, mime_type="video/mp4",
        size=13, dc_id=3, attributes=[types.DocumentAttributeAnimated()],
    )
    client.return_value = types.MessageMediaDocument(document=document)
    closed = []
    resources = AsyncExitStack()

    async def close():
        closed.append(True)

    resources.push_async_callback(close)
    source = BytesIO(b"generated mp4")
    source.name = "gif.mp4"
    result = GifResult(source, 1, False, resources)
    await edit_inline_media(client, _inline_id64(), result, "Сделай GIF")

    client.upload_file.assert_awaited_once_with(b"generated mp4", file_name="generated.mp4")
    upload, = client.await_args.args
    assert isinstance(upload, functions.messages.UploadMediaRequest)
    assert isinstance(upload.peer, types.InputPeerEmpty)
    assert isinstance(upload.media, types.InputMediaUploadedDocument)
    assert upload.media.mime_type == "video/mp4"
    assert any(isinstance(attribute, types.DocumentAttributeAnimated) for attribute in upload.media.attributes)
    assert any(
        isinstance(attribute, types.DocumentAttributeFilename) and attribute.file_name == "generated.mp4"
        for attribute in upload.media.attributes
    )
    target, = client.edit_message.await_args.args
    kwargs = client.edit_message.await_args.kwargs
    assert isinstance(target, types.InputBotInlineMessageID64)
    assert kwargs["message"] == "Сделай GIF"
    assert kwargs["parse_mode"] is None
    assert isinstance(kwargs["file"], types.InputMediaDocument)
    assert kwargs["file"].id == types.InputDocument(21, 22, b"animation-ref")
    assert closed == [True]


async def test_large_question_is_truncated_to_telegram_utf16_caption_limit():
    client = _client()
    question = "🙂" * 800

    await edit_inline_media(client, _inline_id(), b"\x89PNG\r\n\x1a\n" + b"png", question)

    caption = client.edit_message.await_args.kwargs["message"]
    assert len(caption.encode("utf-16-le")) // 2 <= 1024
    assert caption.endswith("…")


@pytest.mark.parametrize(("media", "message"), [
    (b"", "Размер сгенерированного изображения превышает лимит Telegram."),
    (b"x" * (10 * 1024 * 1024 + 1), "Размер сгенерированного изображения превышает лимит Telegram."),
    (b"not an image", "Не удалось определить формат сгенерированного изображения."),
])
async def test_invalid_photo_is_rejected_before_upload(media, message):
    client = _client()

    with pytest.raises(InlineMediaError, match=message):
        await edit_inline_media(client, _inline_id(), media, "Фото")

    client.upload_file.assert_not_awaited()
    client.edit_message.assert_not_awaited()


async def test_missing_client_and_invalid_inline_id_are_reported_without_upload():
    with pytest.raises(InlineMediaError, match="Загрузка медиа"):
        await edit_inline_media(None, _inline_id(), b"\x89PNG\r\n\x1a\n", "Фото")

    client = _client()
    with pytest.raises(InlineMediaError, match="разобрать ID"):
        await edit_inline_media(client, "invalid", b"\x89PNG\r\n\x1a\n", "Фото")
    client.upload_file.assert_not_awaited()


@pytest.mark.parametrize(("has_client", "inline_id", "expected"), [
    (False, _inline_id(), "Загрузка медиа"),
    (True, "invalid", "разобрать ID"),
])
async def test_invalid_gif_request_closes_resources(has_client, inline_id, expected):
    client = _client() if has_client else None
    closed = []
    resources = AsyncExitStack()

    async def close():
        closed.append(True)

    resources.push_async_callback(close)
    result = GifResult(BytesIO(b"generated mp4"), 1, False, resources)
    with pytest.raises(InlineMediaError, match=expected):
        await edit_inline_media(client, inline_id, result, "GIF")
    assert closed == [True]
    if has_client:
        client.upload_file.assert_not_awaited()


async def test_upload_error_closes_gif_resources_and_does_not_expose_exception(caplog):
    client = _client()
    client.upload_file.side_effect = RuntimeError("bot secret")
    closed = []
    resources = AsyncExitStack()

    async def close():
        closed.append(True)

    resources.push_async_callback(close)
    result = GifResult(BytesIO(b"generated mp4"), 1, False, resources)

    with pytest.raises(InlineMediaError, match="Не удалось обновить inline-сообщение"):
        await edit_inline_media(client, _inline_id(), result, "GIF")

    assert closed == [True]
    assert "bot secret" not in caplog.text
    client.edit_message.assert_not_awaited()
