import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from steward.bot import inline_download
from steward.features.download import pinterest, yt
from steward.features.download.video_cache import CachedMedia
from tests.conftest import make_repository


def animated_image(path, fmt="GIF", *, transparent=True):
    frames = []
    for x in (2, 5):
        frame = Image.new("RGBA", (12, 12), (0, 0, 0, 0 if transparent else 255))
        frame.paste("red", (x, 2, x + 3, 5))
        frames.append(frame)
    frames[0].save(path, fmt, save_all=True, append_images=frames[1:], duration=[80, 120], loop=0)
    return path.read_bytes()


@pytest.mark.parametrize(("fmt", "transparent", "kind", "suffix"), [
    ("GIF", False, "animation", ".gif"),
    ("GIF", True, "animation", ".gif"),
    ("WEBP", True, "document", ".webp"),
    ("PNG", False, "document", ".png"),
])
async def test_animation_preserves_all_original_bytes(tmp_path, fmt, transparent, kind, suffix):
    path = tmp_path / "1.jpg"
    original = animated_image(path, fmt, transparent=transparent)
    media, = await pinterest.prepare_pin_files([str(path)])
    assert (media.kind, media.path.suffix) == (kind, suffix)
    assert media.path.read_bytes() == original
    with Image.open(media.path) as image:
        assert image.n_frames == 2


@pytest.mark.parametrize(("mode", "color", "fmt", "kind"), [
    ("RGBA", (90, 100, 110, 64), "PNG", "document"),
    ("RGBA", (90, 100, 110, 255), "PNG", "photo"),
    ("LA", (90, 12), "PNG", "document"),
    ("RGB", "red", "GIF", "photo"),
    ("RGB", "red", "JPEG", "photo"),
])
async def test_static_pins(tmp_path, mode, color, fmt, kind):
    path = tmp_path / "1.image"
    Image.new(mode, (12, 12), color).save(path, fmt)
    media, = await pinterest.prepare_pin_files([str(path)])
    assert media.kind == kind


async def test_palette_transparency_and_extreme_aspect_ratio(tmp_path):
    palette = tmp_path / "1.png"
    Image.new("P", (8, 8), 0).save(palette, transparency=0)
    panorama = tmp_path / "2.jpg"
    Image.new("RGB", (410, 20)).save(panorama)
    assert [item.kind for item in await pinterest.prepare_pin_files([str(palette), str(panorama)])] == [
        "document", "document",
    ]


@pytest.mark.parametrize("valid_gif", [True, False])
async def test_original_gif_preferred_only_after_validation(monkeypatch, tmp_path, valid_gif):
    video = tmp_path / "1.mp4"
    video.write_bytes(b"downloaded video")
    original = animated_image(tmp_path / "gif") if valid_gif else b"<html>not an image</html>"
    url = "https://i.pinimg.com/originals/ab/cd/example.gif?token=x"

    @asynccontextmanager
    async def download(request_url, use_proxy):
        assert request_url == url and use_proxy
        yield BytesIO(original)

    monkeypatch.setattr(pinterest, "download_file", download)
    monkeypatch.setattr(pinterest, "probe_media_streams", AsyncMock(return_value=[]))
    result = await pinterest.prepare_pin_video(video, {"thumbnails": [
        {"url": "https://i.pinimg.com/236x/preview.gif"}, {"url": url},
    ]})
    assert result.path.read_bytes() == (original if valid_gif else video.read_bytes())
    assert result.kind == ("animation" if valid_gif else "video")


async def test_chat_mixed_gallery_preserves_order_caption_and_files(monkeypatch, tmp_path):
    url = "https://pin.it/example"
    gif = tmp_path / "1.gif"
    original = animated_image(gif)
    png = tmp_path / "3.png"
    Image.new("RGBA", (12, 12), (1, 2, 3, 0)).save(png)
    jpg = tmp_path / "4.jpg"
    Image.new("RGB", (12, 12)).save(jpg)
    text = tmp_path / "2.txt"
    text.write_text("Pinterest story paragraph")
    paths = [str(path) for path in (gif, text, png, jpg)]
    monkeypatch.setattr(yt, "download_image_files", AsyncMock(return_value=(paths, [], {"title": "Пин"})))
    monkeypatch.setattr(pinterest, "describe_image_files", AsyncMock(return_value=None))
    sent = []
    message = MagicMock(text=url)

    def sender(kind):
        async def send(file, **kwargs):
            sent.append((kind, file.read(), kwargs))
        return AsyncMock(side_effect=send)

    message.reply_photo = sender("photo")
    message.reply_document = sender("document")
    message.reply_animation = sender("animation")
    await yt.build_dispatch(make_repository())["pin.it"][1](url, message)
    assert [(kind, data) for kind, data, _ in sent] == [
        ("animation", original), ("document", png.read_bytes()), ("photo", jpg.read_bytes()),
    ]
    assert "Пин" in sent[0][2]["caption"]
    assert sent[1][2]["disable_content_type_detection"]
    assert [options["caption"] for _, _, options in sent[1:]] == [None, None]


