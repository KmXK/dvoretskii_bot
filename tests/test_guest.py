from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message, Update
from telegram.ext import filters

from steward.bot import guest


def _message(query_id="guest-1", chat_id=-100123, text="@dvor, что на картинке?", **fields):
    raw = {
        "message_id": 12,
        "date": 1,
        "chat": {"id": chat_id, "type": "supergroup", "title": "Test"},
        "from": {"id": 77, "is_bot": False, "first_name": "Test", "username": "tester"},
        "text": text,
        "guest_query_id": query_id,
        **fields,
    }
    if "sender_chat" in fields:
        raw.pop("from", None)
    return Message.de_json(raw, None)


def _metrics():
    return MagicMock()


@pytest.fixture(autouse=True)
def reset_guest_dedup(monkeypatch):
    guest._requests.clear()
    monkeypatch.setattr(guest, "check_ai_limit", MagicMock())


async def test_guest_update_filter_matches_guest_message_only():
    guest_update = Update.de_json({"update_id": 1, "guest_message": {
        "message_id": 12,
        "date": 1,
        "chat": {"id": -100123, "type": "supergroup"},
        "from": {"id": 77, "is_bot": False, "first_name": "Test"},
        "text": "@dvor привет",
        "guest_query_id": "guest-1",
    }}, None)
    regular_update = Update.de_json({"update_id": 2, "message": {
        "message_id": 13,
        "date": 1,
        "chat": {"id": -100123, "type": "supergroup"},
        "from": {"id": 77, "is_bot": False, "first_name": "Test"},
        "text": "обычное сообщение",
    }}, None)
    assert filters.UpdateType.GUEST_MESSAGE.check_update(guest_update)
    assert not filters.UpdateType.GUEST_MESSAGE.check_update(regular_update)
    assert "guest_message" in Update.ALL_TYPES


@pytest.mark.parametrize("mention", ["@dvor", "@Dvor_AI", "@dvor @dvor_ai"])
async def test_guest_answer_uses_single_inline_reply_with_the_full_message(monkeypatch, mention):
    import steward.bot.inline_ai as inline_ai

    answer_guest = AsyncMock()
    monkeypatch.setattr(inline_ai, "answer_guest", answer_guest, raising=False)
    bot = MagicMock(username="dvor")
    bot.bot.active_usernames = ("dvor", "dvor_ai")
    bot.answer_guest_query = AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-inline"))
    metrics = _metrics()
    message = _message(text=f"{mention}, что на картинке?")
    client = object()

    await guest.handle_guest_message(bot, message, metrics, client=client)

    bot.answer_guest_query.assert_awaited_once()
    assert bot.answer_guest_query.await_args.args[0] == "guest-1"
    result = bot.answer_guest_query.await_args.args[1]
    assert result.input_message_content.message_text == "Готовлю ответ…"
    answer_guest.assert_awaited_once_with(bot, message, "что на картинке?", "guest-inline", metrics, client=client)
    metrics.inc.assert_called_once_with("bot_ai_guest_total", {"outcome": "sent"})


async def test_guest_dedup_is_scoped_to_chat_and_stops_same_query_replays(monkeypatch):
    import steward.bot.inline_ai as inline_ai

    answer_guest = AsyncMock()
    monkeypatch.setattr(inline_ai, "answer_guest", answer_guest, raising=False)
    bot = MagicMock(username="dvor")
    bot.answer_guest_query = AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-inline"))
    metrics = _metrics()

    await guest.handle_guest_message(bot, _message(query_id="shared"), metrics)
    await guest.handle_guest_message(bot, _message(query_id="shared"), metrics)
    await guest.handle_guest_message(bot, _message(query_id="shared", chat_id=-100456), metrics)

    assert bot.answer_guest_query.await_count == 2
    assert answer_guest.await_count == 2


async def test_guest_sender_chat_uses_scoped_rate_limit_key(monkeypatch):
    import steward.bot.inline_ai as inline_ai

    answer_guest = AsyncMock()
    monkeypatch.setattr(inline_ai, "answer_guest", answer_guest, raising=False)
    check_limit = MagicMock()
    monkeypatch.setattr(guest, "check_ai_limit", check_limit)
    bot = MagicMock(username="dvor")
    bot.answer_guest_query = AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-inline"))
    message = _message(text="@dvor привет", sender_chat={
        "id": -100456,
        "type": "channel",
        "title": "Test channel",
    })

    await guest.handle_guest_message(bot, message, _metrics())

    check_limit.assert_called_once_with("chat:-100456")
    answer_guest.assert_awaited_once()


