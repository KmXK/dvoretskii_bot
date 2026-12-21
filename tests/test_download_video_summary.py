import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from steward.bot import inline_download
from steward.features.download import callbacks, yt
from steward.features.download import video_summary as summary
from steward.helpers import openai_provider
from steward.helpers.media import run_ffmpeg
from steward.helpers.video_frames import _storyboard, video_storyboard
from tests.conftest import CHAT_ID, make_repository, make_text_context
from tests.telegram_markup import visible_text


@pytest.fixture
def clip(tmp_path, monkeypatch):
    path = tmp_path / "test.mp4"
    path.write_bytes(b"test")
    monkeypatch.setattr(summary, "ffprobe_duration", AsyncMock(return_value=20))
    monkeypatch.setattr(summary, "_audio", AsyncMock(return_value="[music] слова фоновой песни"))
    monkeypatch.setattr(summary, "video_storyboard", AsyncMock(return_value=([b"jpeg"], [0, 1, 5.25, 12, 16])))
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
    (image,), times = await video_storyboard(path, 4.5)
    assert image.startswith(b"\xff\xd8") and times == [0, 1.5, 3]
    assert await summary._audio(path) == ""
    assert await callbacks.upload_duration(path, None) == 5


async def test_background_song_is_not_the_story_or_a_transcript(clip):
    summary.make_text_query.return_value = json.dumps({
        "audio": "music", "summary": "Лыжница выполняет прыжок.",
        "moments": [{"frame": 3, "text": "Прыжок"}],
    })
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "<b>Склон</b>")
    content = summary.make_text_query.await_args.args[2][0][1]
    assert json.loads(content[0]["text"])["frame_seconds"][2] == 5.25
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    caption = message.edit_caption.await_args.args[0]
    assert visible_text(caption, "HTML") == "Склон\nКоротко\nЛыжница выполняет прыжок."
    assert "Расшифровка" not in caption and "00:05" not in caption


@pytest.mark.parametrize("tiktok", [True, False])
async def test_optional_tiktok_fantasy(clip, tiktok):
    summary.make_text_query.return_value = '{"summary":"Снег","fantasy_allowed":true,"fantasy":"Я бы, блядь, <&>"}'
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "", is_tiktok=tiktok)
    prompt = summary.make_text_query.await_args.args[3]
    example, _ = json.JSONDecoder().raw_decode(prompt[prompt.index('{"summary"'):])
    assert ("fantasy" in example) == tiktok
    assert ("fantasy_allowed" in example) == tiktok
    assert ("материться" in prompt) == tiktok
    caption = message.edit_caption.await_args.args[0]
    assert ("Я бы" in caption) == tiktok
    if tiktok:
        assert caption.endswith("18+ — <tg-spoiler>Я бы, блядь, &lt;&amp;&gt;</tg-spoiler>")
        assert "блядь" not in caption.split("<tg-spoiler>")[0]


async def test_tiktok_reserves_space_before_filling_caption_with_speech(clip):
    summary._audio.return_value = "Снег 🎿 " * 400
    summary.make_text_query.return_value = json.dumps({
        "summary": "Два трюка.", "audio": "speech", "fantasy": "Склон <&> 🎿",
        "moments": [{"frame": 3, "text": "Вираж"}, {"frame": 4, "text": "Прыжок"}],
    })
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "Описание", is_tiktok=True)
    caption = message.edit_caption.await_args.args[0]
    assert len(caption.encode("utf-16-le")) <= 2048
    assert "<tg-spoiler>Склон &lt;&amp;&gt; 🎿</tg-spoiler>" in caption
    visible = visible_text(caption, "HTML")
    assert "00:05 — Вираж\n00:12 — Прыжок" in visible
    assert "Расшифровка\nСнег" in visible


