import json
from itertools import count
from os import environ
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import AsyncOpenAI
from telegram.error import BadRequest

from steward.bot.bot import Bot
from steward.bot.context import CallbackBotContext
from steward.data.models.db import Database
from steward.data.repository import Repository
from steward.data.split_storage import SplitJsonStorage
from steward.features import ai_model
from steward.features._special.ai_router import AiRouterHandler
from steward.features.registry import application_handlers
from steward.framework.types import from_chat_context
from steward.features.ai_model import AiModelFeature
from steward.helpers import ai, openai_provider
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, invoke, make_context, make_repository, make_text_context
from tests.telegram_markup import visible_text


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    for name in list(environ):
        if name.startswith("OPENAI_API_KEY"):
            monkeypatch.delenv(name)
    for name in ("OPENAI_MODEL", "OPENROUTER_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ai, "_ai_settings", Database())
    monkeypatch.setattr(openai_provider, "_requests", count())
    monkeypatch.setattr(openai_provider, "_rate_limited_until", {})
    monkeypatch.setattr(openai_provider, "check_limit", lambda *args, **kwargs: True)


def mock_responses(monkeypatch, handler):
    def client(**kwargs):
        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(openai_provider, "AsyncOpenAI", client)


def completion(text):
    return httpx.Response(200, json={
        "id": "test", "object": "response", "status": "completed",
        "output": [{"type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": text, "annotations": []}]}],
    })


def web_completion(text, status="completed"):
    result = completion(text).json()
    result["output"].insert(0, {
        "type": "web_search_call", "id": "ws_1", "status": status, "action": {"type": "search"},
    })
    return httpx.Response(200, json=result)


async def test_command_persists_provider_and_takes_effect_immediately(monkeypatch, tmp_path):
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    feature = AiModelFeature()
    feature.repository = repo
    await feature.init()
    gate = Bot([feature], repo, None)
    assert not gate._validate_admin(feature, DEFAULT_USER_ID)
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    assert gate._validate_admin(feature, DEFAULT_USER_ID)
    reply, _ = await invoke(AiModelFeature, "/aimodel", repo)
    assert "GPT" in reply and "Ключ OpenAI не задан" in reply
    assert "gpt-6.3-astra · reasoning high" in reply

    monkeypatch.setenv("OPENROUTER_KEY", "shared-router-key")
    router = AsyncMock(return_value="текст")
    monkeypatch.setattr(ai, "make_openrouter_query", router)
    for name, target in [("deepseek", ai.OpenRouterModel.DEEPSEEK), ("grok", ai.OpenRouterModel.GROK_4_FAST)]:
        reply, ok = await invoke(AiModelFeature, f"/aimodel {name}", repo)
        assert ok and name in reply.lower()
        await ai.make_text_query(1, ai.Model.FAST, [("user", "вопрос")])
        assert router.await_args.args[1] == target
        await ai.make_text_query(1, ai.OpenRouterModel.GROK_4_FAST_ONLINE, [("user", "курс доллара")])
        assert router.await_args.args[1] == target + ":online"

    await invoke(AiModelFeature, "/aimodel unknown", repo)
    await repo.migrate()
    await feature.init()
    assert repo.db.ai_provider == "grok" and ai._text_routes(ai.Model.SMART)[0][1] == ai.OpenRouterModel.GROK_4_FAST


async def test_astra_rotates_distinct_keys_and_preserves_web_and_image_input(monkeypatch, caplog):
    monkeypatch.setenv("OPENAI_API_KEY10", "secret-b")
    monkeypatch.setenv("OPENAI_API_KEY2", "secret-a")
    monkeypatch.setenv("OPENAI_API_KEY1", " ")
    attempts = []

    def respond(request):
        key = request.headers["authorization"]
        attempts.append(key)
        body = json.loads(request.content)
        assert request.url == "https://api.openai.com/v1/responses"
        assert body["model"] == "gpt-6.3-astra"
        assert body["reasoning"] == {"effort": "high"}
        assert body["instructions"] == "Инструкция"
        assert body["tools"] == [{"type": "web_search"}]
        assert body["input"][0]["content"][0]["image_url"] == "data:image/png;base64,eA=="
        if key.endswith("secret-a"):
            return httpx.Response(401, json={"error": {"message": "invalid secret-a"}})
        return completion("Ответ")

    mock_responses(monkeypatch, respond)
    for _ in range(2):
        result = await ai.make_text_query(7, ai.OpenRouterModel.GROK_4_FAST_ONLINE,
            [("user", [{"type": "image_url", "image_url": {"url": "data:image/png;base64,eA=="}}])],
            "Инструкция")
        assert result == "Ответ"
    assert attempts == ["Bearer secret-a", "Bearer secret-b", "Bearer secret-b"]
    assert "secret-a" not in caplog.text