@pytest.mark.parametrize(("mime", "inline_type"), [("image/gif", "gif"), ("video/mp4", "mpeg4_gif")])
async def test_inline_upload_and_results(monkeypatch, tmp_path, mime, inline_type):
    gif = tmp_path / "1.gif"
    animated_image(gif)
    png = tmp_path / "2.png"
    Image.new("RGBA", (12, 12), (1, 2, 3, 0)).save(png)
    monkeypatch.setattr(inline_download, "download_image_files",
                        AsyncMock(return_value=([str(gif), str(png)], [], {})))
    monkeypatch.setattr(inline_download, "_upload_chat_id", lambda: 1)
    monkeypatch.setattr(inline_download, "describe_image_files", AsyncMock(return_value=None))
    bot = AsyncMock()
    bot.send_animation.return_value = SimpleNamespace(
        animation=SimpleNamespace(file_id="gif-id", mime_type=mime), chat_id=1, message_id=1,
    )
    bot.send_document.return_value = SimpleNamespace(
        document=SimpleNamespace(file_id="png-id"), chat_id=1, message_id=2,
    )
    url = "https://www.pinterest.com/pin/123/"
    medias = await inline_download._PLANS["pinterest.com"][1](url, bot)
    results = inline_download._to_results(medias, url, "pinterest.com")
    assert [result.type for result in results] == [inline_type, "document"]
    assert results[1].document_file_id == "png-id"
    assert bot.delete_message.await_count == 2


@pytest.mark.parametrize(("kind", "telegram_type"), [
    ("animation", "animation"), ("mpeg4_gif", "animation"), ("document", "document"),
])
async def test_pending_pin_edits_with_correct_media_type(kind, telegram_type):
    media = CachedMedia(file_id="file-id", kind=kind, caption="Пин")
    task = asyncio.create_task(asyncio.sleep(0, result=[media]))
    bot = AsyncMock()
    await inline_download._finish_pending_result(
        inline_download._PendingCtx("https://pin.it/example", task), "inline-id", bot,
    )
    attachment = bot.edit_message_media.await_args.kwargs["media"]
    assert (attachment.type, attachment.media, attachment.caption) == (telegram_type, "file-id", "Пин")


@pytest.mark.parametrize(("gif_hint", "with_audio", "expected"), [
    (True, False, "animation"), (True, True, "video"), (False, False, "video"),
])
async def test_cached_mp4_rendition_needs_gif_evidence_and_no_audio(
    monkeypatch, tmp_path, gif_hint, with_audio, expected,
):
    path = tmp_path / "file"
    path.write_bytes(b"\x00\x00\x00\x18ftypisom")
    streams = [{"codec_type": "video", "codec_name": "h264"}]
    if with_audio:
        streams.append({"codec_type": "audio", "codec_name": "aac"})
    monkeypatch.setattr(pinterest, "probe_media_streams", AsyncMock(return_value=streams))

    @asynccontextmanager
    async def download(url, **kwargs):
        assert gif_hint and not with_audio
        yield BytesIO(b"expired GIF")

    monkeypatch.setattr(pinterest, "download_file", download)
    info = {"images": {"orig": {"url": "https://i.pinimg.com/originals/id.gif"}}} if gif_hint else {}
    media = await pinterest.prepare_pin_video(path, info)
    assert media.kind == expected
    if expected == "animation":
        assert media.path.suffix == ".mp4"


async def test_video_loader_recognizes_extensionless_gif_and_caches_animation(monkeypatch, tmp_path):
    url = "https://pin.it/native"
    source = tmp_path / "file"
    original = animated_image(source)
    monkeypatch.setattr(yt, "download_video_file", AsyncMock(return_value=({}, str(source))))
    message = MagicMock(text=url)

    async def send(file, **kwargs):
        assert file.read() == original
        return SimpleNamespace(animation=SimpleNamespace(file_id="file-id", mime_type="image/gif"))

    message.reply_animation = AsyncMock(side_effect=send)
    cache = MagicMock()
    monkeypatch.setattr(yt.video_cache, "put", cache)
    await yt.build_dispatch(make_repository())["pin.it"][0](url, message)
    message.reply_animation.assert_awaited_once()
    assert cache.call_args.args == (url, [CachedMedia("file-id", kind="animation")])
