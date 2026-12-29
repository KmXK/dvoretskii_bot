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
from tests.test_ai_model import completion, function_call, mock_responses, streamed, web_completion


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
    return ai_router.AiRouterHandler([ai.AIFeature()])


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
    ("/ai@second_ai что здесь?", CHAT_ID),
    ("что здесь?", DEFAULT_USER_ID), (None, CHAT_ID),
])
async def test_real_router_sees_caption_or_forwarded_reply_without_history(agent, monkeypatch, caption, chat):
    ctx = context("Дворецкий, что здесь?", chat)
    ctx.bot.bot.active_usernames = ("testbot", "second_ai")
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
    assert any(tool["name"] == "render_image" for tool in payload["tools"])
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
async def test_no_generation_without_render_tool(agent, monkeypatch, text):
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
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Текст"))

    mock_responses(monkeypatch, respond)
    draw = AsyncMock()
    monkeypatch.setattr(ai_router, "draw", draw)
    await agent.chat(ctx)
    assert all(t["name"] != "render_image" for r in requests for t in r["tools"])
    draw.assert_not_awaited()


@pytest.mark.parametrize("edit", [None, "перерисуй акварелью", "замени фон на фото на море"])
async def test_direct_request_calls_images_once_and_remembers_telegram_photo(agent, edit, monkeypatch, photo):
    requests = []

    def respond(request):
        if request.url.path == "/v1/responses":
            return streamed(function_call("render_image", {
                "action": "edit" if edit else "create", "prompt": edit or "сгенерируй фотку кота",
                "source_id": 44 if edit else None,
            }))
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
    ctx.message.reply_to_message.id = 42
    attach(ctx.message.reply_to_message)
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {
        "action": "edit", "prompt": "Как на фото", "source_id": 42,
    })))
    ai_images.fetch_tg_file_to.side_effect = TimeoutError()
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert "Не удалось открыть фото" in get_reply_text(ctx.message.reply_text)


@pytest.mark.parametrize("question, explicit", [("где это продаётся?", False), ("найди это в интернете", True)])
async def test_image_search_uses_only_direct_photo(agent, monkeypatch, photo, question, explicit):
    ctx = context("Дворецкий, " + question)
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
        if not explicit and len(requests) == 1:
            return streamed(function_call("search", {"query": question}))
        return streamed(web_completion("Нашёл"), "Нашёл")

    monkeypatch.setattr("steward.helpers.ai._text_routes", lambda _: [("openai", "test")])
    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    if explicit:
        search, = requests
        ctx.client.download_media.assert_not_awaited()
    else:
        plan, search = requests
        assert str(plan["input"]).count("input_image") == 2
    assert str(search["input"]).count("input_image") == 1
    assert "Фоновое фото" not in str(search["input"])
    assert question in str(search["input"])


async def test_timeout_does_not_repeat_paid_image_call(agent, monkeypatch, caplog):
    ctx = context("Дворецкий, нарисуй лису")
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("secret-one", "secret-two"))
    requests = []

    def respond(request):
        if request.url.path == "/v1/responses":
            return streamed(function_call("render_image", {"action": "create", "prompt": "Лиса", "source_id": None}))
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
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {
        "action": "create", "prompt": "Сова", "source_id": None,
    })))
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
    args = {"action": "edit", "prompt": "Добавь солнце на коллаж с картой", "source_id": 40}
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: native)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(function_call("render_image", args))

    mock_responses(monkeypatch, respond)
    plan = AsyncMock(return_value=json.dumps({"tool": "render_image", **args}))
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await related.chat(ctx)
    if native:
        payload, = requests
        schema = next(t for t in payload["tools"] if t["name"] == "render_image")
        assert set(schema["parameters"]["properties"]) == {"action", "prompt", "source_id"}
        assert "Исходник для правки. Фото из сообщения 40" in str(payload["input"])
    else:
        assert "render_image" in plan.await_args.args[3]
        assert "Исходник для правки. Фото из сообщения 40" in str(plan.await_args.args[2])
    generate.assert_awaited_once_with(args["prompt"], ai_images._jpeg(photo))
    assert [call.args[0].id for call in ctx.client.download_media.await_args_list] == [40, 48]
    ctx.message.reply_photo.assert_awaited_once_with(photo=photo, caption=None)
    assert ctx.repository.db.ai_messages[f"{CHAT_ID}_52"].message_id == 50