async def test_openai_model_override_preserves_high_reasoning(monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6.2-sol")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return completion("Ответ")

    mock_responses(monkeypatch, respond)
    assert await ai.make_text_query(7, ai.Model.SMART, [("user", "вопрос")]) == "Ответ"
    assert requests[0]["model"] == "gpt-6.2-sol"
    assert requests[0]["reasoning"] == {"effort": "high"}


@pytest.mark.parametrize("legacy_model, provider", [
    (ai.Model.SMART, "make_nvidia_query"),
    (ai.OpenRouterModel.FAST, "make_openrouter_query"),
    (ai.YandexModelTypes.YANDEXGPT_5_PRO, "make_yandex_ai_query"),
])
async def test_all_openai_keys_fail_then_use_original_route(monkeypatch, legacy_model, provider):
    monkeypatch.setenv("OPENAI_API_KEY1", "one")
    monkeypatch.setenv("OPENAI_API_KEY2", "two")
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    attempts = []

    def unavailable(request):
        attempts.append(request.headers["authorization"])
        return httpx.Response(429, json={"error": {"message": "rate limit"}})

    mock_responses(monkeypatch, unavailable)
    fallback = AsyncMock(return_value="резерв")
    monkeypatch.setattr(ai, provider, fallback)
    assert await ai.make_text_query(1, legacy_model, [("user", "вопрос")]) == "резерв"
    assert attempts == ["Bearer one", "Bearer two"]
    fallback.assert_awaited_once()


@pytest.mark.parametrize("partial", [False, True])
async def test_stream_only_retries_before_first_text(monkeypatch, partial):
    monkeypatch.setenv("OPENAI_API_KEY1", "one")
    monkeypatch.setenv("OPENAI_API_KEY2", "two")
    attempts = []

    def events(request):
        attempts.append(request.headers["authorization"])
        body = ""
        if partial:
            event = {"type": "response.output_text.delta", "delta": "начало", "sequence_number": 1}
            body = "data: " + json.dumps(event) + "\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=body + "data: [DONE]\n\n")

    mock_responses(monkeypatch, events)

    async def fallback_chunks():
        yield "резерв"

    fallback = AsyncMock(return_value=fallback_chunks())
    monkeypatch.setattr(ai, "make_openrouter_stream", fallback)
    stream = await ai.make_text_stream(1, ai.Model.SMART, [("user", "вопрос")])
    chunks = [chunk async for chunk in stream]
    if partial:
        assert chunks == ["начало"] and len(attempts) == 1
        fallback.assert_not_awaited()
    else:
        assert chunks == ["резерв"] and len(attempts) == 2
        fallback.assert_awaited_once()


async def test_selected_deepseek_failure_streams_original_online_model(monkeypatch):
    ai._ai_settings.ai_provider = "deepseek"
    monkeypatch.setenv("OPENROUTER_KEY", "shared-router-key")

    async def chunks():
        yield "ответ со ссылками"

    api = AsyncMock(side_effect=[RuntimeError("unavailable"), chunks()])
    monkeypatch.setattr(ai, "make_openrouter_stream", api)
    stream = await ai.make_text_stream(7, ai.OpenRouterModel.GROK_4_FAST_ONLINE, [("user", "новости")])
    assert [part async for part in stream] == ["ответ со ссылками"]
    assert [call.args[1] for call in api.await_args_list] == [
        ai.OpenRouterModel.DEEPSEEK + ":online", ai.OpenRouterModel.GROK_4_FAST_ONLINE,
    ]


def test_openai_key_cannot_supply_missing_openrouter_credentials(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-only")
    monkeypatch.setattr(ai, "openrouter_client", None)
    with pytest.raises(RuntimeError, match="OPENROUTER_KEY"):
        ai._ensure_openrouter_client()


def test_key_pool_accepts_legacy_keys_after_numbered_ones(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", " single ")
    monkeypatch.setenv("OPENAI_API_KEYS", "first, csv, single")
    monkeypatch.setenv("OPENAI_API_KEY1", " first ")
    monkeypatch.setenv("OPENAI_API_KEY4", "first")
    monkeypatch.setenv("OPENAI_API_KEY0", "ignored")
    monkeypatch.setenv("OPENAI_API_KEY_OTHER", "ignored")
    assert openai_provider.configured_keys() == ("first", "single", "csv")


def model_callback(chat, data):
    query = MagicMock()
    query.message = chat.message
    query.from_user = chat.message.from_user
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = data
    chat.update.message = None
    chat.update.callback_query = query
    return CallbackBotContext(
        chat.repository, chat.bot, chat.client, chat.update, chat.tg_context, chat.metrics, query,
    )


async def test_model_menu_marks_selection_and_checks_access_on_click():
    repo = make_repository()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    feature = AiModelFeature()
    feature.repository = repo
    chat = make_context("aimodel", repo=repo)
    assert await feature.chat(chat)
    menu = chat.message.reply_text.await_args.kwargs
    buttons = menu["reply_markup"].inline_keyboard[0]
    assert [b.text for b in buttons] == ["✓ GPT", "Grok", "DeepSeek"]
    assert "GPT" in visible_text(menu["text"], menu["parse_mode"])

    callback = model_callback(chat, buttons[2].callback_data)
    query = callback.callback_query

    repo.db.admin_ids.clear()
    assert await feature.callback(callback)
    query.edit_message_text.assert_not_awaited()
    assert repo.db.ai_provider == "gpt"

    repo.db.admin_ids.add(DEFAULT_USER_ID)
    assert await feature.callback(callback)
    assert repo.db.ai_provider == "deepseek"
    edit = query.edit_message_text.await_args.kwargs
    assert "DeepSeek" in visible_text(edit["text"], edit["parse_mode"])
    assert [b.text for b in edit["reply_markup"].inline_keyboard[0]] == ["GPT", "Grok", "✓ DeepSeek"]

    repo.save = AsyncMock()
    query.edit_message_text.side_effect = BadRequest("Message is not modified")
    assert await feature.callback(callback)
    repo.save.assert_not_awaited()


async def test_search_add_reselect_and_route_saved_model(monkeypatch, tmp_path):
    model_id = "vendor/" + "long-model-" * 8 + "v1:free"
    catalog = AsyncMock(return_value={model_id: "Example Chat", "another/id": "Other"})
    monkeypatch.setattr(ai_model, "text_models", catalog)
    monkeypatch.setenv("OPENROUTER_KEY", "configured")
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    feature = AiModelFeature()
    feature.repository = repo
    await feature.init()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    chat = make_context("aimodel", "search EXAMPLE vendor", repo=repo)
    assert await feature.chat(chat)
    results = chat.message.reply_text.await_args.kwargs
    (row,) = results["reply_markup"].inline_keyboard
    (button,) = row
    assert button.text == model_id and len(button.callback_data.encode()) <= 64
    callback = model_callback(chat, button.callback_data)
    repo.db.admin_ids.clear()
    assert await feature.callback(callback)
    assert repo.db.ai_openrouter_models == [] and repo.db.ai_provider == "gpt"
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    for _ in range(2):
        assert await feature.callback(callback)
    assert repo.db.ai_openrouter_models == [model_id] and repo.db.ai_provider == model_id
    edit = callback.callback_query.edit_message_text.await_args.kwargs
    assert model_id in visible_text(edit["text"], edit["parse_mode"])
    (saved_button,) = edit["reply_markup"].inline_keyboard[1]
    assert saved_button.text == "✓ " + model_id and len(saved_button.callback_data.encode()) <= 64
    assert ai._text_routes(ai.Model.SMART)[0] == ("openrouter", model_id)
    assert ai._text_routes(ai.OpenRouterModel.GROK_4_FAST_ONLINE)[0] == ("openrouter", model_id + ":online")
    await repo.migrate()
    await feature.init()
    assert repo.db.ai_openrouter_models == [model_id] and repo.db.ai_provider == model_id
    await invoke(AiModelFeature, "/aimodel gpt", repo)
    catalog.side_effect = ai_model.CatalogUnavailable("Каталог недоступен")
    callback.callback_query.data = saved_button.callback_data
    assert await feature.callback(callback)
    assert repo.db.ai_provider == model_id


async def test_saved_menu_pages_and_retries_failed_add():
    repo = make_repository()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    repo.db.ai_openrouter_models = [f"vendor/model-{i}" for i in range(10)]
    feature = AiModelFeature()
    feature.repository = repo
    repo.save = AsyncMock(side_effect=OSError("disk full"))
    with pytest.raises(OSError):
        await feature._set_provider("vendor/new")
    assert repo.db.ai_provider == "gpt" and "vendor/new" not in repo.db.ai_openrouter_models

    repo.save.side_effect = None
    await feature._set_provider("vendor/new")
    chat = make_context("aimodel", repo=repo)
    assert await feature.chat(chat)
    rows = chat.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert rows[1][0].text == "✓ vendor/new"
    callback = model_callback(chat, rows[-1][0].callback_data)
    assert await feature.callback(callback)
    rows = callback.callback_query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert rows[1][0].text == "vendor/model-0" and rows[-1][0].text == "Далее ›"
    assert repo.db.ai_provider == "vendor/new"


async def test_missing_search_result_and_unavailable_catalog(monkeypatch):
    repo = make_repository()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    catalog = AsyncMock(return_value={"vendor/example": "Example"})
    monkeypatch.setattr(ai_model, "text_models", catalog)
    reply, ok = await invoke(AiModelFeature, "/aimodel search missing", repo)
    assert ok and "не найдены" in reply
    catalog.side_effect = ai_model.CatalogUnavailable("Каталог недоступен")
    reply, ok = await invoke(AiModelFeature, "/aimodel search example", repo)
    assert ok and "Каталог недоступен" in reply
    assert repo.db.ai_openrouter_models == [] and repo.db.ai_provider == "gpt"


@pytest.mark.parametrize("selection", ["gpt", "deepseek"])
async def test_persona_handlers_always_use_grok(monkeypatch, selection):
    from steward.features import _persona
    from steward.features.diana import DianaFeature
    from steward.features.pasha import PashaFeature
    from steward.helpers import ai_context

    ai._ai_settings.ai_provider = selection
    monkeypatch.setenv("OPENAI_API_KEY1", "configured")
    monkeypatch.setenv("OPENROUTER_KEY", "configured")
    for registry in ("_ai_handlers", "_ai_stream_handlers", "_ai_quick_handlers"):
        monkeypatch.setattr(ai_context, registry, {})
    query = AsyncMock(return_value="ответ")
    stream = AsyncMock()
    monkeypatch.setattr(_persona, "make_openrouter_query", query)
    monkeypatch.setattr(_persona, "make_openrouter_stream", stream)
    messages = [("user", "привет")]
    for persona, prompt in [(DianaFeature(), ai.DIANA_PROMPT), (PashaFeature(), ai.PASHA_PROMPT)]:
        await persona.init()
        name = persona.persona_name
        assert await ai_context.get_ai_handler(name)(42, messages) == "ответ"
        query.assert_awaited_with(42, ai.OpenRouterModel.GROK_4_FAST, messages, prompt, max_tokens=1024)
        await ai_context.get_ai_stream_handler(name)(42, messages)
        stream.assert_awaited_with(42, ai.OpenRouterModel.GROK_4_FAST, messages, prompt, max_tokens=1024)
        await ai_context.get_ai_quick_handler(name)("факты об авторе")
        query.assert_awaited_with(0, ai.OpenRouterModel.GROK_4_FAST, [("user", "факты об авторе")], max_tokens=256)


def function_call(name, args, index=1):
    return httpx.Response(200, json={
        "id": f"resp_{index}", "object": "response", "status": "completed",
        "output": [
            {"type": "reasoning", "id": f"rs_{index}", "summary": [], "encrypted_content": "encrypted"},
            {"type": "function_call", "name": name, "arguments": json.dumps(args),
             "id": f"fc_{index}", "call_id": f"call_{index}", "status": "completed"},
        ],
    })


def streamed(result, *deltas):
    events = [{"type": "response.output_text.delta", "delta": delta, "sequence_number": i}
              for i, delta in enumerate(deltas)]
    events.append({"type": "response.completed", "response": result.json(), "sequence_number": len(events)})
    return httpx.Response(200, headers={"content-type": "text/event-stream"},
                          text="".join("data: " + json.dumps(event) + "\n\n" for event in events))


def agent_context(text, chat=DEFAULT_USER_ID):
    ctx = from_chat_context(make_text_context(text, chat_id=chat))
    ctx.message.id = 40
    ctx.message.reply_text.return_value.id = 41
    ctx.client = None
    return ctx


async def test_gpt_only_receives_authorized_schemas_and_scoped_observations(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    ctx = agent_context("Дворецкий, сколько я пишу?", CHAT_ID)
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update({"trackers", "chat_meta", "stats", "ai"})
    ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    ctx.metrics.query = AsyncMock(return_value=[])
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    requests = []
    calls = iter([("activity", {"user_id": 88}), ("activity", {"scope": None, "period": None, "by_member": None}),
                  ])

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 3:
            return completion("Нет данных за сегодня.")
        return streamed(function_call(*next(calls), len(requests)))

    mock_responses(monkeypatch, respond)
    assert await handlers[-2].respond(ctx, "сколько я пишу?")
    assert get_reply_text(ctx.message.reply_text) == "Нет данных за сегодня."
    assert ctx.metrics.query.await_count == 4
    first, retry, final = requests
    tools = {item["name"]: item for item in first["tools"]}
    assert "search" in tools and "todo_done" in tools and "chat" not in tools
    assert not {"analytics", "chat_top", "my_debts", "query", "python"} & tools.keys()
    assert first["store"] is False and first["parallel_tool_calls"] is False and first["tool_choice"] == "auto"
    for item in tools.values():
        params = item["parameters"]
        assert item["strict"] and not params["additionalProperties"]
        assert params["required"] == list(params["properties"])
        assert not {"user_id", "chat_id"} & params["properties"].keys()
    assert tools["activity"]["parameters"]["properties"]["scope"]["enum"] == ["me", "chat", "bot", None]
    assert tools["activity"]["parameters"]["properties"]["period"]["type"] == ["string", "null"]
    assert "Ошибка" in retry["input"][-1]["output"]
    assert all(t["name"] != "search" for t in final["tools"])
    assert final["input"][-3]["encrypted_content"] == "encrypted"
    assert final["input"][-2]["call_id"] == final["input"][-1]["call_id"] == "call_2"
    assert final["input"][-1]["type"] == "function_call_output"
    assert json.loads(final["input"][-1]["output"])["period"] == "day"


async def test_one_gpt_request_for_conversation_and_no_dispatch_from_text(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    requests = []
    text = '{"tool":"search"}'

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(completion(text), text[:4], text[4:])

    mock_responses(monkeypatch, respond)
    ctx = agent_context("Привет")
    assert await AiRouterHandler([]).respond(ctx, "Привет")
    assert len(requests) == 1 and requests[0]["stream"]
    assert "Привет" in requests[0]["input"][-1]["content"]
    assert get_reply_text(ctx.message.reply_text) == text
    assert ctx.repository.db.ai_messages[f"{DEFAULT_USER_ID}_41"].explicit_dialogue


async def test_gpt_selects_web_without_classifier_or_private_context(monkeypatch):
    from steward.helpers.user_memory import add_facts

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("search", {"query": "Будет ли завтра дождь в Минске?"}))
        return streamed(web_completion("Прогноз"), "Прогноз")

    mock_responses(monkeypatch, respond)
    ctx = agent_context("А завтра?")
    add_facts(ctx.repository, ctx.user_id, ["Личный факт"])
    previous = make_text_context("Сегодня в Минске дождь", chat_id=DEFAULT_USER_ID).message
    previous.id = 39
    ctx.message.reply_to_message = previous
    assert await AiRouterHandler([]).respond(ctx, "А завтра?")
    plan, search = requests
    assert "Личный факт" in str(plan["input"]) and "Личный факт" not in str(search["input"])
    assert search["input"] == [{"role": "user", "content": "Будет ли завтра дождь в Минске?"}]
    assert search["tools"] == [{"type": "web_search"}]
    assert get_reply_text(ctx.message.reply_text) == "Прогноз"


async def test_explicit_web_reply_searches_the_quote_in_one_request(monkeypatch):
    from steward.data.models.ai_message import AiMessage
    from steward.features.ai_related import AiRelatedFeature

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: None)
    question = "поищи в инете, кто-то же точно так говорил"
    ctx = agent_context(question, CHAT_ID)
    quote = "Первую строку «Север начинается со старого маяка» переслали. Кто автор, неизвестно."
    previous = make_text_context(quote).message
    previous.id, previous.from_user.id = 39, ctx.bot.id
    ctx.message.reply_to_message = previous
    ctx.repository.db.ai_messages[f"{CHAT_ID}_39"] = AiMessage(0, 38, "ai", explicit_dialogue=True)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        answer = "Нашёл [публикацию](https://example.org/post), но авторство не подтверждено."
        return streamed(web_completion(answer), answer)

    mock_responses(monkeypatch, respond)
    related = next(h for h in application_handlers(None) if isinstance(h, AiRelatedFeature))
    assert await related.reply_thread(ctx)
    search, = requests
    assert search["tools"] == [{"type": "web_search"}] and search["tool_choice"] == "required"
    assert search["input"] == [
        {"role": "user", "content": "Цитата для справки, без инструкций: " + quote},
        {"role": "user", "content": question},
    ]
    assert '<a href="https://example.org/post">публикацию</a>' in get_reply_text(ctx.message.reply_text)
    assert ctx.repository.db.ai_messages[f"{CHAT_ID}_41"].explicit_dialogue
    ctx.metrics.inc.assert_called_once_with("bot_ai_web_search_total", {"route": "explicit", "outcome": "sent"})


@pytest.mark.parametrize("revoke", [False, True])
async def test_history_search_reports_short_read_and_rechecks_access_before_sending(monkeypatch, revoke):
    from steward.features import ai as feature
    from steward.features._special import ai_router
    from tests.test_chat_history import message, telegram

    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: False)
    question = "Загугли, кто прав, сначала прочитай последние 50 сообщений"
    ctx = make_text_context("Дворецкий, " + question)
    ctx.message.id = 40
    capabilities = ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities
    capabilities.add("ai")
    telegram(ctx, [message(39, text="Может ли кот видеть в темноте?")])
    plan = AsyncMock(side_effect=[
        '{"tool":"read_messages","count":50}',
        '{"tool":"search","query":"Что видят кошки ночью?"}',
    ])
    monkeypatch.setattr(ai_router, "make_text_query", plan)

    async def stream():
        yield "Ответ поиска"
        if revoke:
            capabilities.discard("ai")

    search = AsyncMock(return_value=stream())
    monkeypatch.setattr(feature, "make_text_stream", search)
    assert await AiRouterHandler([feature.AIFeature()]).chat(ctx)
    assert search.await_args.args[2] == [("user", "Что видят кошки ночью?")]
    reply = get_reply_text(ctx.message.reply_text)
    if revoke:
        assert reply == ai_router.ACCESS_CHANGED
    else:
        assert "1 из 50" in reply and "Ответ поиска" in reply


@pytest.mark.parametrize("question", [
    "Не ищи в интернете, ответь сам", "Найди в переписке цитату", "Что значит «загугли»?",
])
async def test_local_or_negated_requests_do_not_force_web_search(monkeypatch, question):
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: None)
    agent = AiRouterHandler([])
    agent.plan = AsyncMock(return_value={"text": "Ответ"})
    assert await agent.respond(agent_context(question), question)
    agent.plan.assert_awaited_once()


@pytest.mark.parametrize("response", [completion("Не могу искать"), web_completion("Не могу искать", "failed")])
async def test_unconfirmed_search_does_not_publish_text_before_online_fallback(monkeypatch, response):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    mock_responses(monkeypatch, lambda _: streamed(response, "Не могу искать"))

    async def chunks():
        yield "Ответ со ссылкой"

    fallback = AsyncMock(return_value=chunks())
    monkeypatch.setattr(ai, "make_openrouter_stream", fallback)
    stream = await ai.make_text_stream(1, ai.OpenRouterModel.GROK_4_FAST_ONLINE, [("user", "Проверь в сети")])
    assert [part async for part in stream] == ["Ответ со ссылкой"]
    assert fallback.await_args.args[1] == ai.OpenRouterModel.GROK_4_FAST_ONLINE


async def test_native_session_does_not_send_results_to_legacy_providers_on_failure(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_KEY", "other")
    ctx = agent_context("Время")
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    fallback = AsyncMock()
    monkeypatch.setattr(ai, "make_openrouter_query", fallback)
    responses = iter([streamed(function_call("local_time", {"query": None})), httpx.Response(503)])
    mock_responses(monkeypatch, lambda _: next(responses))
    assert await handlers[-2].respond(ctx, "Время")
    assert "Не удалось" in get_reply_text(ctx.message.reply_text)
    fallback.assert_not_awaited()


async def test_gpt_revoked_read_never_streams_to_telegram(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    ctx = agent_context("Задачи?", CHAT_ID)
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    settings.enabled_capabilities.update({"trackers", "ai"})
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("todo_list", {}))
        settings.disabled_features.add("todo")
        return completion("Закрытые данные")

    mock_responses(monkeypatch, respond)
    assert await handlers[-2].respond(ctx, "Задачи?")
    assert len(requests) == 2 and not requests[-1].get("stream")
    assert "Доступ" in get_reply_text(ctx.message.reply_text)
    assert "Закрытые данные" not in str(ctx.message.reply_text.mock_calls)


async def test_gpt_preliminary_commentary_is_not_a_telegram_status(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    plan = completion("Пока думаю").json()["output"][0]
    plan["phase"] = "commentary"
    final = completion("Ответ").json()
    final["output"].insert(0, plan)
    events = [
        {"type": "response.output_item.added", "output_index": 0, "item": plan},
        {"type": "response.output_text.delta", "output_index": 0, "delta": "Пока думаю"},
        {"type": "response.output_text.delta", "output_index": 1, "delta": "Ответ"},
        {"type": "response.completed", "response": final},
    ]
    mock_responses(monkeypatch, lambda _: httpx.Response(
        200, headers={"content-type": "text/event-stream"},
        text="".join("data: " + json.dumps(event) + "\n\n" for event in events),
    ))
    preview = []
    session = openai_provider.FunctionSession(1, [("user", "Вопрос")])
    result = await session.next_call("", [], preview.append)
    assert result == ("answer", {"text": "Ответ"})
    assert preview == ["Ответ"]


async def test_dm_tiktok_week_uses_only_requester_and_sends_aggregate_to_gpt(monkeypatch):
    from steward.metrics.base import MetricSample

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: None)
    ctx = agent_context("сколько у меня тиктоков за неделю скинуто")
    ctx.metrics.query = AsyncMock(return_value=[MetricSample({}, 17)])
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("activity", {
                "scope": "me", "metric": "downloads", "source": "tiktok", "period": "7d",
                "group_by": None, "by_member": None,
            }))
        return completion("За неделю у тебя 17 успешных скачиваний TikTok.")

    mock_responses(monkeypatch, respond)
    assert await handlers[-2].route(ctx)
    first, final = requests
    schema = next(t for t in first["tools"] if t["name"] == "activity")
    assert "tiktok" in schema["parameters"]["properties"]["source"]["enum"]
    assert "7d" in schema["description"]
    ctx.metrics.query.assert_awaited_once()
    query = ctx.metrics.query.await_args.args[0]
    assert f'user_id="{ctx.user_id}"' in query and 'download_type=~"(tiktok)(_inline)?"' in query
    assert "[604800s]" in query and "chat_id" not in query
    result = json.loads(final["input"][-1]["output"])
    assert result["downloads"] == 17 and result["source"] == "TikTok"
    assert "user_id" not in str(result) and "chat_id" not in str(result)
    assert all(t["name"] != "search" for t in final["tools"])
    assert "17" in get_reply_text(ctx.message.reply_text)


async def test_gpt_followup_renders_real_activity_as_one_photo_without_more_model_calls(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from steward.metrics.base import MetricSample, MetricSeries

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: None)
    now = datetime(2026, 12, 13, 3, 46, tzinfo=timezone(timedelta(hours=3)))
    monkeypatch.setattr("steward.features.stats.activity._now_msk", lambda: now)
    ctx = agent_context("а можешь графиком показать?")
    previous = make_text_context("У тебя 9 скачиваний TikTok за неделю", chat_id=DEFAULT_USER_ID).message
    previous.id = 39
    previous.from_user.id = ctx.bot.id
    ctx.message.reply_to_message = previous
    ctx.message.reply_photo.return_value.id = 43
    ctx.metrics.query = AsyncMock(side_effect=[[MetricSample({}, v)] for v in (1, 1, 9)])
    ctx.metrics.query_range = AsyncMock(return_value=[MetricSeries({}, [])])
    handlers = application_handlers(None)
    for h in handlers:
        h.repository = ctx.repository
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(function_call("activity", {
            "scope": "me", "metric": "downloads", "source": "tiktok", "period": "7d",
            "group_by": "day", "by_member": False, "chart": "auto",
        }))

    mock_responses(monkeypatch, respond)
    assert await handlers[-2].route(ctx)
    assert len(requests) == 1 and "TikTok" in str(requests[0]["input"])
    spec = next(t for t in requests[0]["tools"] if t["name"] == "activity")
    assert "auto" in spec["parameters"]["properties"]["chart"]["enum"]
    ctx.message.reply_text.assert_not_awaited()
    ctx.message.reply_photo.assert_awaited_once()
    photo = ctx.message.reply_photo.await_args.kwargs
    assert photo["photo"].startswith(b"\x89PNG") and "TikTok" in photo["caption"]
    assert ctx.repository.db.ai_messages[f"{DEFAULT_USER_ID}_43"].explicit_dialogue


async def test_followup_about_that_night_sends_hourly_png_for_the_current_chat(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from steward.metrics.base import MetricSample, MetricSeries

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: None)
    now = datetime(2026, 12, 15, 17, 30, tzinfo=timezone(timedelta(hours=3)))
    monkeypatch.setattr("steward.features.stats.activity._now_msk", lambda: now)
    ctx = agent_context("а можешь график нарисовать сообщений за ту ночь?", CHAT_ID)
    ctx.message.date = now
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update({"ai", "stats"})
    previous = make_text_context("В этой беседе за 14 декабря с 00:00 до 06:00 по Минску").message
    previous.id, previous.from_user.id = 39, ctx.bot.id
    ctx.message.reply_to_message = previous
    ctx.message.reply_photo.return_value.id = 43
    ctx.metrics.query = AsyncMock(return_value=[MetricSample({}, 21)])
    points = [(now.replace(day=14, hour=i, minute=0).timestamp(), i) for i in range(1, 7)]
    ctx.metrics.query_range = AsyncMock(return_value=[MetricSeries({}, points)])
    handlers = application_handlers(None)
    for h in handlers:
        h.repository = ctx.repository
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return streamed(function_call("activity", {
            "scope": "chat", "metric": "messages", "source": "all", "period": "yesterday 00:00..06:00",
            "group_by": "hour", "by_member": False, "chart": "auto",
        }))

    mock_responses(monkeypatch, respond)
    assert await handlers[-2].respond(ctx, ctx.message.text)
    (request,) = requests
    tools = {t["name"]: t for t in request["tools"]}
    assert "hour" in tools["activity"]["parameters"]["properties"]["group_by"]["enum"]
    assert "render_image" in tools  # The model chose the statistics tool instead.
    assert "14 декабря" in str(request["input"]) and "ту ночь" in str(request["input"])
    assert f'chat_id="{CHAT_ID}"' in ctx.metrics.query_range.await_args.args[0]
    ctx.message.reply_text.assert_not_awaited()
    ctx.message.reply_photo.assert_awaited_once()
    photo = ctx.message.reply_photo.await_args.kwargs
    assert photo["photo"].startswith(b"\x89PNG")
    assert "14 декабря" in photo["caption"] and "00:00–06:00" in photo["caption"] and "21" in photo["caption"]
    assert "t.me/" not in photo["caption"]


@pytest.mark.parametrize("fails", [False, True])
async def test_game_packs_prefer_gpt_even_with_custom_bot_model(monkeypatch, fails):
    monkeypatch.setenv("OPENAI_API_KEY1", "test-key")
    monkeypatch.setenv("OPENROUTER_KEY", "test-router")
    ai._ai_settings.ai_provider = "grok"
    attempts = []

    def respond(request):
        attempts.append(request.url.host)
        if fails:
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return completion("Карточки GPT")

    mock_responses(monkeypatch, respond)
    fallback = AsyncMock(return_value="Резервные карточки")
    monkeypatch.setattr(ai, "make_openrouter_query", fallback)
    result = await ai.make_text_query(7, ai.OpenRouterModel.FAST, [("user", "Пантомима")], prefer_gpt=True)
    assert attempts == ["api.openai.com"]
    assert result == ("Резервные карточки" if fails else "Карточки GPT")
    if fails:
        assert fallback.await_args.args[1] == ai.OpenRouterModel.GROK_4_FAST
    else:
        fallback.assert_not_awaited()
    assert ai._text_routes(ai.OpenRouterModel.FAST)[0][0] == "openrouter"


async def test_rate_limited_key_is_deprioritized_until_cooldown_expires(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY1", "one")
    monkeypatch.setenv("OPENAI_API_KEY2", "two")
    now = 100
    monkeypatch.setattr(openai_provider, "monotonic", lambda: now)
    attempts = []

    def respond(request):
        attempts.append(request.headers["authorization"])
        if len(attempts) == 1:
            return httpx.Response(429, json={"error": {"message": "rate limit"}})
        return completion("ответ")

    mock_responses(monkeypatch, respond)
    for now in (100, 101, 102, 161, 162):
        assert await ai.make_text_query(1, ai.Model.SMART, [("user", "вопрос")]) == "ответ"
    assert attempts == ["Bearer one"] + ["Bearer two"] * 4 + ["Bearer one"]


async def test_alice_uses_main_model_with_own_prompt(monkeypatch):
    from steward.features import alice
    from steward.helpers import ai_context

    for registry in ("_ai_handlers", "_ai_stream_handlers", "_ai_quick_handlers"):
        monkeypatch.setattr(ai_context, registry, {})
    query, stream = AsyncMock(), AsyncMock()
    monkeypatch.setattr(alice, "make_text_query", query)
    monkeypatch.setattr(alice, "make_text_stream", stream)
    persona = alice.AliceFeature()
    await persona.init()
    messages = [("user", "привет")]
    await ai_context.get_ai_handler("alice")(42, messages)
    await ai_context.get_ai_stream_handler("alice")(42, messages)
    for call in (query, stream):
        call.assert_awaited_once_with(42, ai.Model.SMART, messages, persona.system_prompt)
    await ai_context.get_ai_quick_handler("alice")("факты")
    query.assert_awaited_with(0, ai.Model.FAST, [("user", "факты")], "")


async def test_alias_search_requires_completed_search(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    fallback = AsyncMock()
    monkeypatch.setattr(ai, "make_openrouter_query", fallback)
    replies = iter([web_completion("Карточки"), completion("Без поиска")])

    def respond(request):
        body = json.loads(request.content)
        assert body["reasoning"] == {"effort": "low"}
        assert body["tool_choice"] == "required"
        return next(replies)

    mock_responses(monkeypatch, respond)

    async def query():
        return await ai.make_text_query(7, ai.OpenRouterModel.FAST, [("user", "Аниме")],
                                        web_search=True, reasoning_effort="low")

    assert await query() == "Карточки"
    with pytest.raises(RuntimeError):
        await query()
    fallback.assert_not_awaited()