@pytest.mark.parametrize("fields", [{}, {"fantasy": None}, {"fantasy": "  "}, {"fantasy": "null"}])
async def test_short_tiktok_ski_clip_keeps_aside_and_three_moments(clip, monkeypatch, fields):
    repo = make_repository()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("downloads")
    (url, source), = yt.find_download_urls("https://vt.tiktok.com/ZSExample")
    message = make_text_context(url, repo=repo).message
    sent = SimpleNamespace(video=SimpleNamespace(file_id="file"), edit_caption=AsyncMock())
    message.reply_video = AsyncMock(return_value=sent)
    info = {"duration": 48, "description": "skiing show tricks #ski #skiing"}
    monkeypatch.setattr(yt, "download_video_file", AsyncMock(return_value=(info, str(clip))))
    monkeypatch.setattr(yt.video_cache, "put", MagicMock())
    monkeypatch.setattr(summary, "check_limit", MagicMock())
    summary.ffprobe_duration.return_value = 48
    summary.video_storyboard.return_value = ([b"jpeg"], [0, 5, 23, 42])
    summary.make_text_query.return_value = json.dumps({
        "summary": "Сноубордист ложится почти параллельно склону, а лыжники крутят сальто.",
        "fantasy_allowed": True,
        "audio": "music",
        "moments": [{"frame": i, "text": t} for i, t in enumerate(
            ["Глубокий поворот", "Высокий прыжок", "Групповое сальто"], start=2,
        )],
        **fields,
    })
    await yt.run_download_plan(yt.build_dispatch(repo)[source], url, message)
    summary.make_text_query.assert_awaited_once()
    sent.edit_caption.assert_awaited_once()
    caption = sent.edit_caption.await_args.args[0]
    text = visible_text(caption, "HTML")
    assert "skiing show tricks" in text and "Сноубордист" in text
    assert all(t in text for t in ("00:05", "00:23", "00:42"))
    assert "Фантазия Дворецкого 18+ — <tg-spoiler>" in caption
    assert "шале" in text and "null" not in text
    assert "поебались" in caption.split("<tg-spoiler>")[1]


@pytest.mark.parametrize("topic, keyword", [
    ("Пляж", "яхту"), ("Готовит ужин", "хрусталь"), ("Танго", "изголовье"), ("Туман", "дверь"),
])
def test_fallback_fits_spoiler_and_matches_topic(topic, keyword):
    line = summary._fantasy({"fantasy_allowed": True}, topic, [])
    assert keyword in line and len(line) <= 160
    caption = summary._caption("", topic, [], "", line)
    assert caption.endswith(f"<tg-spoiler>{line}</tg-spoiler>")
    assert visible_text(caption, "HTML").endswith(line)


@pytest.mark.parametrize("fields", [
    {"fantasy": None}, {"fantasy_allowed": False}, {"fantasy_allowed": False, "fantasy": "Лишнее"},
    {"fantasy_allowed": "true", "fantasy": None},
    {"fantasy_allowed": "false", "fantasy": "Лишнее"},
])
async def test_tiktok_can_skip_aside_without_losing_summary(clip, fields):
    summary.make_text_query.return_value = json.dumps({"summary": "Снег", **fields})
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "", is_tiktok=True)
    assert visible_text(message.edit_caption.await_args.args[0], "HTML") == "Коротко\nСнег"
    summary.make_text_query.assert_awaited_once()


async def test_tiktok_audio_without_frames_stays_factual(clip):
    summary.video_storyboard.return_value = None
    summary._audio.return_value = "Смотрите!"
    summary.make_text_query.return_value = '{"summary":"Снег","audio":"speech","fantasy":"Лишнее"}'
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "", is_tiktok=True)
    assert "fantasy" not in summary.make_text_query.await_args.args[3]
    caption = message.edit_caption.await_args.args[0]
    assert "Смотрите!" in caption and "Лишнее" not in caption


async def test_tiktok_gallery_fallback_keeps_source(clip, monkeypatch):
    repo = make_repository()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("downloads")
    url = "https://vt.tiktok.com/ZSExample"
    message = make_text_context(url, repo=repo).message
    sent = AsyncMock()
    message.reply_video = AsyncMock(return_value=sent)
    monkeypatch.setattr(yt, "download_image_files", AsyncMock(return_value=([str(clip)], [], {})))
    monkeypatch.setattr(summary, "check_limit", MagicMock())
    summary.make_text_query.return_value = '{"summary":"Снег","fantasy":"Склон"}'
    await yt.make_images_loader("tiktok")(repo, url, message)
    assert "<tg-spoiler>Склон</tg-spoiler>" in sent.edit_caption.await_args.args[0]


