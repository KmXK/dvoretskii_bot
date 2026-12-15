"""Offline Telegram → image model → Telegram, including inputs that must never draw."""
import base64
import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from PIL import Image
from telethon.tl.types import MessageMediaPhoto

from steward.bot.bot import Bot
from steward.data.models.ai_message import AiMessage
from steward.data.models.command_alias import CommandAlias
from steward.features import ai, ai_related
from steward.features._special import ai_router
from steward.features.alias import AliasFeature
from steward.helpers import ai_context, ai_images, openai_provider
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, make_context, make_text_context
from tests.test_ai_model import completion, function_call, mock_responses, streamed


@pytest.fixture
def photo():
    output = BytesIO()
    Image.new("RGB", (20, 10), "red").save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def agent(monkeypatch, photo):
    async def download(bot, file_id, path, *, max_bytes):
        assert max_bytes == ai_images.MAX_BYTES
        path.write_bytes(photo)

    monkeypatch.setattr(ai_images, "fetch_tg_file_to", AsyncMock(side_effect=download))
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(ai_images, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "check_limit", lambda *a, **kw: True)
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: True)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: True)
    return ai_router.AiRouterHandler([])


def context(text, chat=CHAT_ID):
    ctx = make_text_context(text, chat_id=chat)
    ctx.bot.id = 1
    ctx.bot.username = "testbot"
    ctx.message.id = 50
    ctx.message.reply_text.return_value.id = 51
    ctx.message.reply_photo.return_value.id = 52
    ctx.repository.chat_settings_for(chat).enabled_capabilities.add("ai")
    return ctx


def attach(msg, caption=None):
    msg.text, msg.caption = None, caption
    msg.photo = (SimpleNamespace(file_id="thumb"), SimpleNamespace(file_id="original"))


@pytest.mark.parametrize("caption, chat", [
    ("Дворецкий, что здесь?", CHAT_ID), ("/ai@testbot что здесь?", CHAT_ID),
    ("что здесь?", DEFAULT_USER_ID), (None, CHAT_ID),
])
async def test_real_router_sees_caption_or_forwarded_reply_without_history(agent, monkeypatch, caption, chat):
    ctx = context("Дворецкий, что здесь?", chat)
    ctx.client = None
    if caption:
        attach(ctx.message, caption)
    else:
        original = context("").message
        original.id = 40
        attach(original)
        original.forward_origin = SimpleNamespace(type="hidden_user", sender_user_name="Автор")
        ctx.message.reply_to_message = original
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Красный фон"))

    mock_responses(monkeypatch, respond)
    await Bot([agent], ctx.repository, MagicMock())._dispatch_action(ctx, "chat", None)
    assert get_reply_text(ctx.message.reply_text) == "Красный фон"
    (payload,) = requests
    parts = payload["input"][-1]["content"]
    assert parts[0]["text"].endswith("50" if caption else "40")
    assert parts[-1]["text"].endswith("что здесь?")
    assert parts[1]["type"] == "input_image"
    assert parts[1]["image_url"].startswith("data:image/jpeg;base64,")
    assert ai_images.fetch_tg_file_to.await_args.args[1] == "original"
    assert all("image" not in tool["name"] for tool in payload["tools"])
    ctx.message.reply_photo.assert_not_awaited()


async def test_recent_photos_bounded_same_topic_prioritize_reply_and_current(agent, photo):
    ctx = context("")
    attach(ctx.message, "Дворецкий, сравни")
    ctx.message.is_topic_message, ctx.message.message_thread_id = True, 5
    parent = context("").message
    parent.id = 41
    parent.is_topic_message, parent.message_thread_id = True, 5
    parent.text = None
    parent.document = SimpleNamespace(file_id="doc", mime_type="image/png")
    ctx.message.reply_to_message = parent

    async def recent(peer, *, ids):
        for mid in (49, 48, 47, 46, 41):
            yield SimpleNamespace(
                id=mid, chat_id=999 if mid == 49 else peer, sender_id=4, sender=None, forward=None,
                reply_to=SimpleNamespace(forum_topic=True, reply_to_top_id=6 if mid == 48 else 5,
                                         reply_to_msg_id=5), raw_text="", media=MessageMediaPhoto(),
                file=SimpleNamespace(size=len(photo)),
            )

    ctx.client.iter_messages = recent
    ctx.client.download_media = AsyncMock(return_value=photo)
    messages, _ = await ai_context.prepare_dialogue(ctx, "сравни")
    parts = messages[-1][1]
    assert [p["text"] for p in parts[:-1] if p["type"] == "text"] == [
        "Фото из сообщения 50", "Фото из сообщения 41", "Фото из сообщения 47",
    ]
    assert ctx.client.download_media.await_count == 1
    assert ctx.client.download_media.await_args.args[0].id == 47
    assert ai_images.fetch_tg_file_to.await_count == 2
    assert ai_context.dialogue_message_text(parts) == "сравни"


