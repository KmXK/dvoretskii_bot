from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.bot import Bot
from steward.features.multiply import MultiplyFeature
from steward.features.newtext import NewTextFeature
from steward.features.shazam import ShazamFeature
from steward.features.transcribe import TranscribeFeature
from steward.features.voice_video import VoiceVideoFeature
from steward.session import session_registry
from tests.conftest import CHAT_ID


def _voice(file_id):
    return {"voice": {"file_id": file_id, "file_unique_id": file_id, "duration": 5}}


@pytest.mark.parametrize("current", [
    _voice("attached"),
    None,
    {"photo": [{"file_id": "img", "file_unique_id": "img", "width": 64, "height": 64}]},
], ids=["attached-voice", "reply", "incompatible-upload"])
async def test_explicit_transcribe_wins_over_automatic_voice_processing(telegram_command, current):
    ctx, request = telegram_command("transcribe", current=current, reply=_voice("original"), args="full=off")
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("transcribe")
    automatic, manual = VoiceVideoFeature(), TranscribeFeature()
    automatic._run_auto_transcription = AsyncMock()
    manual._transcribe = AsyncMock()
    await Bot([automatic, manual], ctx.repository, MagicMock())._action(ctx, "chat", None)

    automatic._run_auto_transcription.assert_not_called()
    manual._transcribe.assert_awaited_once()
    kwargs = manual._transcribe.await_args.kwargs
    source = ctx.message if ctx.message.voice else ctx.message.reply_to_message
    assert kwargs["file_id"] == source.voice.file_id
    assert kwargs["speaker_source"] is kwargs["source_message"] is kwargs["curse_source_message"] is source
    assert not kwargs["full_text"] and kwargs["summarize"]
    assert [call for call, _ in request.calls] == ["getMe"]


async def test_other_bots_voice_command_does_not_start_automatic_transcription(telegram_command):
    ctx, request = telegram_command("voice_to_video", current=_voice("recording"), bot_name="otherbot")
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("transcribe")
    feature = VoiceVideoFeature()
    feature._run_auto_transcription = AsyncMock()
    feature._resolve_audio_path = AsyncMock()
    await Bot([feature], ctx.repository, MagicMock())._action(ctx, "chat", None)

    feature._run_auto_transcription.assert_not_called()
    feature._resolve_audio_path.assert_not_awaited()
    assert [call for call, _ in request.calls] == ["getMe"]


async def test_external_quote_only_attributes_the_speaker(telegram_command):
    ctx, _ = telegram_command("transcribe", external_reply={
        "origin": {"type": "hidden_user", "sender_user_name": "Маша", "date": 1},
        **_voice("quoted"),
    })
    feature = TranscribeFeature()
    feature._transcribe = AsyncMock()
    assert await feature.chat(ctx)
    kwargs = feature._transcribe.await_args.kwargs
    assert kwargs["file_id"] == "quoted"
    assert kwargs["source_message"] is ctx.message
    assert kwargs["speaker_source"] is ctx.message.external_reply
    assert kwargs["curse_source_message"] is None


@pytest.mark.parametrize("location", ["current", "reply"])
async def test_shazam_uses_supplied_recording(telegram_command, location, monkeypatch):
    monkeypatch.setattr("steward.features.shazam.check_limit", MagicMock())
    ctx, _ = telegram_command("shazam", **{location: _voice("voice")})
    shazam = ShazamFeature()
    shazam._recognize = AsyncMock(return_value=None)
    assert await shazam.chat(ctx)
    assert shazam._recognize.await_args.args[1] == "voice"


@pytest.mark.parametrize("location", ["current", "reply"])
async def test_voice_to_video_uses_supplied_recording(telegram_command, location, monkeypatch, tmp_path):
    ctx, _ = telegram_command("voice_to_video", **{location: _voice("voice")})
    feature = VoiceVideoFeature()
    feature._resolve_audio_path = AsyncMock(return_value=tmp_path / "voice.ogg")
    send = AsyncMock()
    monkeypatch.setattr("steward.features.voice_video.create_video_reply", send)
    assert await feature.chat(ctx)
    assert send.await_args.args[1].voice.file_id == "voice"


@pytest.mark.parametrize("location", ["current", "reply"])
async def test_multiply_skips_only_the_recording_step(telegram_command, location):
    ctx, request = telegram_command("multiply", **{location: _voice("voice")})
    multiply = MultiplyFeature()
    multiply.repository, multiply.bot = ctx.repository, ctx.bot
    assert await multiply.chat(ctx)
    assert "Сколько раз повторить" in request.calls[-1][1]["text"]
    session = session_registry.try_get_session_handler(ctx.update)
    assert session.sessions[session_registry.get_session_key(ctx.update)].context["voice"].file_id == "voice"


@pytest.mark.parametrize("location", ["current", "reply"])
@pytest.mark.parametrize(("mime", "loader", "data", "format_name"), [
    ("image/png", "fetch_tg_file_bytes", b"\x89PNG\r\n\x1a\n", "PNG"),
    ("image/webp", "load_telegram_jpeg", b"jpeg", "JPEG"),
])
async def test_ocr_accepts_image_files_without_starting_a_wizard(
    telegram_command, location, mime, loader, data, format_name, monkeypatch,
):
    image = {"document": {"file_id": "img", "file_unique_id": "img", "mime_type": mime}}
    ctx, request = telegram_command("newtext", **{location: image})
    fetch = AsyncMock(return_value=data)
    ocr = AsyncMock(return_value="Результат")
    monkeypatch.setattr(f"steward.features.newtext.{loader}", fetch)
    monkeypatch.setattr("steward.helpers.ocr.extract_text_from_image", ocr)
    assert await NewTextFeature().chat(ctx)
    fetch.assert_awaited_once_with(ctx.bot, "img")
    assert ocr.await_args.args[1] == format_name
    assert request.calls[-1][1]["text"] == "Результат"
    assert session_registry.try_get_session_handler(ctx.update) is None