@pytest.mark.parametrize("args", [
    {"action": "edit", "prompt": " ", "source_id": 20},
    {"action": "create", "prompt": "Кот", "source_id": 20},
    {"action": "edit", "prompt": "Кот", "source_id": "https://example.com"},
])
async def test_invalid_image_arguments_do_not_reach_provider(agent, monkeypatch, args):
    ctx = context("Дворецкий, сделай")
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    plan = AsyncMock(side_effect=[
        json.dumps({"tool": "render_image", **args}), '{"tool":"answer","text":"Уточни"}',
    ])
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    assert get_reply_text(ctx.message.reply_text) == "Уточни"
    generate.assert_not_awaited()


@pytest.mark.parametrize("source_id", [None, 42])
async def test_no_edit_from_unrelated_recent_photo(agent, monkeypatch, photo, source_id):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, а можешь убрать рамку?")

    async def recent(peer, *, ids):
        yield SimpleNamespace(
            id=49, chat_id=peer, sender_id=1, sender=None, forward=None, raw_text="", reply_to=None,
            media=MessageMediaPhoto(), file=SimpleNamespace(size=len(photo)),
        )

    ctx.client.iter_messages = recent
    ctx.client.download_media = AsyncMock(return_value=photo)
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {
        "action": "edit", "prompt": "Убери рамку", "source_id": source_id,
    })))
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert "исходного фото" in get_reply_text(ctx.message.reply_text)
    ctx.client.get_messages.assert_not_awaited()


async def test_natural_creation_uses_planned_prompt(agent, monkeypatch, photo):
    agent, _ = conversational_agent()
    ctx = context("А можешь мне сделать открытку с маяком?", DEFAULT_USER_ID)
    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {
        "action": "create", "prompt": "Открытка с маяком", "source_id": None,
    })))
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_awaited_once_with("Открытка с маяком", None)
    ctx.message.reply_photo.assert_awaited_once()


@pytest.mark.parametrize("text", ["а почему ты сразу не можеь перерисовать?", "аххахахаххахахахаххахахахахахах"])
async def test_model_can_answer_in_words_even_when_render_is_available(agent, monkeypatch, text):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, " + text)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Ответ"))

    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    assert requests and any(t["name"] == "render_image" for t in requests[0]["tools"])
    assert get_reply_text(ctx.message.reply_text) == "Ответ"


async def test_access_revoked_before_rendering(agent, monkeypatch):
    agent, _ = conversational_agent()
    ctx = context("Дворецкий, а можешь нарисовать дом?")

    def revoke():
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("ai")
        return ("test",)

    mock_responses(monkeypatch, lambda _: streamed(function_call("render_image", {
        "action": "create", "prompt": "Дом", "source_id": None,
    })))
    monkeypatch.setattr(ai_images, "configured_keys", revoke)
    generate = AsyncMock()
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    generate.assert_not_awaited()
    assert get_reply_text(ctx.message.reply_text) == ai_router.ACCESS_CHANGED


@pytest.mark.parametrize("native", [True, False])
async def test_short_ai_confirmation_edits_discussed_bot_photo_without_reply(agent, monkeypatch, photo, native):
    ctx = make_context("ai", "так сделай")
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("ai")
    ctx.bot.id = 1
    ctx.message.id = 50
    ctx.message.reply_photo.return_value.id = 51
    ctx.message.from_user.first_name = "Аня"
    actor = ctx.message.from_user.id
    assert actor != ctx.bot.id
    feature = ai.AIFeature()
    feature.agent = agent
    another = BytesIO()
    Image.new("RGB", (20, 10), "blue").save(another, "PNG")

    async def recent(peer, *, ids):
        for mid, sender, text, parent in [
            (49, 77, "", None), (48, 77, "", None), (47, 77, "", None),
            (46, 1, "Я бы сделал обоих пушистыми в одном стиле, оставил плед и попкорн.", 45),
            (45, actor, "Почему кролик игрушечный, а котик реальный? Трюфель коричневый.", None),
            (44, 1, "", 43),
            (43, actor, "Нарисуй Трюфеля с розовым зайчонком, они едят перед сериалом.", None),
        ]:
            yield SimpleNamespace(
                id=mid, chat_id=peer, sender_id=sender, sender=None, forward=None, raw_text=text,
                reply_to=SimpleNamespace(reply_to_msg_id=parent, reply_to_peer_id=None) if parent else None,
                media=None if text else MessageMediaPhoto(), file=SimpleNamespace(size=len(photo)),
            )

    ctx.client.iter_messages = recent
    ctx.client.download_media = AsyncMock(side_effect=lambda msg, **kw: photo if msg.id == 44 else another.getvalue())
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: native)
    prompt = ("Котик Трюфель шоколадно-коричневый, зайчонок розовый. Оба пушистые в одном стиле. "
              "Сохрани плед, попкорн и сериал.")
    args = {"action": "edit", "source_id": 44 if native else None, "prompt": prompt}
    inputs = []

    def respond(request):
        inputs.append(json.loads(request.content)["input"])
        return streamed(function_call("render_image", args))

    mock_responses(monkeypatch, respond)

    async def plan(_, model, history, instructions, **kwargs):
        inputs.append(history)
        return json.dumps({"tool": "render_image", **args})

    monkeypatch.setattr(ai_router, "make_text_query", plan)
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await feature.chat(ctx)
    (dialogue,) = inputs
    for part in ("так сделай", "Исходник для правки. Фото из сообщения 44", "Фото из сообщения 49",
                 "Трюфель коричневый", "плед и попкорн", "розовым зайчонком"):
        assert part in str(dialogue)
    generate.assert_awaited_once_with(prompt, ai_images._jpeg(photo))
    assert ctx.client.download_media.await_count == 3
    ctx.message.reply_photo.assert_awaited_once_with(photo=photo, caption=None)


