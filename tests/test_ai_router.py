"""Tests for the /ai online/offline router."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.data.models.ai_message import AiMessage
from steward.data.models.user import User
from steward.features import ai, ai_related
from steward.features._special import ai_router
from steward.features.ai import _last_user_text, _needs_web
from steward.helpers import ai_context
from tests.conftest import make_context, make_text_context


def test_last_user_text_picks_most_recent():
    msgs = [
        ("user", "первый"),
        ("assistant", "ответ"),
        ("user", "второй"),
    ]
    assert _last_user_text(msgs) == "второй"


def test_last_user_text_empty():
    assert _last_user_text([]) == ""
    assert _last_user_text([("assistant", "только бот")]) == ""


class TestNeedsWeb:
    async def test_returns_true_on_yes(self, monkeypatch):
        async def fake_query(*args, **kwargs):
            return "YES"

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("что сегодня в новостях?") is True

    async def test_returns_false_on_no(self, monkeypatch):
        async def fake_query(*args, **kwargs):
            return "NO"

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("расскажи анекдот") is False

    async def test_case_insensitive(self, monkeypatch):
        async def fake_query(*args, **kwargs):
            return "yes please"

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("test") is True

    async def test_empty_text_skips_classifier(self, monkeypatch):
        called = []

        async def fake_query(*args, **kwargs):
            called.append(True)
            return "YES"

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("") is False
        assert await _needs_web("   ") is False
        assert called == []

    async def test_falls_back_to_offline_on_error(self, monkeypatch):
        async def fake_query(*args, **kwargs):
            raise RuntimeError("classifier down")

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("что угодно") is False

    async def test_garbage_response_treated_as_no(self, monkeypatch):
        async def fake_query(*args, **kwargs):
            return "не понимаю вопроса"

        monkeypatch.setattr("steward.features.ai.make_text_query", fake_query)
        assert await _needs_web("вопрос") is False


async def test_followup_classification_includes_topic_outside_instructions(monkeypatch):
    classify = AsyncMock(return_value="YES")
    monkeypatch.setattr("steward.features.ai.make_text_query", classify)
    assert await _needs_web("А завтра?", "Сегодня в Минске дождь.")
    _, _, messages, instructions = classify.await_args.args
    assert messages[-1] == ("user", "А завтра?")
    assert "Минске" in messages[0][1] and "Минске" not in instructions


@pytest.mark.parametrize("text", [
    "спасибо", "кто такой дворецкий?", "ДворецкийМой, привет",
    "Уважаемый, привет", "@testbot, привет", "/aimodel", "/ai@otherbot привет",
])
@pytest.mark.parametrize("reply_kind", ["none", "notification", "forward"])
async def test_unaddressed_messages_stay_out_of_ai(monkeypatch, text, reply_kind):
    ctx = make_text_context(text)
    ctx.bot.username = "testbot"
    if reply_kind != "none":
        previous = SimpleNamespace(text="Служебное сообщение", id=11, from_user=SimpleNamespace(id=12), forward_origin=None)
        if reply_kind == "notification":
            previous.from_user.id = ctx.bot.id
        else:
            previous.forward_origin = SimpleNamespace(sender_user=ctx.bot)
        ctx.message.reply_to_message = previous
    query = AsyncMock()
    monkeypatch.setattr(ai_router, "make_text_query", query)
    assert not await ai_related.AiRelatedFeature().chat(ctx)
    assert not await ai_router.AiRouterHandler([]).chat(ctx)
    query.assert_not_awaited()
    ctx.message.reply_text.assert_not_awaited()


@pytest.mark.parametrize("first", ["ДВОРЕЦКИЙ! Подскажи", "/ai", "/ai@testbot"])
async def test_addressed_conversation_continues_across_replies(monkeypatch, first):
    ctx = make_context(first[1:], "Подскажи") if first.startswith("/") else make_text_context(first)
    repo = ctx.repository
    replies = iter([21, 23, 25])
    stream = AsyncMock()

    async def send(target, chunks, *, placeholder_upgrade):
        if placeholder_upgrade is not None:
            await placeholder_upgrade
        await chunks
        return SimpleNamespace(id=next(replies))

    monkeypatch.setattr(ai_context, "stream_reply", send)
    monkeypatch.setattr(ai_context, "_get_message_by_id", AsyncMock(return_value=None))
    monkeypatch.setattr(ai_context, "_remember_facts_bg", AsyncMock())
    monkeypatch.setattr(ai, "_online_aware_placeholder", AsyncMock(return_value=None))
    monkeypatch.setattr(ai, "_needs_web", AsyncMock(return_value=False))
    monkeypatch.setattr(ai, "_offline_stream", stream)
    monkeypatch.setattr(ai_related, "get_ai_stream_handler", lambda handler: stream if handler == "ai" else None)
    monkeypatch.setattr(ai_related, "get_ai_quick_handler", lambda _: None)
    monkeypatch.setattr(ai_router, "make_text_query", AsyncMock(return_value='{"tool":"chat"}'))
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)

    ctx.message.id = 20
    feature = ai.AIFeature() if first.startswith("/") else ai_router.AiRouterHandler([])
    assert await feature.chat(ctx)
    continuation = ai_related.AiRelatedFeature()
    for parent in (21, 23):
        assert repo.db.ai_messages[f"{ctx.message.chat.id}_{parent}"].explicit_dialogue
        ctx = make_text_context("А подробнее?", repo=repo)
        ctx.message.id = parent + 1
        ctx.message.reply_to_message = make_text_context("Ответ бота").message
        ctx.message.reply_to_message.id = parent
        assert await continuation.chat(ctx)
    assert stream.await_count == 3


async def test_dialogue_attributes_each_turn_and_stand_to_its_telegram_author(monkeypatch):
    ctx = make_text_context("Дворецкий, как дела?", user_id=101)
    ctx.bot.id = 1
    ctx.message.id = 20
    ctx.message.from_user.first_name = "Ivan"
    ctx.message.from_user.last_name = "Mautin"
    ctx.message.from_user.username = "ivan"
    repo = ctx.repository
    chat_id = ctx.message.chat.id
    repo.db.users = [
        User(id=101, first_name="Ivan", username="ivan", chat_ids=[chat_id]),
        User(
            id=102, first_name="Alex", username="alex", chat_ids=[chat_id],
            stand_name="Лёшка-буханка", stand_description="Описание Алекса",
        ),
    ]
    history = {}
    reply_ids = iter((21, 23))

    async def send(target, chunks, *, placeholder_upgrade):
        if placeholder_upgrade is not None:
            await placeholder_upgrade
        await chunks
        return SimpleNamespace(id=next(reply_ids))

    monkeypatch.setattr(
        ai_context, "_get_message_by_id", AsyncMock(side_effect=lambda _, chat, mid: history.get(mid)),
    )
    monkeypatch.setattr(ai_context, "stream_reply", send)
    monkeypatch.setattr(ai_context, "_remember_facts_bg", AsyncMock())
    monkeypatch.setattr(ai, "_online_aware_placeholder", AsyncMock(return_value=None))
    monkeypatch.setattr(ai, "_needs_web", AsyncMock(return_value=False))
    stream = AsyncMock()
    monkeypatch.setattr(ai, "_offline_stream", stream)
    monkeypatch.setattr(ai_router, "make_text_query", AsyncMock(return_value='{"tool":"chat"}'))
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)

    def author(turn):
        return json.loads(turn[1].split("\n", 1)[0].removeprefix(ai_context.AUTHOR_PREFIX))

    assert await ai_router.AiRouterHandler([]).chat(ctx)
    _, messages = stream.call_args.args
    assert messages[0] == ("system", ai_context.DIALOGUE_SYSTEM_HINT)
    assert author(messages[-1])["имя"] == "Ivan Mautin"
    assert _last_user_text(messages) == "как дела?"
    profile = json.loads(messages[-2][1].split("\n", 1)[1])
    assert profile["стенд"] == "Лёшка-буханка"
    assert profile["участник"]["username"] == "alex"
    assert profile["участник"]["номер"] != author(messages[-1])["номер"]

    followup = make_text_context("А кто спрашивал?", user_id=102, repo=repo)
    followup.bot.id = ctx.bot.id
    followup.message.id = 22
    followup.message.from_user.first_name = "Alex"
    followup.message.from_user.username = "alex"
    followup.message.reply_to_message = make_text_context("Всё хорошо!", user_id=ctx.bot.id).message
    followup.message.reply_to_message.id = 21
    history[20] = SimpleNamespace(
        id=20, reply_to=None, raw_text=ctx.message.text, sender_id=101, sender=None, forward=None,
    )
    monkeypatch.setattr(ai_related, "get_ai_stream_handler", lambda _: ai._ai_stream)
    monkeypatch.setattr(ai_related, "get_ai_quick_handler", lambda _: None)

    assert await ai_related.AiRelatedFeature().chat(followup)
    _, messages = stream.call_args.args
    assert author(messages[-3])["username"] == "ivan"
    assert messages[-2][0] == "assistant"
    assert ai_context.dialogue_message_text(messages[-2][1]) == "Всё хорошо!"
    assert author(messages[-1])["имя"] == "Alex"
    profile = json.loads(messages[-4][1].split("\n", 1)[1])
    assert profile["участник"]["номер"] == author(messages[-1])["номер"]
    ai._needs_web.assert_awaited_with("А кто спрашивал?", "Всё хорошо!")


@pytest.mark.parametrize("forwarded", [False, True])
async def test_reply_targets_original_author_even_when_telegram_history_is_unavailable(forwarded):
    ctx = make_text_context("Дворецкий, кто это?", user_id=10)
    ctx.message.id = 100
    ctx.message.from_user.first_name = "Kirill"
    ctx.client = None
    ivan = SimpleNamespace(id=11, first_name="Ivan", last_name="Mautin", username="vmt1n")
    target = make_text_context("Это лютая имба", user_id=11).message
    target.id = 50
    target.from_user = ivan
    if forwarded:
        target.from_user = ctx.message.from_user
        target.forward_origin = SimpleNamespace(type="user", sender_user=ivan)
    ctx.message.reply_to_message = target
    ctx.message.quote = SimpleNamespace(text="лютая имба")

    messages = await ai_context._dialogue_messages(ctx, "кто это?", "ai")
    target_info, question_info = [
        json.loads(body.partition("\n")[0].removeprefix(ai_context.AUTHOR_PREFIX))
        for _, body in messages
    ]
    assert question_info["имя"] == "Kirill"
    assert question_info["ответ_на"] == target_info["сообщение"] == 50
    assert question_info["цитата"] == "лютая имба"
    if forwarded:
        assert target_info["имя"] == "Kirill"
        target_info = target_info["переслано_от"]
    assert target_info["имя"] == "Ivan Mautin"
    assert target_info["username"] == "vmt1n"


async def test_recent_context_is_bounded_to_same_chat_and_topic_and_deduplicates_reply():
    ctx = make_text_context("Дворецкий, продолжай")
    ctx.message.id = 101
    ctx.message.is_topic_message = True
    ctx.message.message_thread_id = 5
    direct = make_text_context("Точный вопрос").message
    direct.id = 98
    ctx.message.reply_to_message = direct
    chat_id = ctx.message.chat.id
    calls = []

    async def recent(peer, *, ids):
        calls.append((peer, ids))
        for mid in ids:
            topic = 6 if mid == 100 else 5
            yield SimpleNamespace(
                id=mid, chat_id=999 if mid == 99 else chat_id,
                reply_to=SimpleNamespace(
                    forum_topic=True, reply_to_top_id=topic, reply_to_msg_id=topic,
                    reply_to_peer_id=None,
                ),
                raw_text=f"реплика {mid}", sender_id=10, sender=None, forward=None,
            )

    ctx.client.iter_messages = recent
    ctx.client.get_messages = AsyncMock(return_value=None)
    messages = await ai_context._dialogue_messages(ctx, "продолжай", "ai")
    background = json.loads(messages[0][1].partition("\n")[2])
    assert [entry["сообщение"] for entry in background] == list(range(79, 98))
    assert ai_context.dialogue_message_text(messages[-2][1]) == "Точный вопрос"
    assert ai_context.dialogue_message_text(messages[-1][1]) == "продолжай"
    assert calls == [(chat_id, list(range(100, 0, -1)))]


async def test_followup_reconstructs_original_reply_and_forward_author(monkeypatch):
    ctx = make_text_context("Нет, я про того, чьё сообщение переслал", user_id=10)
    ctx.bot.id = 1
    ctx.message.id = 302
    bot_reply = make_text_context("Это Лёшка?", user_id=1).message
    bot_reply.id = 301
    ctx.message.reply_to_message = bot_reply
    chat_id = ctx.message.chat.id
    ctx.repository.db.ai_messages[f"{chat_id}_301"] = AiMessage(0, 300, "ai")

    ivan = SimpleNamespace(first_name="Ivan", last_name="Mautin", username="vmt1n")
    forward = SimpleNamespace(sender_id=11, sender=ivan, chat_id=None, chat=None)
    history = {
        300: SimpleNamespace(
            id=300, sender_id=10, sender=ctx.message.from_user, forward=None,
            raw_text="Дворецкий, кто это?",
            reply_to=SimpleNamespace(reply_to_msg_id=299, reply_to_peer_id=None),
        ),
        299: SimpleNamespace(
            id=299, sender_id=10, sender=ctx.message.from_user, forward=forward,
            raw_text="Это лютая имба", reply_to=None,
        ),
    }

    async def unavailable(*args, **kwargs):
        yield None
        raise OSError("history is temporarily unavailable")

    ctx.client.iter_messages = unavailable
    monkeypatch.setattr(
        ai_context, "_get_message_by_id", AsyncMock(side_effect=lambda _, chat, mid: history.get(mid)),
    )
    messages = await ai_context._dialogue_messages(ctx, ctx.message.text, "ai")
    assert [role for role, _ in messages] == ["user", "user", "assistant", "user"]
    details = [
        json.loads(body.partition("\n")[0].removeprefix(ai_context.AUTHOR_PREFIX))
        for _, body in messages
    ]
    assert details[0]["переслано_от"]["имя"] == "Ivan Mautin"
    assert [entry["ответ_на"] for entry in details[1:]] == [299, 300, 301]


@pytest.mark.parametrize(("incoming", "model_output", "requested", "notify"), [
    ("/ai позови Ваню", "[[mention:1|Ваня]]\nIvan, Ваня, Кирилл зовёт.", True, True),
    ("/ai позови Ваню", "[[mention:999|Ваня]]\nКирилл зовёт.", True, False),
    ("/ai не тегай Ваню", "Хорошо.", False, False),
    ("/ai позови Ваню, но без уведомления", "Хорошо.", False, False),
    ("/ai позови Ваню, но не нужно пинговать", "Хорошо.", False, False),
    ("/ai упомяни Ваню в рассказе", "Хорошо.", False, False),
])
async def test_ai_notification_is_a_new_reply_only_for_explicit_resolved_mention(
    monkeypatch, incoming, model_output, requested, notify,
):
    ctx = make_context("ai", incoming.removeprefix("/ai "))
    ctx.message.id = 40
    ctx.message.reply_text.return_value = SimpleNamespace(id=41)
    ctx.repository.db.users = [
        User(id=123, first_name="Ivan", username="vmt1n", chat_ids=[ctx.message.chat.id]),
    ]

    async def stream(uid, messages):
        assert ("Кого можно позвать" in str(messages)) == requested
        yield model_output

    monkeypatch.setattr(ai, "_offline_stream", stream)
    monkeypatch.setattr(ai, "_needs_web", AsyncMock(return_value=False))
    monkeypatch.setattr(ai, "_online_aware_placeholder", AsyncMock(return_value=None))
    monkeypatch.setattr(ai_context, "_remember_facts_bg", AsyncMock())

    async def edit_placeholder(message, chunks, *, placeholder_upgrade):
        await placeholder_upgrade
        assert [chunk async for chunk in chunks] == ["Хорошо."]
        return SimpleNamespace(id=41)

    monkeypatch.setattr(ai_context, "stream_reply", edit_placeholder)
    assert await ai.AIFeature().chat(ctx)
    if not requested:
        ctx.message.reply_text.assert_not_awaited()
    else:
        ctx.message.reply_text.assert_awaited_once()
        args, kwargs = ctx.message.reply_text.await_args
        assert (kwargs.get("disable_notification") is False) == notify
        if notify:
            assert args[0] == '<a href="tg://user?id=123">Ваня</a>, Кирилл зовёт.'
        else:
            assert args[0] == "Уточни, кого позвать."
        ai._online_aware_placeholder.assert_not_awaited()


async def test_self_mention_uses_only_one_localized_address():
    from steward.helpers.ai_mentions import send_mention_response

    ctx = make_text_context("/ai позови меня")
    await send_mention_response(
        ctx.message, "[[mention:1|Кирилл]]\nКирилл, ты сам себя позвал.",
        [User(id=123, first_name="Kirill")],
    )
    args, _ = ctx.message.reply_text.await_args
    assert args[0] == '<a href="tg://user?id=123">Кирилл</a>, ты сам себя позвал.'


@pytest.mark.parametrize(("root", "allowed"), [
    ("Дворецкий, подскажи", True), ("/ai@testbot привет", True),
    ("/ai@otherbot привет", False), ("/aimodel", False), ("", False), ("привет", False),
])
async def test_legacy_replies_require_an_addressed_ancestor(monkeypatch, root, allowed):
    ctx = make_text_context("ещё")
    ctx.bot.username = "testbot"
    ctx.message.reply_to_message = SimpleNamespace(id=14)
    messages = ctx.repository.db.ai_messages
    messages[f"{ctx.message.chat.id}_14"] = AiMessage(0, 13, "ai")
    messages[f"{ctx.message.chat.id}_12"] = AiMessage(0, 11, "ai")
    history = {
        13: SimpleNamespace(message="продолжай", sender_id=2, reply_to_msg_id=12),
        11: SimpleNamespace(message=root, sender_id=2, reply_to_msg_id=None),
    }
    monkeypatch.setattr(ai_context, "_get_message_by_id", AsyncMock(side_effect=lambda _, chat, mid: history[mid]))
    monkeypatch.setattr(ai_related, "get_ai_stream_handler", lambda _: AsyncMock())
    execute = AsyncMock()
    monkeypatch.setattr(ai_related, "execute_ai_request_streaming", execute)
    assert await ai_related.AiRelatedFeature().chat(ctx) is allowed
    assert execute.await_count == int(allowed)


@pytest.mark.parametrize("chat_id", [-10, 42])
async def test_cross_chat_memory_and_foreign_reply_are_not_injected_into_group(monkeypatch, chat_id):
    from steward.helpers.user_memory import add_facts

    ctx = make_text_context("Привет", user_id=42, chat_id=chat_id)
    ctx.message.id = 40
    ctx.client = None
    ctx.message.reply_to_message = make_text_context("Секрет чужой группы", chat_id=-20).message
    ctx.message.reply_to_message.id = 33
    add_facts(ctx.repository, 42, ["Сохранённый факт"])
    add_facts(ctx.repository, 77, ["Чужая память"])
    ctx.repository.db.users = [
        User(42, "owner", [-10, -20]), User(77, "foreign", [-20], stand_name="X", stand_description="Чужой профиль")
    ]
    assert ai_router._request(ctx.message, "Привет") == "Привет"
    monkeypatch.setattr(ai_context, "stream_reply", AsyncMock(return_value=None))
    stream = lambda uid, messages: messages
    await ai_context.execute_ai_request_streaming(ctx, "Привет", stream, "ai")
    messages = str(ai_context.stream_reply.await_args.args[1])
    assert ("Сохранённый факт" in messages) == (chat_id == 42)
    assert "Чужая память" not in messages and "Чужой профиль" not in messages
    assert "Секрет чужой группы" not in messages
