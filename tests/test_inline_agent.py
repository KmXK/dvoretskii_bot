"""Public AI tools must work without the chat database, history or a Telegram connection."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message

from steward.bot import guest, inline_agent, inline_ai, inline_download, inline_media
from steward.features import ai
from steward.features.download.video_cache import CachedMedia
from steward.helpers import ai_images, openai_provider
from tests.test_ai_model import completion, function_call, mock_responses, streamed


def _message(text, **extra):
    return Message.de_json({
        "message_id": 25, "date": 1, "chat": {"type": "private", "id": 71},
        "from": {"id": 77, "is_bot": False, "first_name": "A"},
        "guest_query_id": "guest-25", "text": text, **extra,
    }, None)


def _bot():
    return MagicMock(
        username="testbot",
        answer_guest_query=AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-id")),
        edit_message_text=AsyncMock(), edit_message_media=AsyncMock(),
    )


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(guest, "_requests", {})
    monkeypatch.setattr(guest, "check_ai_limit", MagicMock())
    monkeypatch.setattr(inline_ai, "check_ai_limit", MagicMock())
    monkeypatch.setattr(inline_ai, "_pending", {})
    monkeypatch.setattr(inline_agent, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "check_limit", MagicMock())
    monkeypatch.setattr(openai_provider, "_rate_limited_until", {})


async def test_guest_quote_is_present_and_only_public_tools_can_be_called(monkeypatch):
    bot = _bot()
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("read_messages", {"count": 20}))
        if len(requests) == 2:
            return streamed(function_call("local_time", {"query": "Минск"}, 2))
        return completion("Время в Минске")

    mock_responses(monkeypatch, respond)
    msg = _message("Который там час, @testbot?", reply_to_message={
        "message_id": 20, "chat": {"type": "private", "id": 71}, "date": 1, "text": "Я в Минске",
    })
    await guest.handle_guest_message(bot, msg, MagicMock(), client=object())
    assert len(requests) == 3
    assert "Я в Минске" in str(requests[0]["input"])
    assert "testbot" not in str(requests[0]["input"])
    names = {t["name"] for t in requests[0]["tools"]}
    assert names == {"switch_layout", "render_image", "make_gif", "local_time", "convert_currency",
                     "crypto_quote", "crypto_chart", "plot_values", "screenshot", "search"}
    assert "недоступен" in requests[1]["input"][-1]["output"]
    assert "Минск" in requests[2]["input"][-1]["output"]
    bot.answer_guest_query.assert_awaited_once()
    bot.edit_message_text.assert_awaited_once()
    assert bot.edit_message_text.await_args.kwargs["text"] == "Время в Минске"
    assert bot.edit_message_text.await_args.kwargs["inline_message_id"] == "guest-id"
    assert not inline_ai._pending


@pytest.mark.parametrize("mode", ["inline", "guest"])
async def test_image_creation_and_guest_photo_edit_share_the_media_delivery(monkeypatch, mode):
    bot, client = _bot(), object()
    request_data = []
    editing = mode == "guest"

    def respond(request):
        request_data.append(json.loads(request.content))
        return streamed(function_call("render_image", {
            "action": "edit" if editing else "create", "source_id": 24 if editing else None, "prompt": "Зелёный жук",
        }))

    mock_responses(monkeypatch, respond)
    generate = AsyncMock(return_value=b"generated")
    monkeypatch.setattr(ai_images, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(ai_images, "generate_image", generate)
    monkeypatch.setattr(ai_images, "load_photo", AsyncMock(return_value=b"original"))
    delivery = AsyncMock()
    monkeypatch.setattr(inline_media, "edit_inline_media", delivery)
    if editing:
        msg = _message("@testbot сделай зелёным", reply_to_message={
            "message_id": 24, "date": 1, "chat": {"type": "private", "id": 71},
            "photo": [{"file_id": "private-telegram-file", "file_unique_id": "uid", "width": 20, "height": 20}],
        })
        await guest.handle_guest_message(bot, msg, MagicMock(), client=client)
        assert "input_image" in str(request_data) and "private-telegram-file" not in str(request_data)
    else:
        inline_ai._pending["key"] = inline_ai._Question(77, "Нарисуй жука", MagicMock())
        chosen = SimpleNamespace(result_id="key", from_user=SimpleNamespace(id=77), inline_message_id="inline-id")
        await inline_ai.handle_chosen_question(chosen, bot, client=client)
    generate.assert_awaited_once_with("Зелёный жук", b"original" if editing else None)
    delivery.assert_awaited_once_with(client, mode + "-id", b"generated", "" if editing else "Нарисуй жука")
    bot.edit_message_text.assert_not_awaited()


async def test_inline_web_search_uses_real_search_route_and_preserves_links(monkeypatch):
    bot = _bot()
    async def stream():
        yield "Ответ [источник](https://example.com)"
    provider = AsyncMock(return_value=stream())
    monkeypatch.setattr(ai, "make_text_stream", provider)
    inline_ai._pending["key"] = inline_ai._Question(77, "Загугли погоду", MagicMock())
    await inline_ai._deliver("key", "inline-id", bot, None)
    assert provider.await_args.args[1] == ai.OpenRouterModel.GROK_4_FAST_ONLINE
    assert 'href="https://example.com"' in bot.edit_message_text.await_args.kwargs["text"]


async def test_guest_requested_link_only_uses_the_download_route(monkeypatch):
    bot = _bot()
    get = AsyncMock(return_value=[CachedMedia("cached", kind="photo")])
    monkeypatch.setattr(inline_download, "_get_medias", get)
    url = "https://www.threads.com/@author/post/Fast123"
    msg = _message("скачай @testbot", reply_to_message={
        "message_id": 24, "date": 1, "chat": {"type": "private", "id": 71}, "text": url,
    })
    await guest.handle_guest_message(bot, msg, MagicMock())
    get.assert_awaited_once_with(url, "threads.com", bot)
    assert bot.edit_message_media.await_args.kwargs["media"].media == "cached"
    assert bot.edit_message_media.await_args.kwargs["inline_message_id"] == "guest-id"


async def test_guest_chart_uses_supplied_values_and_no_private_metrics(monkeypatch):
    mock_responses(monkeypatch, lambda _: streamed(function_call("plot_values", {
        "title": "Сравнение", "points": "А=12\nБ=19", "kind": "bar",
    })))
    ctx = inline_agent.PublicRequest(_bot(), 77, None, MagicMock())
    result = await inline_agent.answer(ctx, "Построй график А=12 Б=19", AsyncMock())
    assert result.png.startswith(b"\x89PNG")
    ctx.metrics.query.assert_not_called()
