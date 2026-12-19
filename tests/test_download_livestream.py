from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from yt_dlp import YoutubeDL

from steward.bot import inline_download
from steward.features import download
from steward.features.download import transcribe, yt
from tests.conftest import get_reply_text, make_repository, make_text_context


URL = "https://www.youtube.com/watch?v=abcdefghijk"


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


@pytest.mark.parametrize("flags", [
    {"is_live": True},
    {"live_status": "is_live"},
    {"live_status": "is_upcoming"},
])
async def test_live_link_rejected_before_transfer(media, flags):
    info, transfer = media
    info.update(flags)
    info.update(url="https://example.org/live.m3u8", ext="mp4", protocol="m3u8")
    ctx = make_text_context(URL)
    feature = download.DownloadFeature()
    feature.repository = ctx.repository

    assert await feature.chat(ctx)
    transfer.assert_not_called()
    ctx.message.reply_text.assert_awaited_once()
    assert "Прямые трансляции" in get_reply_text(ctx.message.reply_text)
    ctx.message.reply_video.assert_not_awaited()
    ctx.metrics.inc.assert_not_called()


async def test_inline_live_link_explains_rejection(media):
    info, transfer = media
    info["is_live"] = True
    query = MagicMock(query="https://youtu.be/abcdefghijk", answer=AsyncMock())
    metrics = MagicMock()
    assert await inline_download.handle_inline_download(query, MagicMock(), metrics)
    result, = query.answer.await_args.args[0]
    assert result.description.startswith("Прямые трансляции")
    transfer.assert_not_called()
    metrics.inc.assert_not_called()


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
    with pytest.raises(download.LiveStreamError):
        await transcribe.make_transcribation(repo, MagicMock(), "link")
    transfer.assert_not_called()


@pytest.mark.parametrize("status", ["not_live", "was_live", None])
async def test_recorded_video_still_downloads(media, tmp_path, status):
    info, transfer = media
    if status:
        info["live_status"] = status
    _, path = await yt.download_video_file(URL, str(tmp_path))
    transfer.assert_called_once()
    assert Path(path).read_bytes() == b"video"
