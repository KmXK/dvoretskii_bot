"""Recording → router → Responses payload, with no Telegram or AI network."""
import base64
import json
import shutil
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from steward.features import ai, voice_video
from steward.features._special import ai_router
from steward.features.voice_video import visual
from steward.framework.types import from_chat_context
from steward.helpers import ai_context, ai_images, openai_provider, video_frames
from steward.helpers.media import run_ffmpeg
from tests.conftest import CHAT_ID, get_reply_text, make_text_context
from tests.test_ai_model import completion, mock_responses, streamed


async def _clip(path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("requires ffmpeg and ffprobe")
    await run_ffmpeg(
        "-f", "lavfi", "-i", "color=red:s=256x256:d=1",
        "-f", "lavfi", "-i", "color=blue:s=256x256:d=1",
        "-f", "lavfi", "-i", "color=green:s=256x256:d=1",
        "-filter_complex", "concat=n=3:v=1:a=0", "-c:v", "mpeg4", str(path),
    )


@pytest.mark.parametrize("button, circle", [(True, True), (False, True), (True, False), (False, False)])
async def test_recording_dialogue(monkeypatch, tmp_path, button, circle):
    path = tmp_path / "note.mp4"
    if circle:
        await _clip(path)
    else:
        path.touch()
    ctx = from_chat_context(make_text_context(""))
    ctx.bot.id = 1
    ctx.bot.username = "testbot"
    ctx.client = None
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("ai")
    original = ctx.message
    original.id = 50
    original.from_user.first_name = "Иван"
    original.reply_text.return_value.id = 52
    original.reply_to_message = make_text_context("В каком порядке цвета?").message
    original.reply_to_message.id = 49
    prompt = make_text_context("Пересказ бота").message
    prompt.id = 51
    prompt.reply_to_message = original
    prompt.edit_reply_markup = AsyncMock()
    feature = voice_video.VoiceVideoFeature()
    feature.repository = ctx.repository
    feature._all_handlers = [ai_router.AiRouterHandler([ai.AIFeature()])]
    pending = feature._pending["id"] = voice_video._PendingVoiceRequest(
        file_id="private-file-id", requester_user_id=original.from_user.id,
        speaker_user_id=original.from_user.id, speaker_username=None,
        speaker_fallback_name=None, speaker_first_name="Иван", is_video_note=circle,
        duration=3, transcribe_clicked=True, chat_id=CHAT_ID, message_id=50, reply_id=49,
    )
    monkeypatch.setattr(feature, "_resolve_audio_path", AsyncMock(return_value=path))
    monkeypatch.setattr(voice_video, "transcribe_voice", AsyncMock(return_value="Дворецкий, что здесь?"))
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "check_limit", lambda *a, **kw: True)
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: True)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: True)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Ответ по записи"))

    mock_responses(monkeypatch, respond)
    if button:
        actor = make_text_context("", user_id=789).message.from_user
        actor.first_name = "Анна"
        ctx.message = ctx.update.message = None
        ctx.callback_query = ctx.update.callback_query = SimpleNamespace(
            message=prompt, from_user=actor, answer=AsyncMock(),
        )
        # The nested parent is missing from Bot API callbacks.
        original.reply_to_message = None
        await feature.on_action(ctx, "request", "id")
        await feature.on_action(ctx, "request", "id")
    else:
        await feature._run_auto_transcription(ctx, "id", pending, original, prompt)
    assert get_reply_text(original.reply_text) == "Ответ по записи"
    prompt.reply_text.assert_not_awaited()
    assert not path.exists()
    (payload,) = requests
    assert "private-file-id" not in str(payload)
    assert not any(tool["name"] == "render_image" for tool in payload["tools"])
    messages = payload["input"]
    metadata = messages[-2]["content"]
    assert "Иван" in metadata and '"длительность_сек": 3' in metadata
    assert ("кнопка" in metadata) == button
    if not button:
        assert "В каком порядке цвета?" in messages[-3]["content"]
    content = messages[-1]["content"]
    if circle:
        assert "видеокружок" in metadata and '"кадров": 3' in metadata
        label, image, question = content
        assert "Кадры текущего" in label["text"]
        assert image["type"] == "input_image"
        data = base64.b64decode(image["image_url"].split(",")[1])
        with Image.open(BytesIO(data)) as sheet:
            assert sheet.format == "JPEG" and sheet.width == sheet.height * 3
            for i, channel in enumerate([0, 2, 1]):
                pixel = sheet.getpixel((sheet.height * i + 100, 100))
                assert pixel[channel] == max(pixel)
        content = question["text"]
    else:
        assert "голосовое" in metadata
    assert content.endswith("что здесь?") and '"ответ_на": 49' in content
    assert ("Анна" if button else "Иван") in content


@pytest.mark.parametrize("colors, count", [
    ([20, 20, 22, 21], 1),
    ([0, 255, 0, 255], 2),
    ([0, 50, 100, 150, 200, 250], 4),
])
def test_bounded_distinct_frames(tmp_path, colors, count):
    paths = []
    for i, color in enumerate(colors):
        path = tmp_path / f"{i}.jpg"
        Image.new("RGB", (32, 32), (color,) * 3).save(path)
        paths.append(path)
    assert video_frames._collage(paths)[1] == count


async def test_no_frames_without_permission_or_when_extraction_fails(monkeypatch, tmp_path):
    ctx = make_text_context("")
    ctx.client = None
    loader = AsyncMock(return_value=None)
    ctx.message.recording_input = ai_context.RecordingInput("Иван", 5, False, None, loader)
    for enabled in (False, True):
        messages, _ = await ai_context.prepare_dialogue(ctx, "вопрос", include_photos=enabled)
        assert messages[-1][1].endswith("вопрос")
        assert '"кадров": 0' in messages[-2][1]
        assert loader.await_count == int(enabled)
    monkeypatch.setattr(video_frames, "ffprobe_duration", AsyncMock(side_effect=RuntimeError()))
    assert await video_frames.video_collage(tmp_path / "broken") is None


async def test_frames_reserve_one_slot_outside_edit_sources(monkeypatch):
    ctx = make_text_context("")
    ctx.client = None
    ctx.message.id = 100
    ctx.message.recording_input = ai_context.RecordingInput("Иван", 5, False, None, AsyncMock(return_value=(b"sheet", 2)))
    message = ctx.message
    for mid in [90, 80, 70]:
        message.reply_to_message = make_text_context("").message
        message = message.reply_to_message
        message.id = mid
        message.photo = (SimpleNamespace(file_id=str(mid)),)
    monkeypatch.setattr(ai_images, "load_photo", AsyncMock(return_value=b"photo"))
    sources = ai_images.EditSources()
    messages, _ = await ai_context.prepare_dialogue(ctx, "что здесь?", edit_source=sources)
    parts = messages[-1][1]
    assert sum(part["type"] == "image_url" for part in parts) == ai_images.MAX_IMAGES
    assert set(sources.images) == {90, 80}
    assert parts[1] == ai_images.jpeg_part(b"photo")
    assert parts[-2] == ai_images.jpeg_part(b"sheet")


async def test_summary_sends_one_collage(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_KEY_SECRET", "test")
    monkeypatch.setenv("AI_MODEL_VLM", "test")
    monkeypatch.setattr(visual, "video_collage", AsyncMock(return_value=(b"sheet", 3)))
    describe = AsyncMock(return_value="Описание")
    monkeypatch.setattr(visual, "make_yandex_vlm_describe", describe)
    assert await visual.describe_video(tmp_path / "note.mp4") == "Описание"
    assert describe.await_args.args[2] == [base64.b64encode(b"sheet").decode("ascii")]
