"""Tests for the /ai online/offline router."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.data.models.ai_message import AiMessage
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
    monkeypatch.setattr(ai_router, "make_text_query", AsyncMock(return_value="AI_ANSWER"))
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)

    ctx.message.id = 20
    feature = ai.AIFeature() if first.startswith("/") else ai_router.AiRouterHandler([])
    assert await feature.chat(ctx)
    continuation = ai_related.AiRelatedFeature()
    for parent in (21, 23):
        assert repo.db.ai_messages[f"{ctx.message.chat.id}_{parent}"].explicit_dialogue
        ctx = make_text_context("А подробнее?", repo=repo)
        ctx.message.id = parent + 1
        ctx.message.reply_to_message = SimpleNamespace(id=parent)
        assert await continuation.chat(ctx)
    assert stream.await_count == 3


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