async def test_mixed_speech_and_highlights(clip):
    summary._audio.return_value = "Смотрите <сюда>! [music] фоновая песня Приземлился!"
    summary.make_text_query.return_value = json.dumps({
        "summary": "Объясняют технику.", "audio": "mixed",
        "speech": ["Смотрите <сюда>!", "вымысел", "Приземлился!"],
        "moments": [{"frame": n, "text": f"Шаг {n}"} for n in [5, 3, 2, 1, 4, 42]],
    })
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "")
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
    await summary.update_video_caption(message, clip, "")
    summary.video_storyboard.assert_not_called()
    summary._audio.assert_not_called()
    summary.make_text_query.assert_not_called()
    message.edit_caption.assert_not_called()


async def test_missing_audio_still_summarizes_frames_and_bounds_html(clip):
    summary._audio.return_value = ""
    summary.make_text_query.return_value = json.dumps({"summary": "Снег <&> 🎿", "audio": "none"})
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "x" * 1000)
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
        await summary.update_video_caption(message, clip, "Описание")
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
    monkeypatch.setattr(summary, "check_limit", lambda *args: None)
    async def fetch(bot, file_id, path, *, max_bytes):
        assert max_bytes == summary.MAX_BYTES
        path.write_bytes(b"video")
    monkeypatch.setattr(inline_download, "fetch_tg_file_to", fetch)
    summary.make_text_query.return_value = '{"summary":"Снег","audio":"music"}'
    ctx = SimpleNamespace(file_id="file", caption="Описание", url="https://vm.tiktok.com/123")
    assert await inline_download._summarize_inline(bot, "inline", ctx, "buttons")
    args = bot.edit_message_caption.await_args.kwargs
    assert args["inline_message_id"] == "inline" and args["reply_markup"] == "buttons"
    assert "Снег" in args["caption"]
    assert "fantasy" in summary.make_text_query.await_args.args[3]


async def test_inline_video_passes_duration_to_telegram(clip, monkeypatch):
    bot = AsyncMock()
    bot.send_video.return_value.video.file_id = "file"
    monkeypatch.setattr(inline_download, "_upload_chat_id", lambda: CHAT_ID)
    monkeypatch.setattr(inline_download, "download_video_file", AsyncMock(
        return_value=({"duration": 42.5}, str(clip)),
    ))
    await inline_download._upload_video("https://vt.tiktok.com/ZSExample", bot, type_name="tiktok")
    assert bot.send_video.await_args.kwargs["duration"] == 43