async def test_blank_guest_update_without_media_gets_a_short_hint():
    bot = MagicMock(username="dvor")
    bot.answer_guest_query = AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-inline"))
    metrics = _metrics()

    await guest.handle_guest_message(bot, _message(text="@dvor"), metrics)

    bot.answer_guest_query.assert_awaited_once()
    result = bot.answer_guest_query.await_args.args[1]
    assert "Напиши вопрос" in result.input_message_content.message_text
    metrics.inc.assert_called_once_with("bot_ai_guest_total", {"outcome": "hint"})


async def test_guest_rate_limit_returns_one_message_without_calling_model(monkeypatch):
    import steward.bot.inline_ai as inline_ai
    from pyrate_limiter import BucketFullException, Rate
    from pyrate_limiter.abstracts.rate import RateItem

    answer_guest = AsyncMock()
    monkeypatch.setattr(inline_ai, "answer_guest", answer_guest, raising=False)
    error = BucketFullException(RateItem("guest", 1), Rate(5, 30000))
    monkeypatch.setattr(guest, "check_ai_limit", MagicMock(side_effect=error))
    bot = MagicMock(username="dvor")
    bot.answer_guest_query = AsyncMock(return_value=SimpleNamespace(inline_message_id="guest-inline"))
    metrics = _metrics()

    await guest.handle_guest_message(bot, _message(), metrics)

    bot.answer_guest_query.assert_awaited_once()
    result = bot.answer_guest_query.await_args.args[1]
    assert "Слишком много запросов" in result.input_message_content.message_text
    answer_guest.assert_not_awaited()


@pytest.mark.parametrize("state", ["disabled", "enabled", "other_bot", "unconfirmed", "failed"])
async def test_guest_setting_is_verified_once_and_only_for_the_selected_bot(monkeypatch, state):
    monkeypatch.setenv("INITIALIZE_GUEST_MODE_FOR", "dvor")
    profile = SimpleNamespace(id=42, username="other" if state == "other_bot" else "dvor",
                              supports_guest_queries=state == "enabled")
    bot = SimpleNamespace(bot=profile, do_api_request=AsyncMock(), get_me=AsyncMock(return_value=SimpleNamespace(
        id=42, username="dvor", supports_guest_queries=state != "unconfirmed",
    )))
    if state == "failed":
        bot.do_api_request.side_effect = TimeoutError()
    repository = SimpleNamespace(db=SimpleNamespace(guest_mode_initialized_for=None), save=AsyncMock())
    metrics = MagicMock()
    await guest.initialize_guest_mode(bot, repository, metrics)
    enabled = state in ("disabled", "enabled")
    metrics.set.assert_any_call("bot_telegram_guest_enabled", {"bot": profile.username}, int(enabled))
    if state in ("disabled", "unconfirmed", "failed"):
        bot.do_api_request.assert_awaited_once_with("setMySettings", api_kwargs={"supports_guest_queries": True})
    else:
        bot.do_api_request.assert_not_awaited()
    if enabled:
        repository.save.assert_awaited_once()
        assert repository.db.guest_mode_initialized_for == 42
        bot.do_api_request.reset_mock()
        profile.supports_guest_queries = False
        await guest.initialize_guest_mode(bot, repository, metrics)
        bot.do_api_request.assert_not_awaited()
    else:
        repository.save.assert_not_awaited()
        assert repository.db.guest_mode_initialized_for is None


async def test_guest_setting_rejection_rechecks_both_connections(monkeypatch):
    from telegram.error import BadRequest

    monkeypatch.setenv("INITIALIZE_GUEST_MODE_FOR", "dvor")
    profile = SimpleNamespace(id=42, username="dvor", supports_guest_queries=False)
    bot = SimpleNamespace(bot=profile, do_api_request=AsyncMock(side_effect=BadRequest("Setting not allowed")),
                          get_me=AsyncMock(return_value=profile))
    repo = SimpleNamespace(db=SimpleNamespace(guest_mode_initialized_for=None), save=AsyncMock())
    client = SimpleNamespace(is_connected=lambda: True, get_me=AsyncMock(return_value=SimpleNamespace(
        id=42, bot_guestchat=False,
    )))
    metrics = MagicMock()
    await guest.initialize_guest_mode(bot, repo, metrics, client)
    bot.get_me.assert_awaited_once()
    metrics.set.assert_any_call("bot_telegram_guest_mtproto", {"bot": "dvor"}, 0)
    metrics.set.assert_any_call("bot_telegram_guest_setup", {"outcome": "BadRequest_Setting_not_allowed"}, 1)
    repo.save.assert_not_awaited()