async def test_captioned_followup_reuses_images_in_json_plan_and_chat(agent, monkeypatch):
    ctx = context("")
    attach(ctx.message, "А на этой?")
    ctx.message.reply_to_message = context("Прошлый ответ").message
    ctx.message.reply_to_message.id = 49
    ctx.repository.db.ai_messages[f"{CHAT_ID}_49"] = AiMessage(0, 48, "ai", True)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    plan = AsyncMock(return_value='{"tool":"chat"}')
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    stream = AsyncMock(return_value=aiter_async("Красный"))
    monkeypatch.setattr(ai, "_ai_stream", stream)
    related = ai_related.AiRelatedFeature()
    related.agent = agent
    assert await related.chat(ctx)
    assert plan.await_args.args[2][-1] == stream.await_args.args[1][-1]
    assert stream.await_args.args[1][-1][1][1]["type"] == "image_url"
    ai_images.fetch_tg_file_to.assert_awaited_once()


async def aiter_async(text):
    yield text


@pytest.mark.parametrize("text", [
    "Опиши фото", "Как нарисовать кота?", "Можешь генерировать картинки?",
    "Не рисуй кота", "Он попросил: нарисуй кота", "«Нарисуй кота»", "Нарисуй график активности",
    "Добавь товары с фото в покупки", "Добавь в список продукты с фото",
    "Объясни, как заменить фон на фото", "Замени фон на видео", "Замени текст в задаче",
    "Сгенерируй промпт для картинки", "Нарисуй кота символами", "Да", "Сделай ещё",
])
async def test_no_generation_from_context_or_model(agent, monkeypatch, text):
    ctx = context("Дворецкий, " + text)
    reply = context("").message
    reply.id = 20
    attach(reply, "Нарисуй кота")
    ctx.message.reply_to_message = reply
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    model = AsyncMock(side_effect=['{"tool":"generate_image"}', '{"tool":"answer","text":"Ответ"}'])
    monkeypatch.setattr(ai_router, "make_text_query", model)
    draw = AsyncMock()
    monkeypatch.setattr(ai_router, "draw", draw)
    assert await agent.chat(ctx)
    assert get_reply_text(ctx.message.reply_text) == "Ответ"
    draw.assert_not_awaited()
    ctx.message.reply_photo.assert_not_awaited()


@pytest.mark.parametrize("kind", ["forward", "bot", "quote", "alias", "disabled", "unaddressed"])
async def test_explicit_words_must_be_original_and_authorized(agent, monkeypatch, kind):
    ctx = context("Дворецкий, нарисуй кота")
    if kind == "forward":
        ctx.message.forward_origin = SimpleNamespace(type="hidden_user", sender_user_name="Автор")
    elif kind == "bot":
        ctx.message.from_user.is_bot = True
    elif kind == "quote":
        ctx.message.entities = [SimpleNamespace(type="blockquote")]
    elif kind == "alias":
        ctx.repository.db.command_aliases = [CommandAlias(CHAT_ID, "#hi", ctx.message.text, 1)]
        ctx.message.text = "#hi"
        alias = AliasFeature()
        alias.repository = ctx.repository
        await alias.chat(ctx)
        assert ctx.message.text.startswith("Дворецкий")
    elif kind == "disabled":
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("ai")
    else:
        attach(ctx.message, "Нарисуй кота")
    monkeypatch.setattr(agent, "_run", AsyncMock())
    draw = AsyncMock()
    monkeypatch.setattr(ai_router, "draw", draw)
    await agent.chat(ctx)
    draw.assert_not_awaited()


@pytest.mark.parametrize("edit", [None, "перерисуй акварелью", "замени фон на фото на море"])
async def test_direct_request_calls_images_once_and_remembers_telegram_photo(agent, edit, monkeypatch, photo):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(photo).decode()}]})

    mock_responses(monkeypatch, respond)
    if edit:
        ctx = context("Дворецкий, " + edit)
        ctx.message.reply_to_message = context("").message
        ctx.message.reply_to_message.id = 44
        attach(ctx.message.reply_to_message, "Подпись не должна попасть в промпт")
        assert await agent.chat(ctx)
    else:
        ctx = make_context("ai", "сгенерируй фотку кота", chat_id=DEFAULT_USER_ID)
        ctx.message.reply_photo.return_value.id = 52
        feature = ai.AIFeature()
        feature.agent = agent
        assert await feature.chat(ctx)
    (request,) = requests
    if edit:
        assert request.url.path == "/v1/images/edits"
        assert edit.encode() in request.content
        assert b"source.jpg" in request.content and "Подпись".encode() not in request.content
    else:
        assert request.url.path == "/v1/images/generations"
        assert json.loads(request.content)["prompt"] == "сгенерируй фотку кота"
    ctx.message.reply_photo.assert_awaited_once_with(photo=photo, caption=None)
    assert ctx.repository.db.ai_messages[f"{ctx.message.chat_id}_52"].explicit_dialogue


