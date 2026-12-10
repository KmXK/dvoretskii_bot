from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs

import httpx
import pytest
import yt_dlp

from steward.bot import inline_download
from steward.features.download import tikwm, yt
from tests.conftest import make_text_context

URL = "https://vt.tiktok.com/ZSGNuh93K"
VIDEO_ID = "7708666923659037984"
ADVISORY = (
    f"ERROR: [TikTok] {VIDEO_ID}: This post may not be comfortable "
    "for some audiences. Log in for access."
)
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42"


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(tikwm, "check_limit", lambda *args: True)

    def wire(handler, *, yt_error=ADVISORY):
        requests = []

        def intercept(request):
            requests.append(request)
            return handler(request)

        def client(**kwargs):
            return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(intercept))

        monkeypatch.setattr(tikwm, "AsyncClient", client)
        extract = MagicMock(side_effect=yt_dlp.utils.DownloadError(yt_error))
        monkeypatch.setattr(yt.yt_dlp, "YoutubeDL", lambda _options: MagicMock(extract_info=extract))
        return requests, extract

    return wire


def response(request):
    if request.method == "POST":
        assert request.url == "https://www.tikwm.com/api/"
        assert parse_qs(request.content.decode()) == {"url": [URL], "web": ["1"], "hd": ["1"]}
        assert "Cookie" not in request.headers
        return httpx.Response(200, json={
            "code": 0, "data": {"id": VIDEO_ID, "duration": 22, "title": "Caption", "hdplay": "/video/hd"},
        })
    if request.url == "https://www.tikwm.com/video/hd":
        return httpx.Response(302, headers={"Location": "https://v16-notes.tiktokcdn-us.com/video.mp4"})
    assert request.method == "GET"
    assert request.url == "https://v16-notes.tiktokcdn-us.com/video.mp4"
    assert request.headers["Referer"] == "https://www.tiktok.com/"
    return httpx.Response(200, content=MP4, headers={"Content-Type": "video/mp4"})


@pytest.mark.parametrize("entry", ["chat", "inline"])
async def test_tiktok_content_advisory_delivers_the_video(provider, monkeypatch, entry):
    requests, extract = provider(response)
    sent = SimpleNamespace(video=SimpleNamespace(file_id="file-id", thumbnail=None), chat_id=1, message_id=2)
    if entry == "chat":
        ctx = make_text_context(URL)
        ctx.message.reply_video.return_value = sent
        monkeypatch.setattr(yt, "_auto_video_transcription_enabled", lambda *args: False)
        cache = MagicMock()
        monkeypatch.setattr(yt.video_cache, "put", cache)
        await yt.build_dispatch(ctx.repository)["tiktok"][0](URL, ctx.message)
        upload = ctx.message.reply_video
        cache.assert_called_once()
        assert cache.call_args.args[1][0].file_id == "file-id"
    else:
        bot = SimpleNamespace(send_video=AsyncMock(return_value=sent), delete_message=AsyncMock())
        monkeypatch.setenv("INLINE_UPLOAD_CHAT_ID", "1")
        medias = await inline_download._load_medias(URL, "tiktok", bot)
        assert medias[0].file_id == "file-id" and medias[0].duration == 22
        upload = bot.send_video

    assert upload.await_count == 1
    assert upload.await_args.args[-1].input_file_content == MP4
    assert "Caption" in upload.await_args.kwargs["caption"]
    extract.assert_called_once_with(URL, download=False)
    assert [request.method for request in requests] == ["POST", "GET", "GET"]


async def test_private_post_does_not_use_tikwm(provider, tmp_path):
    requests, _ = provider(response, yt_error=f"[TikTok] {VIDEO_ID}: You do not have permission to view this post.")
    with pytest.raises(yt_dlp.utils.DownloadError, match="permission"):
        await yt.download_video_file(
            URL, str(tmp_path), video_format=yt.TIKTOK_VIDEO_FORMAT, fallback_format=yt.TIKTOK_FALLBACK_FORMAT,
        )
    assert requests == []


async def test_tikwm_validates_redirect_and_retries_other_format(provider, tmp_path):
    def intercept(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {
                "id": VIDEO_ID, "hdplay": "https://v16-notes.tiktokcdn-us.com/hd",
                "play": "https://v19.tiktokcdn-us.com/standard",
            }})
        if request.url.path == "/hd":
            return httpx.Response(302, headers={"location": "https://tiktokcdn-us.com.example.org/video"})
        assert request.url == "https://v19.tiktokcdn-us.com/standard"
        return httpx.Response(200, content=MP4)

    requests, _ = provider(intercept)
    info, path = await tikwm.download_tikwm(URL, VIDEO_ID, tmp_path)
    assert info["format_id"] == "tikwm_play"
    assert Path(path).read_bytes() == MP4
    assert len(requests) == 3


@pytest.mark.parametrize("case", ["wrong_post", "oversize", "html"])
async def test_rejects_bad_provider_responses_without_leaving_a_file(provider, tmp_path, monkeypatch, case):
    def intercept(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {
                "id": "999" if case == "wrong_post" else VIDEO_ID, "play": "/video/play",
            }})
        return httpx.Response(200, content=b"<html>not a video</html>" if case == "html" else MP4)

    if case == "oversize":
        monkeypatch.setattr(tikwm, "REMOTE_MEDIA_FILE_LIMIT", len(MP4) - 1)
    requests, _ = provider(intercept)
    with pytest.raises(tikwm.TikWMError, match="не смог получить видео"):
        await tikwm.download_tikwm(URL, VIDEO_ID, tmp_path)
    assert list(tmp_path.iterdir()) == []
    if case == "wrong_post":
        assert len(requests) == 1


@pytest.mark.parametrize("gallery_works", [True, False])
async def test_inline_keeps_gallery_fallback_and_surfaces_tikwm_error(monkeypatch, gallery_works):
    error = tikwm.TikWMError("TikWM unavailable")
    gallery = AsyncMock(return_value=["image"] if gallery_works else None)
    if not gallery_works:
        gallery.side_effect = RuntimeError("no image")
    monkeypatch.setitem(inline_download._PLANS, "tiktok", [AsyncMock(side_effect=error), gallery])
    if gallery_works:
        assert await inline_download._load_medias(URL, "tiktok", None) == ["image"]
    else:
        with pytest.raises(tikwm.TikWMError, match="TikWM unavailable"):
            await inline_download._load_medias(URL, "tiktok", None)
    gallery.assert_awaited_once()
