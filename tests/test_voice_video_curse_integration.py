import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.data.models.curse import CurseParticipant, CursePunishment
from steward.features.voice_video import VoiceVideoFeature, _PendingVoiceRequest
from steward.framework.types import from_chat_context
from tests.conftest import DEFAULT_USER_ID, make_repository, make_text_context


def _make_feature(repo):
    feature = VoiceVideoFeature()
    feature.repository = repo
    feature.bot = MagicMock()
    return feature


def _prepare_repo():
    repo = make_repository()
    repo.db.curse_words = {"мат"}
    repo.db.curse_punishments = [CursePunishment(id=1, coeff=4, title="приседаний")]
    repo.db.curse_participants = [
        CurseParticipant(user_id=DEFAULT_USER_ID, subscribed_at=datetime.now(timezone.utc))
    ]
    repo.is_capability_enabled = MagicMock(return_value=True)
    return repo


def _pending():
    return _PendingVoiceRequest(
        file_id="file-id",
        requester_user_id=DEFAULT_USER_ID,
        speaker_user_id=DEFAULT_USER_ID,
        speaker_username="testuser",
        speaker_fallback_name=None,
        speaker_first_name="Test",
        duration=5,
        transcribe_clicked=True,
    )


async def test_auto_voice_uses_original_forward_author(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    ctx.message.voice = SimpleNamespace(file_id="voice-id", duration=5)
    ctx.message.video_note = None
    ctx.message.forward_origin = SimpleNamespace(
        sender_user=SimpleNamespace(
            id=999,
            username="original",
            first_name="Original",
        )
    )
    ctx.message.reply_text = AsyncMock(return_value=MagicMock())

    def capture_task(coroutine):
        coroutine.close()
        return MagicMock()

    monkeypatch.setattr(asyncio, "create_task", capture_task)

    handled = await feature.on_voice(ctx)

    pending = next(iter(feature._pending.values()))
    assert handled
    assert pending.speaker_user_id == 999
    assert pending.speaker_username == "original"
    assert pending.speaker_first_name == "Original"
    assert pending.speaker_fallback_name is None


async def test_auto_voice_transcription_counts_curses_for_voice_author(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    source_message.forward_origin = None
    bot_message = MagicMock()
    bot_message.edit_text = AsyncMock()

    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value="мат мат"))
    monkeypatch.setattr(
        "steward.features.voice_video.create_transcription_reply",
        AsyncMock(return_value="мат мат"),
    )

    await feature._run_auto_transcription(ctx, "request-id", _pending(), source_message, bot_message)

    ctx.metrics.inc.assert_called_once_with(
        "bot_curse_words_total",
        {"user_id": str(DEFAULT_USER_ID), "user_name": "testuser"},
        value=2,
    )
    source_message.set_reaction.assert_called_once_with("🤬")
    assert len(repo.db.curse_punishment_debts) == 1
    assert repo.db.curse_punishment_debts[0].user_id == DEFAULT_USER_ID
    assert repo.db.curse_punishment_debts[0].punishment_count == 8


async def test_auto_voice_transcription_ignores_forwarded_voice(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    source_message.forward_origin = object()
    bot_message = MagicMock()
    bot_message.edit_text = AsyncMock()

    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value="мат мат"))
    monkeypatch.setattr(
        "steward.features.voice_video.create_transcription_reply",
        AsyncMock(return_value="мат мат"),
    )

    await feature._run_auto_transcription(ctx, "request-id", _pending(), source_message, bot_message)

    ctx.metrics.inc.assert_not_called()
    source_message.set_reaction.assert_not_called()
    assert repo.db.curse_punishment_debts == []


async def test_auto_voice_transcription_counts_curses_for_self_forward(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    source_message.forward_origin = SimpleNamespace(
        sender_user=SimpleNamespace(
            id=DEFAULT_USER_ID,
            username="testuser",
            first_name="Test",
        )
    )
    bot_message = MagicMock()
    bot_message.edit_text = AsyncMock()

    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value="мат мат"))
    monkeypatch.setattr(
        "steward.features.voice_video.create_transcription_reply",
        AsyncMock(return_value="мат мат"),
    )

    await feature._run_auto_transcription(
        ctx,
        "request-id",
        _pending(),
        source_message,
        bot_message,
    )

    ctx.metrics.inc.assert_called_once_with(
        "bot_curse_words_total",
        {"user_id": str(DEFAULT_USER_ID), "user_name": "testuser"},
        value=2,
    )
    assert repo.db.curse_punishment_debts[0].user_id == DEFAULT_USER_ID