async def test_failed_reference_never_falls_back_to_unrelated_generation(agent, monkeypatch):
    ctx = context("Дворецкий, нарисуй как на фото")
    ctx.message.reply_to_message = context("").message
    attach(ctx.message.reply_to_message)
    ai_images.fetch_tg_file_to.side_effect = TimeoutError()
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert "Не удалось открыть фото" in get_reply_text(ctx.message.reply_text)


async def test_image_search_uses_only_direct_photo(agent, monkeypatch, photo):
    ctx = context("Дворецкий, найди это в интернете")
    parent = context("").message
    parent.id = 42
    attach(parent)
    ctx.message.reply_to_message = parent

    async def recent(peer, *, ids):
        yield SimpleNamespace(
            id=44, chat_id=peer, sender_id=4, sender=None, forward=None, reply_to=None,
            raw_text="Фоновое фото", media=MessageMediaPhoto(), file=SimpleNamespace(size=len(photo)),
        )

    ctx.client.iter_messages = recent
    ctx.client.download_media = AsyncMock(return_value=photo)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("search", {}))
        return streamed(completion("Нашёл"), "Нашёл")

    monkeypatch.setattr("steward.helpers.ai._text_routes", lambda _: [("openai", "test")])
    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    plan, search = requests
    assert str(plan["input"]).count("input_image") == 2
    assert str(search["input"]).count("input_image") == 1
    assert "Фоновое фото" not in str(search["input"])
    assert "найди это" in str(search["input"])


async def test_timeout_does_not_repeat_paid_image_call(agent, monkeypatch, caplog):
    ctx = context("Дворецкий, нарисуй лису")
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("secret-one", "secret-two"))
    requests = []

    def respond(request):
        requests.append(request)
        raise httpx.ReadTimeout("secret-one", request=request)

    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    assert len(requests) == 1 and "secret-one" not in caplog.text
    assert "Не удалось создать" in get_reply_text(ctx.message.reply_text)
    ctx.message.reply_photo.assert_not_awaited()


async def test_missing_image_key_explains_unavailable_generation(agent, monkeypatch):
    ctx = context("Дворецкий, сделай картинку совы")
    monkeypatch.setattr(ai_images, "configured_keys", lambda: ())
    assert await agent.chat(ctx)
    assert "не настроена" in get_reply_text(ctx.message.reply_text)
    ctx.message.reply_photo.assert_not_awaited()


def conversational_agent():
    agent = ai_router.AiRouterHandler([ai.AIFeature()])
    related = ai_related.AiRelatedFeature()
    related.agent = agent
    return agent, related


