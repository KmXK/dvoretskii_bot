import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot import inline_download
from steward.features.download import tiktok_summary as summary
from steward.features.download import yt
from steward.helpers import openai_provider
from steward.helpers.media import run_ffmpeg
from steward.helpers.video_frames import video_storyboard
from tests.telegram_markup import visible_text


@pytest.fixture
def clip(tmp_path, monkeypatch):
    path = tmp_path / "test.mp4"
    path.write_bytes(b"test")
    monkeypatch.setattr(summary, "ffprobe_duration", AsyncMock(return_value=20))
    monkeypatch.setattr(summary, "_audio", AsyncMock(return_value="[music] слова фоновой песни"))
    monkeypatch.setattr(summary, "video_storyboard", AsyncMock(return_value=(b"jpeg", [0, 1, 5.25, 12, 16])))
    monkeypatch.setattr(summary, "make_text_query", AsyncMock())
    return path


async def test_real_scene_detection_and_silent_video(tmp_path, monkeypatch):
    path = tmp_path / "cuts.mp4"
    await run_ffmpeg(
        "-f", "lavfi", "-i", "color=black:s=120x180:r=8:d=1.5",
        "-f", "lavfi", "-i", "color=white:s=120x180:r=8:d=1.5",
        "-f", "lavfi", "-i", "color=red:s=120x180:r=8:d=1.5",
        "-filter_complex", "concat=n=3:v=1:a=0", "-c:v", "mpeg4", str(path),
    )
    image, times = await video_storyboard(path, 4.5)
    assert image.startswith(b"\xff\xd8") and times == [0, 1.5, 3]
    assert await summary._audio(path) == ""


async def test_background_song_is_not_the_story_or_a_transcript(clip):
    summary.make_text_query.return_value = json.dumps({
        "audio": "music", "summary": "Лыжница выполняет прыжок.",
        "moments": [{"frame": 3, "text": "Прыжок"}],
    })
    message = AsyncMock()
    await yt._auto_transcribe_short_video(None, message, str(clip), {}, "<b>Склон</b>")
    content = summary.make_text_query.await_args.args[2][0][1]
    assert json.loads(content[0]["text"])["frame_seconds"][2] == 5.25
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    caption = message.edit_caption.await_args.args[0]
    assert visible_text(caption, "HTML") == "Склон\nКоротко\nЛыжница выполняет прыжок."
    assert "Расшифровка" not in caption and "00:05" not in caption


async def test_mixed_speech_and_highlights(clip):
    summary._audio.return_value = "Смотрите <сюда>! [music] фоновая песня Приземлился!"
    summary.make_text_query.return_value = json.dumps({
        "summary": "Объясняют технику.", "audio": "mixed",
        "speech": ["Смотрите <сюда>!", "вымысел", "Приземлился!"],
        "moments": [{"frame": n, "text": f"Шаг {n}"} for n in [5, 3, 2, 1, 4, 42]],
    })
    message = AsyncMock()
    await summary.update_tiktok_caption(message, clip, "")
    caption = visible_text(message.edit_caption.await_args.args[0], "HTML")
    assert "Смотрите <сюда>!\nПриземлился!" in caption
    assert "песня" not in caption and "вымысел" not in caption
    assert caption.count(" — ") == 3
    assert caption.index("00:00") < caption.index("00:05") < caption.index("00:12")


@pytest.mark.parametrize("duration, size", [(121, 1), (float("nan"), 1), (10, summary.MAX_BYTES + 1)])
async def test_limits_before_analysis(clip, duration, size):
    summary.ffprobe_duration.return_value = duration
    with clip.open("wb") as file:
        file.truncate(size)
    message = AsyncMock()
    await summary.update_tiktok_caption(message, clip, "")
    summary.video_storyboard.assert_not_called()
    summary._audio.assert_not_called()
    summary.make_text_query.assert_not_called()
    message.edit_caption.assert_not_called()


async def test_missing_audio_still_summarizes_frames_and_bounds_html(clip):
    summary._audio.return_value = ""
    summary.make_text_query.return_value = json.dumps({"summary": "Снег <&> 🎿", "audio": "none"})
    message = AsyncMock()
    await summary.update_tiktok_caption(message, clip, "x" * 1000)
    caption = message.edit_caption.await_args.args[0]
    assert "Снег <&> 🎿" in visible_text(caption, "HTML")
    assert "Расшифровка" not in caption
    caption = summary._caption("", "Снег", [], "🎿&<" * 2000)
    assert len(caption.encode("utf-16-le")) <= 2048
    assert "Расшифровка" in visible_text(caption, "HTML")


async def test_no_visual_music_only_and_broken_analysis_preserve_caption(clip):
    summary.video_storyboard.return_value = None
    summary.make_text_query.side_effect = ['{"summary":"Текст песни","audio":"music"}', "not json", RuntimeError()]
    message = AsyncMock()
    for _ in range(3):
        await summary.update_tiktok_caption(message, clip, "Описание")
    message.edit_caption.assert_not_called()


async def test_openai_audio_and_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(summary, "has_audio_stream", AsyncMock(return_value=True))
    monkeypatch.setattr(summary, "uses_openai_functions", lambda: True)
    async def convert(*args):
        from pathlib import Path
        Path(args[-1]).write_bytes(b"mp3")
    monkeypatch.setattr(summary, "run_ffmpeg", convert)
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    client = MagicMock()
    create = AsyncMock(side_effect=[SimpleNamespace(text=" Речь "), RuntimeError()])
    client.return_value.__aenter__.return_value.audio.transcriptions.create = create
    monkeypatch.setattr(openai_provider, "AsyncOpenAI", client)
    fallback = AsyncMock(return_value="запасной")
    monkeypatch.setattr(summary, "transcribe_audio_bytes", fallback)
    assert await summary._audio(tmp_path) == "Речь"
    assert create.await_args.kwargs["model"] == "gpt-transcribe"
    fallback.assert_not_called()
    assert await summary._audio(tmp_path) == "запасной"
    fallback.assert_awaited_once_with(b"mp3")


async def test_inline_keeps_keyboard_and_uses_same_limits(clip, monkeypatch):
    bot = AsyncMock()
    monkeypatch.setattr(inline_download, "check_limit", lambda *args: None)
    async def fetch(bot, file_id, path, *, max_bytes):
        assert max_bytes == summary.MAX_BYTES
        path.write_bytes(b"video")
    monkeypatch.setattr(inline_download, "fetch_tg_file_to", fetch)
    summary.make_text_query.return_value = '{"summary":"Снег","audio":"music"}'
    ctx = SimpleNamespace(file_id="file", caption="Описание")
    assert await inline_download._summarize_inline(bot, "inline", ctx, "buttons")
    args = bot.edit_message_caption.await_args.kwargs
    assert args["inline_message_id"] == "inline" and args["reply_markup"] == "buttons"
    assert "Снег" in args["caption"]