async def test_json_planner_gets_text_proposal_for_creation_on_yes(agent, monkeypatch, photo):
    ctx = context("Дворецкий, да")

    async def recent(peer, *, ids):
        yield SimpleNamespace(id=49, chat_id=peer, sender_id=1, sender=None, forward=None,
                              raw_text="Нарисовать открытку с маяком?", reply_to=None, media=None)

    ctx.client.iter_messages = recent
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    plan = AsyncMock(return_value=json.dumps({
        "tool": "render_image", "action": "create", "prompt": "Открытка с маяком", "source_id": None,
    }))
    monkeypatch.setattr(ai_router, "make_text_query", plan)
    generate = AsyncMock(return_value=photo)
    monkeypatch.setattr(ai_images, "generate_image", generate)
    assert await agent.chat(ctx)
    assert "Нарисовать открытку с маяком?" in str(plan.await_args.args[2])
    generate.assert_awaited_once_with("Открытка с маяком", None)


def _attach_video(msg, *, document=False, caption=None):
    msg.text, msg.caption = None, caption
    media = SimpleNamespace(file_id="clip-id", file_size=4096, mime_type="video/mp4")
    msg.video = None if document else media
    msg.document = media if document else None
    msg.animation = None


@pytest.mark.parametrize("caption, document, chat", [
    ("Дворецкий, что здесь?", False, CHAT_ID),
    ("/ai@testbot что здесь?", True, CHAT_ID),
    ("что здесь?", False, DEFAULT_USER_ID),
    (None, False, CHAT_ID),
    (None, True, CHAT_ID),
])
async def test_video_reaches_agent_as_one_timestamped_sheet(agent, monkeypatch, tmp_path, caption, document, chat):
    from steward.helpers import video_trim
    from tests.test_voice_video_agent import _clip

    path = tmp_path / "scenes.mp4"
    await _clip(path)
    destinations = []

    async def download(bot, file_id, dest, *, max_bytes):
        assert file_id == "clip-id"
        assert max_bytes == 50 * 1024 * 1024
        destinations.append(dest)
        dest.write_bytes(path.read_bytes())

    monkeypatch.setattr(video_trim, "fetch_tg_file_to", download)
    ctx = context("Дворецкий, что здесь?", chat)
    ctx.client = None
    source = ctx.message
    if not caption:
        source = ctx.message.reply_to_message = context("").message
        source.id = 40
        source.forward_origin = SimpleNamespace(type="hidden_user", sender_user_name="Автор")
    _attach_video(source, document=document, caption=caption)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Три сцены"))

    mock_responses(monkeypatch, respond)
    await Bot([agent], ctx.repository, MagicMock())._dispatch_action(ctx, "chat", None)
    assert get_reply_text(ctx.message.reply_text) == "Три сцены"
    (dest,) = destinations
    assert not dest.parent.exists()
    (payload,) = requests
    label, image, question = payload["input"][-1]["content"]
    assert f"Кадры видео из сообщения {source.id} " in label["text"]
    assert question["text"].endswith("что здесь?")
    assert "clip-id" not in str(payload)
    assert image["type"] == "input_image"
    data = base64.b64decode(image["image_url"].split(",")[1])
    with Image.open(BytesIO(data)) as sheet:
        assert sheet.format == "JPEG" and sheet.size == (3 * 512, 540)
        for i, channel in enumerate([0, 2, 1]):
            x = i * 512
            pixel = sheet.getpixel((x + 80, 80))
            assert pixel[channel] == max(pixel)
            assert sheet.crop((x, 512, x + 120, 540)).convert("L").getextrema()[1] > 200


