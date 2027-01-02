import asyncio
import json
import subprocess
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image, ImageChops

from steward.bot.context import CallbackBotContext
from steward.features.gif import GifFeature, encode, parse_options
from steward.framework.types import from_chat_context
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
    assert int(streams[0]["nb_frames"]) == 90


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
    result = await feature._tools[0].func(feature, from_chat_context(ctx))
    await result.send(ctx.message)
    fetch.assert_awaited_once_with(ctx.bot, "photo")
    opts = ctx.message.reply_animation.await_args.kwargs
    assert opts["reply_parameters"].message_id == 42
    assert opts["protect_content"] is True


async def test_reply():
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(text="Привет")
    from steward.helpers.gif_art import author_mask

    with patch("steward.helpers.gif_bubble.author_mask", wraps=author_mask) as render_name:
        assert await GifFeature().chat(ctx)
    render_name.assert_called_once_with("Аня")
    ctx.message.reply_animation.assert_awaited_once()


async def test_gif_caption_uses_attached_photo_and_preserves_comment(monkeypatch):
    ctx = make_context("gif")
    ctx.message.text = None
    ctx.message.entities = ()
    ctx.message.caption = "/gif@testbot rainbow Первая строка\nВторая  строка"
    ctx.message.photo = message(
        photo=[dict(file_id="attached", file_unique_id="id", width=480, height=320)],
    ).photo
    ctx.message.effective_attachment = ctx.message.photo
    ctx.message.reply_to_message = message(text="Это сообщение не должно попасть в GIF")
    fetch = AsyncMock(return_value=b"image")
    monkeypatch.setattr("steward.features.gif.fetch_tg_file_bytes", fetch)
    monkeypatch.setattr("steward.features.gif.Draft.render", lambda self, effect: effect.encode())
    with patch("steward.features.gif.overlay", return_value=[b"frame"]) as overlay:
        assert await GifFeature().chat(ctx)
    fetch.assert_awaited_once_with(ctx.bot, "attached")
    overlay.assert_called_once_with(b"image", "Первая строка\nВторая  строка")
    assert ctx.message.reply_animation.await_args.args[0].input_file_content.decode() == "радуга"


def test_effect_and_caption():
    assert parse_options("Тряска", True) == ("", "тряска")
    assert parse_options("Радуга", False) == ("Радуга", None)
    assert parse_options("-- Радуга", True) == ("Радуга", None)
    assert parse_options("Радуга над рекой", True) == ("Радуга над рекой", None)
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

    video = bytearray()

    async def upload(file, **kwargs):
        stream = file.input_file_content
        while chunk := stream.read(1024):
            video.extend(chunk)

    ctx.message.reply_animation.side_effect = upload
    monkeypatch.setattr("steward.features.gif.fetch_video_to", download)
    monkeypatch.setattr("steward.features.gif.fetch_tg_file_to", download)
    assert await GifFeature().chat(ctx)
    call = ctx.message.reply_animation.await_args
    assert "caption" not in call.kwargs
    assert call.args[0].input_file_content.closed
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


async def test_video_slot_until_upload_cancelled(monkeypatch):
    from pathlib import Path
    from steward.features import gif

    monkeypatch.setattr(gif, "_video_slot", asyncio.Lock())
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(video=dict(
        file_id="clip", file_unique_id="id", width=320, height=240, duration=5,
    ))
    started = asyncio.Event()

    async def download(bot, client, source, path):
        path.touch()

    async def encode_clip(*args):
        Path(args[-1]).write_bytes(b"mp4")

    async def upload(file, **kwargs):
        started.set()
        await asyncio.Event().wait()

    fetch = AsyncMock(side_effect=download)
    monkeypatch.setattr(gif, "fetch_video_to", fetch)
    monkeypatch.setattr(gif, "run_ffmpeg", encode_clip)
    ctx.message.reply_animation.side_effect = upload
    feature = GifFeature()
    first = asyncio.create_task(feature.make_gif(ctx))
    result = await first
    sending = asyncio.create_task(result.send(ctx.message))
    await asyncio.wait_for(started.wait(), 2)
    second = asyncio.create_task(feature.make_gif(ctx))
    await asyncio.sleep(0)
    assert fetch.await_count == 1
    sending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sending
    assert result.data.closed
    assert not Path(result.data.name).parent.exists()
    next_result = await asyncio.wait_for(second, 2)
    await next_result.resources.aclose()
    assert fetch.await_count == 2
    assert not gif._video_slot.locked()


async def test_inline_effects_edit_in_place():
    feature = GifFeature()
    ctx = make_context("gif", "Доброе утро")
    assert await feature.chat(ctx)
    markup = ctx.message.reply_animation.await_args.kwargs["reply_markup"]
    query = MagicMock(message=ctx.message, from_user=ctx.message.from_user)
    query.answer = AsyncMock()
    query.edit_message_reply_markup = AsyncMock()
    query.edit_message_media = AsyncMock()
    ctx.update.message = ctx.update.edited_message = None
    ctx.update.callback_query = query
    callback = CallbackBotContext(ctx.repository, ctx.bot, ctx.client, ctx.update, ctx.tg_context, ctx.metrics, query)
    query.data = markup.inline_keyboard[0][0].callback_data
    assert await feature.callback(callback)
    menu = query.edit_message_reply_markup.await_args.kwargs["reply_markup"]
    assert menu.inline_keyboard[1][2].text == "✓ iMessage"
    rainbow = menu.inline_keyboard[1][1]
    assert rainbow.text == "Радуга"
    query.data = rainbow.callback_data
    assert await feature.callback(callback)
    edit = query.edit_message_media.await_args.kwargs
    assert edit["reply_markup"].inline_keyboard[1][1].text == "✓ Радуга"
    assert edit["media"].media.attach_uri.startswith("attach://")
    assert edit["media"].media.input_file_content != ctx.message.reply_animation.await_args.args[0].input_file_content
    ctx.message.reply_animation.assert_awaited_once()