def test_storyboard_grows_only_for_distinct_frames_and_stops_at_five(tmp_path):
    paths = []
    for i in range(65):
        path = tmp_path / f"{i:04d}.png"
        color = tuple(55 * ((i // 5**j) % 5) for j in range(3))
        Image.new("RGB", (96, 128), color).save(path)
        paths.append(path)

    sheets, times = _storyboard([paths[0]] * 65)
    assert len(sheets) == 1 and times == [0]
    sheets, times = _storyboard(paths[:13])
    assert len(sheets) == 2 and times == [i / 4 for i in range(13)]
    sheets, times = _storyboard(paths)
    assert len(sheets) == 5 and all(sheet.startswith(b"\xff\xd8") for sheet in sheets)
    assert len(times) == 60 and times == sorted(set(times)) and times[0] == 0


async def test_five_collages_use_one_caption_and_global_frame_numbers(clip):
    summary.ffprobe_duration.return_value = 100
    summary.video_storyboard.return_value = ([b"jpeg"] * 5, [i * 1.5 for i in range(60)])
    summary.make_text_query.return_value = json.dumps({
        "audio": "none", "summary": "Два трюка.",
        "moments": [{"frame": 13, "text": "Прыжок"}, {"frame": 60, "text": "Разворот"}],
    })
    message = AsyncMock()
    await summary.update_video_caption(message, clip, "")
    summary.make_text_query.assert_awaited_once()
    content = summary.make_text_query.await_args.args[2][0][1]
    assert [part["type"] for part in content] == ["text"] + ["image_url"] * 5
    message.edit_caption.assert_awaited_once()
    caption = visible_text(message.edit_caption.await_args.args[0], "HTML")
    assert "00:18 — Прыжок" in caption and "01:28 — Разворот" in caption


@pytest.mark.parametrize("source", [
    "tiktok", "youtube.com", "pinterest.com", "pin.it", "instagram.com", "threads.net", "threads.com",
])
async def test_every_video_source_uses_shared_summary(source, tmp_path, monkeypatch):
    repo = make_repository()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("downloads")
    url = f"https://{source}/shorts/123"
    msg = make_text_context(url, repo=repo).message
    sent = SimpleNamespace(video=SimpleNamespace(file_id="file"))
    msg.reply_video = AsyncMock(return_value=sent)
    path = tmp_path / "download"
    path.write_bytes(b"video")
    medias = [("https://cdn.test/video", True)]
    info = {"duration": 12, "description": "Склон"}

    @asynccontextmanager
    async def download(*args, **kwargs):
        with path.open("rb") as file:
            yield file

    monkeypatch.setattr(callbacks, "download_file", download)
    monkeypatch.setattr(yt, "resolve_threads_medias", AsyncMock(return_value=(medias, info)))
    monkeypatch.setattr(yt, "resolve_instagram_medias", AsyncMock(return_value=medias))
    monkeypatch.setattr(yt, "_extract_info_only", AsyncMock(return_value=info))
    monkeypatch.setattr(yt, "download_video_file", AsyncMock(return_value=(info, str(path))))
    monkeypatch.setattr(yt, "check_limit", MagicMock())
    monkeypatch.setattr(yt.video_cache, "put", MagicMock())
    monkeypatch.setattr(summary, "check_limit", MagicMock())
    monkeypatch.setattr(summary, "update_video_caption", AsyncMock())

    plans = yt.build_dispatch(repo)
    assert plans.keys() == inline_download._PLANS.keys()
    await plans[source][0](url, msg)
    msg.reply_video.assert_awaited_once()
    if source == "tiktok":
        assert msg.reply_video.await_args.kwargs["duration"] == 12
    summary.update_video_caption.assert_awaited_once_with(
        sent, path, msg.reply_video.await_args.kwargs["caption"], is_tiktok=source == "tiktok",
    )
    if yt.download_video_file.called:
        assert yt.download_video_file.await_args.kwargs["get_comments"] == (source == "tiktok")


async def test_album_matches_video_to_sent_message_and_respects_setting(tmp_path, monkeypatch):
    repo = make_repository()
    msg = make_text_context("album", repo=repo).message
    paths = [tmp_path / str(i) for i in range(3)]
    for path in paths:
        path.write_bytes(b"media")
    sent = [object(), object(), object()]
    msg.reply_media_group = AsyncMock(return_value=sent)
    monkeypatch.setattr(summary, "check_limit", MagicMock())
    monkeypatch.setattr(summary, "update_video_caption", AsyncMock())
    options = dict(video_flags=[False, True, False], caption="Пост", repository=repo)
    await callbacks.send_media_files(msg, paths, **options)
    summary.update_video_caption.assert_not_called()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("downloads")
    await callbacks.send_media_files(msg, paths, is_tiktok=True, **options)
    summary.update_video_caption.assert_awaited_once_with(sent[1], paths[1], "", is_tiktok=True)


@pytest.mark.parametrize("duration, expected", [(None, 2), (120, 2), (121, 0)])
async def test_inline_ready_and_pending_videos_share_limits(duration, expected, monkeypatch):
    bot = AsyncMock()
    url = "https://www.instagram.com/reel/123/"
    media = inline_download.CachedMedia(file_id="file", duration=duration)
    analyze = AsyncMock(return_value=True)
    monkeypatch.setattr(inline_download, "_summarize_inline", analyze)
    result, = inline_download._to_results([media], url, "instagram.com")
    chosen = SimpleNamespace(result_id=result.id, inline_message_id="ready")
    await inline_download.handle_chosen_inline_result(chosen, bot, make_repository())
    task = asyncio.create_task(asyncio.sleep(0, result=[media]))
    pending = inline_download._PendingCtx(url=url, task=task)
    await inline_download._finish_pending_result(pending, "pending", bot)
    assert analyze.await_count == expected
