import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from yt_dlp import YoutubeDL

from steward.bot import inline_download
from steward.features import download
from steward.features.download import transcribe, yt
from tests.conftest import make_repository, make_text_context


URL = "https://www.youtube.com/shorts/abcdefghijk"


@pytest.fixture
def media(monkeypatch):
    # Keep yt-dlp's real filtering and format selection between extraction and transfer.
    info = {"id": "test", "title": "Test", "url": "https://example.org/media.mp4"}
    transfer = MagicMock()

    def extract(self, url, download=True):
        return self.process_ie_result(info.copy(), download=download)

    def write(self, selected):
        transfer(selected)
        Path(self.prepare_filename(selected)).write_bytes(b"video")

    monkeypatch.setattr(YoutubeDL, "extract_info", extract)
    monkeypatch.setattr(YoutubeDL, "process_info", write)
    monkeypatch.setattr(download, "check_limit", lambda *args: True)
    monkeypatch.setattr(yt, "check_limit", lambda *args: True)
    monkeypatch.setattr(transcribe, "check_limit", lambda *args: True)
    return info, transfer


async def test_regular_youtube_links_are_ignored_before_dispatch(monkeypatch):
    text = "https://www.youtube.com/watch?v=abcdefghijk https://youtu.be/abcdefghijk"
    dispatch = MagicMock()
    get_medias = AsyncMock()
    monkeypatch.setattr(download, "build_dispatch", dispatch)
    monkeypatch.setattr(inline_download, "_get_medias", get_medias)
    ctx = make_text_context(text)
    feature = download.DownloadFeature()
    feature.repository = ctx.repository
    assert not await feature.chat(ctx)
    dispatch.assert_not_called()
    ctx.message.reply_text.assert_not_awaited()
    ctx.message.reply_video.assert_not_awaited()

    query = MagicMock(query=text, answer=AsyncMock())
    assert not await inline_download.handle_inline_download(query, ctx.bot, ctx.metrics)
    get_medias.assert_not_awaited()
    query.answer.assert_not_awaited()


async def test_short_with_playlist_downloads_only_one_video(media, monkeypatch):
    _, transfer = media
    extract = YoutubeDL.extract_info

    def check_options(self, url, download=True):
        assert self.params["noplaylist"] is True
        return extract(self, url, download)

    monkeypatch.setattr(YoutubeDL, "extract_info", check_options)
    ctx = make_text_context(f"{URL}?list=PLabcdefghijk")
    ctx.message.reply_video.return_value = None
    feature = download.DownloadFeature()
    feature.repository = ctx.repository
    assert await feature.chat(ctx)
    transfer.assert_called_once()
    ctx.message.reply_video.assert_awaited_once()


@pytest.mark.parametrize("text", [URL, f"{URL} 1-5"])
@pytest.mark.parametrize("flags", [
    {"is_live": True},
    {"live_status": "is_live"},
    {"live_status": "is_upcoming"},
])
async def test_live_link_silently_skipped_before_transfer(media, flags, text):
    info, transfer = media
    info.update(flags)
    info.update(url="https://example.org/live.m3u8", ext="mp4", protocol="m3u8")
    ctx = make_text_context(text)
    feature = download.DownloadFeature()
    feature.repository = ctx.repository

    assert await feature.chat(ctx)
    transfer.assert_not_called()
    ctx.message.reply_text.assert_not_awaited()
    ctx.message.reply_video.assert_not_awaited()
    ctx.metrics.inc.assert_not_called()


async def test_inline_live_link_has_no_results(media):
    info, transfer = media
    info["is_live"] = True
    query = MagicMock(query=URL, answer=AsyncMock())
    metrics = MagicMock()
    assert await inline_download.handle_inline_download(query, MagicMock(), metrics)
    assert query.answer.await_args.args[0] == []
    transfer.assert_not_called()
    metrics.inc.assert_not_called()


async def test_pending_inline_live_link_leaves_only_the_original_url(media):
    info, transfer = media
    info["is_live"] = True
    bot = AsyncMock()
    task = asyncio.create_task(inline_download._load_medias(URL, "youtube.com", bot))
    pending = inline_download._PendingCtx(URL, task)
    await inline_download._finish_pending_result(pending, "inline-id", bot)
    bot.edit_message_text.assert_awaited_once_with(
        inline_message_id="inline-id", text=URL, disable_web_page_preview=True,
    )
    bot.edit_message_media.assert_not_awaited()
    transfer.assert_not_called()


async def test_live_inline_stops_before_fallback(media, monkeypatch):
    info, transfer = media
    info["is_live"] = True
    fallback = AsyncMock()
    monkeypatch.setitem(inline_download._PLANS, "tiktok", [inline_download._PLANS["tiktok"][0], fallback])
    with pytest.raises(download.LiveStreamError):
        await inline_download._load_medias("https://vt.tiktok.com/test", "tiktok", MagicMock())
    transfer.assert_not_called()
    fallback.assert_not_awaited()


async def test_live_transcription_rejected_before_audio_download(media):
    info, transfer = media
    info["live_status"] = "is_live"
    repo = make_repository()
    repo.db.saved_links.add("link", URL)
    ctx = MagicMock(reply=AsyncMock())
    feature = download.DownloadFeature()
    feature.repository = repo
    await feature.on_transcribe(ctx, "link")
    ctx.reply.assert_not_awaited()
    transfer.assert_not_called()


@pytest.mark.parametrize("status", ["not_live", "was_live", None])
async def test_recorded_video_still_downloads(media, tmp_path, status):
    info, transfer = media
    if status:
        info["live_status"] = status
    _, path = await yt.download_video_file(URL, str(tmp_path))
    transfer.assert_called_once()
    assert Path(path).read_bytes() == b"video"