async def test_auto_voice_transcription_respects_disabled_curse_capability(monkeypatch):
    repo = _prepare_repo()
    repo.is_capability_enabled = MagicMock(return_value=False)
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    source_message.forward_origin = None
    bot_message = MagicMock()
    bot_message.edit_text = AsyncMock()

    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value="мат мат"))
    monkeypatch.setattr(
        "steward.features.voice_video.create_transcription_reply",
        AsyncMock(return_value="мат мат"),
    )

    await feature._run_auto_transcription(ctx, "request-id", _pending(), source_message, bot_message)

    ctx.metrics.inc.assert_not_called()
    source_message.set_reaction.assert_not_called()
    assert repo.db.curse_punishment_debts == []


async def test_auto_voice_transcription_removes_prompt_after_download_error(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    bot_message = MagicMock()
    bot_message.delete = AsyncMock()

    monkeypatch.setattr(
        feature,
        "_resolve_audio_path",
        AsyncMock(side_effect=FileNotFoundError("missing voice")),
    )

    await feature._run_auto_transcription(
        ctx,
        "request-id",
        _pending(),
        source_message,
        bot_message,
    )

    bot_message.delete.assert_awaited_once()
    assert feature._pending == {}


async def test_auto_voice_transcription_removes_prompt_when_speech_is_empty(monkeypatch):
    repo = _prepare_repo()
    feature = _make_feature(repo)
    ctx = from_chat_context(make_text_context("ignored", repo=repo, metrics=MagicMock()))
    source_message = ctx.message
    bot_message = MagicMock()
    bot_message.delete = AsyncMock()
    create_reply = AsyncMock()

    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value=None))
    monkeypatch.setattr("steward.features.voice_video.create_transcription_reply", create_reply)

    await feature._run_auto_transcription(
        ctx,
        "request-id",
        _pending(),
        source_message,
        bot_message,
    )

    bot_message.delete.assert_awaited_once()
    create_reply.assert_not_awaited()
    assert feature._pending == {}


async def test_resolve_audio_path_downloads_telegram_file():
    feature = VoiceVideoFeature()
    ctx = MagicMock()
    tg_file = MagicMock()
    tg_file.file_path = "voice/example.oga"
    tg_file.download_to_drive = AsyncMock()
    ctx.bot.get_file = AsyncMock(return_value=tg_file)

    audio_path = await feature._resolve_audio_path(ctx, "file-id")

    tg_file.download_to_drive.assert_awaited_once_with(custom_path=audio_path)
    assert audio_path.exists()
    feature._remove_audio_path(audio_path)


@pytest.mark.parametrize("kind", ["voice", "circle", "group", "forward", "long", "clicked", "addressed_group"])
async def test_short_private_recordings_reach_the_same_agent_once(kind, monkeypatch):
    from steward.features._special.ai_router import AiRouterHandler
    from tests.conftest import CHAT_ID

    repo = _prepare_repo()
    group = kind in ("group", "addressed_group")
    ctx = from_chat_context(make_text_context("", repo=repo, chat_id=CHAT_ID if group else DEFAULT_USER_ID))
    if kind == "forward":
        ctx.message.forward_origin = SimpleNamespace(sender_user=ctx.message.from_user)
    feature = _make_feature(repo)
    agent = AiRouterHandler([])
    agent.respond = AsyncMock(return_value=True)
    feature._all_handlers = [agent]
    pending = feature._pending["id"] = _pending()
    pending.request_clicked = kind == "clicked"
    pending.is_video_note = kind == "circle"
    pending.duration = 16 if kind == "long" else 15
    text = "Уважаемый Дворецкий, Привет" if kind == "addressed_group" else "Привет"
    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=Path("/tmp/audio.ogg")))
    monkeypatch.setattr(feature, "_remove_audio_path", lambda _: None)
    monkeypatch.setattr("steward.features.voice_video.transcribe_voice", AsyncMock(return_value="@testuser: " + text))
    transcribe = AsyncMock(return_value=text)
    monkeypatch.setattr("steward.features.voice_video.create_transcription_reply", transcribe)
    await feature._run_auto_transcription(ctx, "id", pending, ctx.message, AsyncMock())
    if kind in ("voice", "circle", "addressed_group"):
        agent.respond.assert_awaited_once()
        assert agent.respond.await_args.args[1] == "Привет"
        transcribe.assert_not_awaited()
    else:
        agent.respond.assert_not_awaited()
        transcribe.assert_awaited_once()