@pytest.mark.parametrize("kind", ["unaddressed", "forwarded_caption", "animation", "disabled", "foreign", "topic"])
async def test_video_not_loaded_outside_explicit_request(agent, monkeypatch, kind):
    ctx = context("Дворецкий, что здесь?")
    ctx.client = None
    load = AsyncMock(return_value=None)
    monkeypatch.setattr(ai_context, "load_video_frames", load)
    if kind in {"foreign", "topic"}:
        reply = ctx.message.reply_to_message = context("").message
        reply.id = 40
        _attach_video(reply)
        if kind == "foreign":
            reply.chat.id = CHAT_ID - 10
        else:
            reply.is_topic_message, reply.message_thread_id = True, 22
        await ai_context.prepare_dialogue(ctx, "что здесь?")
    else:
        _attach_video(ctx.message, document=kind == "animation",
                      caption="смотрите" if kind == "unaddressed" else "Дворецкий, что здесь?")
        if kind == "forwarded_caption":
            ctx.message.forward_origin = SimpleNamespace(type="hidden_user", sender_user_name="Автор")
        if kind == "animation":
            ctx.message.animation = ctx.message.document
        if kind == "disabled":
            ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.discard("ai")
        await Bot([agent], ctx.repository, MagicMock())._dispatch_action(ctx, "chat", None)
    load.assert_not_awaited()


async def test_oversized_video_is_marked_unavailable_before_download(monkeypatch):
    from steward.helpers import video_trim

    ctx = context("Дворецкий, что в конце?")
    ctx.client = None
    source = ctx.message.reply_to_message = context("").message
    source.id = 40
    _attach_video(source)
    source.video.file_size = 51 * 1024 * 1024
    fetch = AsyncMock()
    monkeypatch.setattr(video_trim, "fetch_tg_file_to", fetch)
    messages, _ = await ai_context.prepare_dialogue(ctx, "что в конце?")
    assert "Кадры видео из сообщения 40 недоступны" in messages[-2][1]
    assert messages[-1][1].endswith("что в конце?")
    fetch.assert_not_awaited()


@pytest.mark.parametrize("mention", ["@testbot", "@second_ai"])
async def test_real_mention_in_reply_to_animation_in_a_member_chat(agent, monkeypatch, mention):
    from steward.bot import inline_agent
    from steward.helpers import guest_inputs
    from telegram import Message

    ctx = context(f"что изображено? {mention}")
    ctx.bot.bot.active_usernames = ("testbot", "second_ai")
    ctx.client = None
    ctx.message.entities = [SimpleNamespace(type="mention")]
    ctx.message.parse_entity.return_value = mention
    ctx.message.has_protected_content = ctx.message.has_media_spoiler = False
    ctx.message.sticker = ctx.message.voice = ctx.message.audio = ctx.message.poll = None
    ctx.message.video_note = ctx.message.video = ctx.message.animation = None
    ctx.message.reply_to_message = Message.de_json({
        "message_id": 41, "date": 1, "chat": {"type": "supergroup", "id": CHAT_ID},
        "animation": {"file_id": "animation", "file_unique_id": "uid", "width": 20, "height": 20, "duration": 1},
    }, None)
    monkeypatch.setattr(inline_agent, "configured_keys", lambda: ("test",))
    load = AsyncMock(return_value=[ai_images.jpeg_part(b"jpeg")])
    monkeypatch.setattr(guest_inputs, "_video_parts", load)
    monkeypatch.setattr(guest_inputs, "fetch_tg_file_to", AsyncMock())
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion("Жук"))

    mock_responses(monkeypatch, respond)
    assert await agent.chat(ctx)
    assert get_reply_text(ctx.message.reply_text) == "Жук"
    assert load.await_args.args[1] is ctx.message.reply_to_message
    assert requests[0]["input"][-1]["content"] == "что изображено?"
    assert "input_image" in str(requests[0]["input"])
