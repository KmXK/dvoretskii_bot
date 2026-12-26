import json
import subprocess
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image, ImageChops

from steward.features.gif import GifFeature, encode, parse_options
from tests.conftest import make_context
from tests.test_screenshot import message


async def test_text_animation():
    ctx = make_context("gif", "Привет <мир>")
    assert await GifFeature().chat(ctx)
    file = ctx.message.reply_animation.await_args.args[0]
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", "-"
    ], input=file.input_file_content))["streams"]
    assert len(streams) == 1
    assert streams[0]["codec_name"] == "h264"
    assert streams[0]["pix_fmt"] == "yuv420p"
    assert int(streams[0]["nb_frames"]) == 48


async def test_photo_tool(monkeypatch):
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(
        photo=[dict(file_id="photo", file_unique_id="id", width=301, height=201)],
        has_protected_content=True,
    )
    buf = BytesIO()
    Image.new("RGB", (301, 201), "blue").save(buf, "JPEG")
    fetch = AsyncMock(return_value=buf.getvalue())
    monkeypatch.setattr("steward.features.gif.fetch_tg_file_bytes", fetch)
    feature = GifFeature()
    result = await feature._tools[0].func(feature, ctx)
    await result.send(ctx.message)
    fetch.assert_awaited_once_with(ctx.bot, "photo")
    opts = ctx.message.reply_animation.await_args.kwargs
    assert opts["reply_parameters"].message_id == 42
    assert opts["protect_content"] is True


async def test_reply():
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(text="Привет")
    assert await GifFeature().chat(ctx)
    ctx.message.reply_animation.assert_awaited_once()


def test_effect_and_caption():
    assert parse_options("Тряска", True) == ("", "тряска")
    assert parse_options("Радуга", False) == ("Радуга", "нет")
    assert parse_options("-- Радуга", True) == ("Радуга", "нет")
    assert parse_options("Радуга над рекой", True) == ("Радуга над рекой", "нет")
    assert parse_options("эффект радуга Мой текст", False) == ("Мой текст", "радуга")
    with pytest.raises(ValueError):
        parse_options("эффект неизвестный", True)


@pytest.mark.parametrize("effect", ["нет", "приближение", "тряска", "пульсация", "радуга"])
def test_frame_changes_only_when_requested(effect):
    buf = BytesIO()
    image = Image.new("RGB", (240, 240), "white")
    image.paste("red", (20, 20, 220, 220))
    image.save(buf, "PNG")
    video = encode([buf.getvalue()], effect)
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "-", "-vf", "select='eq(n,0)+eq(n,23)'",
        "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], input=video)
    size = 240 * 240 * 3
    assert len(raw) == 2 * size
    first = Image.frombytes("RGB", image.size, raw[:size])
    later = Image.frombytes("RGB", image.size, raw[size:])
    diff = ImageChops.difference(first, later)
    assert (max(channel[1] for channel in diff.getextrema()) > 60) == (effect != "нет")


async def test_message_appearance():
    ctx = make_context("gif", "появление")
    ctx.message.reply_to_message = message(text="Привет!")
    assert await GifFeature().chat(ctx)
    file = ctx.message.reply_animation.await_args.args[0]
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "-", "-vf",
        "select='eq(n,0)+eq(n,6)+eq(n,30)+eq(n,70)+eq(n,89)',scale=96:96",
        "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], input=file.input_file_content)
    size = 96 * 96 * 3
    assert len(raw) == 5 * size
    counts = [sum(r < 80 and b > 200 for r, g, b in
                  Image.frombytes("RGB", (96, 96), raw[i:i+size]).getdata())
              for i in range(0, len(raw), size)]
    assert counts[0] == counts[-1] == 0
    assert counts[1] > counts[2] > 0
    assert abs(counts[2] - counts[3]) < 5
    assert parse_options("появление Привет", False) == ("Привет", "появление")


@pytest.mark.parametrize("kind", ["video", "document", "video_note", "animation"])
async def test_clip_uses_actual_frames_without_caption_or_audio(monkeypatch, kind):
    media = dict(file_id="clip", file_unique_id="id", width=160, height=120,
                 length=160, duration=1, mime_type="video/mp4")
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(**{kind: media}, caption="Не включать в GIF")

    async def download(*args, **kwargs):
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=1",
            "-f", "lavfi", "-i", "sine=d=1", "-f", "mp4", str(args[-1])
        ], check=True)

    monkeypatch.setattr("steward.features.gif.fetch_video_to", download)
    monkeypatch.setattr("steward.features.gif.fetch_tg_file_to", download)
    assert await GifFeature().chat(ctx)
    call = ctx.message.reply_animation.await_args
    assert "caption" not in call.kwargs
    video = call.args[0].input_file_content
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", "-"
    ], input=video))["streams"]
    assert len(streams) == 1
    assert streams[0]["codec_name"] == "h264"
    assert int(streams[0]["nb_frames"]) == 10
    assert (streams[0]["width"], streams[0]["height"]) == (160, 120)
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "-", "-f", "rawvideo", "-pix_fmt", "gray", "-"
    ], input=video)
    assert raw[:160*120] != raw[-160*120:]
