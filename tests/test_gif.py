import json
import subprocess
from io import BytesIO
from unittest.mock import AsyncMock

from PIL import Image

from steward.features.gif import GifFeature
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