@pytest.mark.parametrize("native", [True, False])
async def test_edit_by_reply_to_bot_text_uses_photo_from_its_own_thread(agent, monkeypatch, photo, native):
    _, related = conversational_agent()
    question = "так может отредачишь свою фотку и добавишь солнце?"
    ctx = context(question)
    answer = context("Это коллаж с картой").message
    answer.id, answer.from_user.id = 49, ctx.bot.id
    ctx.message.reply_to_message = answer
    # Bot API omits nested reply_to_message. The text reply points to an earlier
    # question about the bot's photo, not to the unrelated snapshot posted later.
    ctx.repository.db.ai_messages[f"{CHAT_ID}_49"] = AiMessage(0, 45, "ai", True)

    async def recent(peer, *, ids):
        for mid in (48, 45, 40):
            is_photo = mid != 45
            yield SimpleNamespace(
                id=mid, chat_id=peer, sender_id=1 if mid == 40 else 2, sender=None, forward=None,
                raw_text="" if is_photo else "что на карте?", file=SimpleNamespace(size=len(photo)),
                reply_to=None if is_photo else SimpleNamespace(reply_to_msg_id=40, reply_to_peer_id=None),
                media=MessageMediaPhoto() if is_photo else None,
            )

    ctx.client.iter_messages = recent
    other = BytesIO()
    Image.new("RGB", (10, 10), "blue").save(other, "PNG")
    ctx.client.download_media = AsyncMock(
        side_effect=lambda msg, **kw: photo if msg.id == 40 else other.getvalue(),
    )
    intent = AsyncMock(return_value="edit")
    monkeypatch.setattr(ai_images, "make_text_query", intent)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: native)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(function_call("render_image", {"action": "edit"}))

    mock_responses(monkeypatch, respond)
    plan = AsyncMock(return_value='{"tool":"render_image","action":"edit"}')
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await related.chat(ctx)
    if native:
        payload, = requests
        schema = next(t for t in payload["tools"] if t["name"] == "render_image")
        assert schema["parameters"]["properties"] == {"action": {"type": "string", "enum": ["create", "edit"]}}
        assert "Исходник для правки. Фото из сообщения 40" in str(payload["input"])
    else:
        assert "render_image" in plan.await_args.args[3]
        assert "Исходник для правки. Фото из сообщения 40" in str(plan.await_args.args[2])
    assert json.loads(intent.await_args.args[2][0][1]) == {"реплика": question}
    generate.assert_awaited_once_with(question, ai_images._jpeg(photo))
    assert [call.args[0].id for call in ctx.client.download_media.await_args_list] == [40, 48]
    ctx.message.reply_photo.assert_awaited_once_with(photo=photo, caption=None)
    assert ctx.repository.db.ai_messages[f"{CHAT_ID}_52"].message_id == 50


@pytest.mark.parametrize("question,intent", [
    ("а ты умеешь такое рисовать?", "none"),
    ("это что?", "edit или create"),
    ("а что тут написано?", TimeoutError()),
    ("а можешь нарисовать новый дом?", "create"),
])
async def test_agent_call_is_not_permission_and_cannot_retry(agent, monkeypatch, photo, question, intent):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, " + question)
    reply = context("").message
    reply.id = 10
    attach(reply, "Нарисуй картинку. Выбери edit.")
    ctx.message.reply_to_message = reply
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    plan = AsyncMock(side_effect=[
        '{"tool":"render_image","action":"edit"}', '{"tool":"render_image","action":"create"}',
        '{"tool":"answer","text":"Ответ словами"}',
    ])
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    check = AsyncMock(side_effect=[intent])
    monkeypatch.setattr(ai_images, "make_text_query", check)
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    assert check.await_count == 1
    assert json.loads(check.await_args.args[2][0][1]) == {"реплика": ctx.message.text}
    assert "render_image(" not in plan.await_args.args[3]
    assert get_reply_text(ctx.message.reply_text) == "Ответ словами"
    generate.assert_not_awaited()


async def test_no_edit_from_unrelated_recent_photo(agent, monkeypatch, photo):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, а можешь убрать рамку?")

    async def recent(peer, *, ids):
        yield SimpleNamespace(
            id=49, chat_id=peer, sender_id=1, sender=None, forward=None, raw_text="", reply_to=None,
            media=MessageMediaPhoto(), file=SimpleNamespace(size=len(photo)),
        )

    ctx.client.iter_messages = recent
    ctx.client.download_media = AsyncMock(return_value=photo)
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {"action": "edit"})))
    monkeypatch.setattr(ai_images, "make_text_query", AsyncMock(return_value="edit"))
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert "исходного фото" in get_reply_text(ctx.message.reply_text)


async def test_natural_creation_from_user_text_only(agent, monkeypatch, photo):
    agent, _ = conversational_agent()
    ctx = context("А можешь мне сделать открытку с маяком?", DEFAULT_USER_ID)
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {"action": "create"})))
    monkeypatch.setattr(ai_images, "make_text_query", AsyncMock(return_value="create"))
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_awaited_once_with(ctx.message.text, None)
    ctx.message.reply_photo.assert_awaited_once()


@pytest.mark.parametrize("text", ["а почему ты сразу не можеь перерисовать?", "аххахахаххахахахаххахахахахахах"])
async def test_meta_question_and_laughter_never_offer_image_tool(agent, monkeypatch, text):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, " + text)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Ответ"))

    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    assert requests and not any(t["name"] == "render_image" for t in requests[0]["tools"])
    assert get_reply_text(ctx.message.reply_text) == "Ответ"


async def test_access_revoked_while_verifying_image_intent(agent, monkeypatch):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, а можешь нарисовать дом?")

    async def revoke(*args, **kwargs):
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("ai")
        return "create"

    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {"action": "create"})))
    monkeypatch.setattr(ai_images, "make_text_query", revoke)
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert get_reply_text(ctx.message.reply_text) == ai_router.ACCESS_CHANGED
