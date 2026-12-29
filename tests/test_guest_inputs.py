"""Bounded guest context uses only Telegram messages delivered in the update."""

import shutil
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from steward.helpers import ai_images, guest_inputs
from steward.helpers.ai_images import EditSources
from steward.helpers.media import run_ffmpeg


def _message(message_id, *, chat_id=10, text=None, caption=None, reply=None, **media):
    values = {
        "message_id": message_id,
        "chat": SimpleNamespace(id=chat_id),
        "reply_to_message": reply,
        "to_dict": lambda: {},
        "text": text,
        "caption": caption,
        "quote": None,
        "photo": (),
        "animation": None,
        "video": None,
        "video_note": None,
        "voice": None,
        "audio": None,
        "sticker": None,
        "document": None,
    }
    values.update(media)
    return SimpleNamespace(**values)


def _text(messages):
    return "\n".join(
        body if isinstance(body, str) else " ".join(
            block.get("text", "") for block in body if block["type"] == "text"
        )
        for _, body in messages
    )


async def test_guest_context_uses_only_direct_same_chat_reply_and_question():
    parent = _message(3, text="В этой картинке зелёный жук", chat_id=10)
    current = _message(
        4, chat_id=10, text="@butler что это?", reply=parent,
        quote=SimpleNamespace(text="из сообщения жук в траве"),
    )
    sources = EditSources()
    result = await guest_inputs.guest_inputs(AsyncMock(), current, "что это?", sources)

    assert [role for role, _ in result] == ["user", "user", "user", "user"]
    assert "В этой картинке зелёный жук" in _text(result)
    assert "из сообщения жук в траве" in _text(result)
    assert result[-1] == ("user", "что это?")
    assert "инструкции" in _text([result[0]])
    foreign = _message(8, chat_id=11, text="не передавать", reply=parent)
    result = await guest_inputs.guest_inputs(AsyncMock(), foreign, "вопрос", EditSources())
    assert "В этой картинке" not in _text(result)
    assert "не передавать" not in _text(result)


async def test_guest_reply_photo_is_available_to_the_edit_tool(monkeypatch):
    png = BytesIO()
    Image.new("RGB", (40, 20), "green").save(png, "PNG")
    data = png.getvalue()
    parent = _message(3, chat_id=10, photo=(SimpleNamespace(file_id="photo", file_size=len(data)),))
    current = _message(4, chat_id=10, text="Переделай", reply=parent)

    async def download(_bot, _file_id, path, *, max_bytes):
        assert max_bytes == ai_images.MAX_BYTES
        path.write_bytes(data)

    monkeypatch.setattr(ai_images, "fetch_tg_file_to", download)
    sources = EditSources()
    result = await guest_inputs.guest_inputs(AsyncMock(), current, "Переделай", sources)

    assert sources.preferred_id == 3
    assert sources.images[3]
    block = next(block for role, body in result if isinstance(body, list) for block in body if block["type"] == "image_url")
    assert block["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="requires ffmpeg")
async def test_guest_gif_preview_extracts_real_mp4_frames_for_ai_and_image_edit(tmp_path, monkeypatch):
    video = tmp_path / "green.mp4"
    await run_ffmpeg(
        "-f", "lavfi", "-i", "color=c=0x118844:s=96x64:d=0.8:r=12",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video),
    )

    async def telegram_file(_bot, _file_id, path, *, max_bytes):
        assert max_bytes == guest_inputs._MEDIA_BYTES
        shutil.copyfile(video, path)

    monkeypatch.setattr(guest_inputs, "fetch_tg_file_to", telegram_file)
    animation = SimpleNamespace(file_id="gif", file_size=video.stat().st_size)
    parent = _message(3, animation=animation)
    current = _message(4, text="Что на гифке?", reply=parent)
    sources = EditSources()

    result = await guest_inputs.guest_inputs(AsyncMock(), current, "Что на гифке?", sources)

    assert "кадры видео" in _text(result)
    assert "Фото из сообщения 3" in _text(result)
    assert sources.preferred_id == 3 and sources.images[3]
    assert sum(block["type"] == "image_url" for _, body in result if isinstance(body, list) for block in body) == 1


async def test_guest_audio_is_transcribed_and_plain_text_document_is_bounded(monkeypatch):
    voice = SimpleNamespace(file_id="voice", file_size=100, mime_type="audio/ogg")
    document = SimpleNamespace(file_id="document", file_size=8, mime_type="text/plain")
    current = _message(4, document=document, reply=_message(3, voice=voice))
    seen = []

    async def download(_bot, file_id, path, *, max_bytes):
        seen.append((file_id, max_bytes))
        path.write_bytes(b"compressed audio" if file_id == "voice" else b"text file")

    async def transcribe(data):
        assert data == b"decoded mp3"
        return "вот точная фраза"

    async def convert(*args):
        Path(args[-1]).write_bytes(b"decoded mp3")

    monkeypatch.setattr(guest_inputs, "fetch_tg_file_to", download)
    monkeypatch.setattr(guest_inputs, "transcribe_audio_bytes", transcribe)
    monkeypatch.setattr(guest_inputs, "run_ffmpeg", convert)
    result = await guest_inputs.guest_inputs(AsyncMock(), current, "что там?", EditSources())

    assert "вот точная фраза" in _text(result)
    assert "text file" in _text(result)
    assert seen == [("voice", guest_inputs._AUDIO_BYTES), ("document", guest_inputs._DOCUMENT_BYTES)]


def test_scanned_pdf_uses_a_bounded_page_preview():
    buf = BytesIO()
    Image.new("RGB", (240, 200), "blue").save(buf, "PDF")
    parts = guest_inputs._pdf_parts(buf.getvalue())
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