async def test_photo_caption_stays_inside_photo(monkeypatch):
    assert parse_options("rainbow", True) == ("", "радуга")
    assert parse_options("shake Мой текст", True) == ("Мой текст", "тряска")
    ctx = make_context("gif", "Мой текст")
    ctx.message.reply_to_message = message(
        photo=[dict(file_id="photo", file_unique_id="id", width=480, height=320)],
    )
    buf = BytesIO()
    Image.new("RGB", (480, 320), "#294074").save(buf, "JPEG")
    monkeypatch.setattr("steward.features.gif.fetch_tg_file_bytes", AsyncMock(return_value=buf.getvalue()))
    assert await GifFeature().chat(ctx)
    file = ctx.message.reply_animation.await_args.args[0]
    png = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "-", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"
    ], input=file.input_file_content)
    frame = Image.open(BytesIO(png))
    assert frame.size == (480, 320)
    assert frame.crop((0, 0, 480, 120)).convert("L").getextrema()[1] < 120
    assert frame.crop((0, 160, 480, 280)).convert("L").getextrema()[1] > 220


@pytest.mark.parametrize("args", ["help", ""])
async def test_gif_help(args):
    from steward.features.settings.service import usage_pages

    ctx = make_context("gif", args)
    if args:
        ctx.message.reply_to_message = message(text="Этот текст не должен попасть в GIF")
    feature = GifFeature()
    assert await feature.chat(ctx)
    ctx.message.reply_animation.assert_not_awaited()
    text = ctx.message.reply_text.await_args.kwargs["text"]
    assert text == feature.help()
    assert "iMessage" in text and "/gif rainbow" in text
    assert text in usage_pages(feature, ctx.repository, 1, 1)[0]


async def test_message_default_and_explicit_original(monkeypatch):
    feature = GifFeature()
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(text="Привет")
    monkeypatch.setattr("steward.features.gif.Draft.render", lambda self, effect: effect.encode())
    result = await feature.make_gif(from_chat_context(ctx))
    assert result.data.decode() == "появление"
    assert parse_options("нет", True) == ("", "нет")
    assert parse_options("none", True) == ("", "нет")
    ctx = make_context("gif", "none")
    ctx.message.reply_to_message = message(text="Привет")
    assert await feature.chat(ctx)
    assert ctx.message.reply_animation.await_args.args[0].input_file_content.decode() == "нет"


async def test_animation_effects_use_original_stream(monkeypatch, tmp_path):
    original = tmp_path / "source.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=960x540:r=12:d=0.5",
        "-c:v", "libx264", "-movflags", "+faststart", str(original)
    ], check=True)

    def frames(data):
        return subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", "-", "-f", "framemd5", "-"
        ], input=data)

    async def download(bot, file_id, path, **kwargs):
        assert file_id == "original"
        path.write_bytes(original.read_bytes())

    monkeypatch.setattr("steward.features.gif.fetch_tg_file_to", download)
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(animation=dict(
        file_id="original", file_unique_id="id", width=960, height=540, duration=1, mime_type="video/mp4",
    ))
    feature = GifFeature()
    result = await feature.make_gif(from_chat_context(ctx))
    expected = frames(original.read_bytes())
    async with result.resources:
        assert frames(result.data.read()) == expected
    query = MagicMock(message=ctx.message, from_user=ctx.message.from_user)
    query.answer = AsyncMock()
    query.edit_message_reply_markup = AsyncMock()
    query.edit_message_media = AsyncMock()
    ctx.update.message = ctx.update.edited_message = None
    ctx.update.callback_query = query
    callback = CallbackBotContext(ctx.repository, ctx.bot, ctx.client, ctx.update, ctx.tg_context, ctx.metrics, query)
    query.data = result.keyboard.to_markup().inline_keyboard[0][0].callback_data
    assert await feature.callback(callback)
    menu = query.edit_message_reply_markup.await_args.kwargs["reply_markup"]
    assert len(menu.inline_keyboard[1]) == 2
    for row, col in [(0, 1), (0, 2), (1, 0), (1, 1), (0, 0)]:
        query.data = menu.inline_keyboard[row][col].callback_data
        query.edit_message_media.reset_mock()
        assert await feature.callback(callback)
        edit = query.edit_message_media.await_args.kwargs
        actual = frames(edit["media"].media.input_file_content)
        assert b"960x540" in actual
        assert (actual == expected) == (row == col == 0)


async def test_gif_document_with_effect(monkeypatch):
    async def download(bot, file_id, path, **kwargs):
        Image.new("RGB", (800, 200), "red").save(
            path, format="GIF", save_all=True, duration=100,
            append_images=[Image.new("RGB", (800, 200), "blue")],
        )

    monkeypatch.setattr("steward.features.gif.fetch_tg_file_to", download)
    ctx = make_context("gif")
    ctx.message.reply_to_message = message(document=dict(
        file_id="original", file_unique_id="id", mime_type="image/gif",
    ))
    result = await GifFeature().make_gif(from_chat_context(ctx), effect="радуга")
    async with result.resources:
        assert result.keyboard
        stream = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", result.data.name,
        ]))["streams"][0]
        assert (stream["width"], stream["height"], stream["nb_frames"]) == (800, 200, "2")
