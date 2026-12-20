import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.error import Forbidden, TelegramError

from steward.bot.bot import Bot
from steward.bot.context import CallbackBotContext
from steward.data.models.chat import Chat
from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.models.user import User
from steward.data.repository import JsonEncoder
from steward.features import news
from steward.features.news import NewsFeature
from steward.features.settings.service import change_feature
from tests.conftest import CHAT_ID, DEFAULT_USER_ID as USER, make_context, make_repository, make_text_context
from tests.telegram_markup import visible_text


@pytest.fixture
def feature(monkeypatch):
    repo = make_repository()
    repo.db.chats = [Chat(CHAT_ID, "Друзья <&>"), Chat(-22, "Чужая группа")]
    repo.db.users = [User(USER, chat_ids=[USER, CHAT_ID])]
    change_feature(repo, CHAT_ID, "news", True)
    handler = NewsFeature()
    handler.repository = repo
    handler.bot = AsyncMock()
    handler.bot.get_chat_member.return_value = SimpleNamespace(status="member")
    monkeypatch.setattr(news, "_WINDOW", 0)
    monkeypatch.setattr(news, "make_text_query", AsyncMock(
        return_value='{"id": 1, "summary": "Миша предложил встретиться в 19:00 <парк>."}'
    ))
    return handler


def subscribers(feature):
    return feature.repository.chat_settings_for(CHAT_ID).news_subscribers


async def open_menu(feature, chat_id=USER):
    ctx = make_context("news", repo=feature.repository, chat_id=chat_id, bot=feature.bot)
    assert await feature.chat(ctx)
    reply = ctx.message.reply_text.await_args.kwargs
    assert "Чужая группа" not in visible_text(reply["text"], reply["parse_mode"])
    return ctx, reply["reply_markup"]


async def click(feature, ctx, data):
    query = MagicMock(data=data, message=ctx.message, from_user=ctx.message.from_user)
    query.edit_message_text = AsyncMock()
    query.answer = AsyncMock()
    ctx.update.message = None
    ctx.update.callback_query = query
    callback = CallbackBotContext(ctx.repository, ctx.bot, ctx.client, ctx.update, ctx.tg_context, ctx.metrics, query)
    assert await feature.callback(callback)
    return query


async def test_real_private_menu_buttons_persist_and_remove(feature):
    ctx, markup = await open_menu(feature)
    button, = markup.inline_keyboard[0]
    assert "Подписаться · Друзья <&>" == button.text
    query = await click(feature, ctx, button.callback_data)
    reply = query.edit_message_text.await_args.kwargs
    assert "Новости бесед" in visible_text(reply["text"], reply["parse_mode"])
    remove = reply["reply_markup"].inline_keyboard[0][0]
    assert "Отписаться" in remove.text
    data = json.loads(json.dumps(serialize_to_dict(feature.repository.db), cls=JsonEncoder))
    assert parse_from_dict(data).chat_settings[0].news_subscribers == {USER}
    del data["chat_settings"][0]["news_subscribers"]
    assert not parse_from_dict(data).chat_settings[0].news_subscribers
    await click(feature, ctx, button.callback_data)
    assert subscribers(feature) == {USER}
    feature.bot.get_chat_member.side_effect = TelegramError("unavailable")
    await click(feature, ctx, remove.callback_data)
    assert not subscribers(feature)


async def test_group_foreign_id_and_revoked_access_cannot_subscribe(feature):
    ctx, markup = await open_menu(feature, CHAT_ID)
    assert markup is None
    data = feature.cb("news:set")(group=CHAT_ID, mode="on", page=0)
    await click(feature, ctx, data)
    ctx, _ = await open_menu(feature)
    await click(feature, ctx, feature.cb("news:set")(group=-22, mode="on", page=0))
    assert not feature.repository.chat_settings_for(-22).news_subscribers
    feature.bot.get_chat_member.return_value = SimpleNamespace(status="left")
    await click(feature, ctx, data)
    assert not subscribers(feature)
    _, markup = await open_menu(feature)
    assert markup is None


async def message(feature, body="В парк к семи?", mid=1, **fields):
    ctx = make_text_context(body, repo=feature.repository)
    ctx.message.chat.title = "Друзья <&>"
    ctx.message.has_protected_content = False
    ctx.message.message_id = mid
    ctx.message.link = f"https://t.me/friends/{mid}"
    for key, value in fields.items():
        setattr(ctx.message, key, value)
    assert not await feature.chat(ctx)


async def drain(feature):
    await asyncio.gather(*feature.tasks)
    assert not feature.pending


async def test_batch_one_ai_query_per_group_with_caption_link_and_no_repeat(feature):
    await message(feature, "До подписки")
    subscribers(feature).update([USER, USER + 1])
    await message(feature, "/secret")
    await message(feature, "private", has_protected_content=True)
    await message(feature, "bot", from_user=SimpleNamespace(is_bot=True))
    assert not feature.pending
    await message(feature)
    await message(feature, "", 2, caption="Ловите карту")
    subscribers(feature).add(USER + 2)
    await drain(feature)
    news.make_text_query.assert_awaited_once()
    payload = json.loads(news.make_text_query.await_args.args[2][0][1])
    assert [m["text"] for m in payload["messages"]] == ["В парк к семи?", "Ловите карту"]
    calls = feature.bot.send_message.await_args_list
    assert [c.kwargs["chat_id"] for c in calls] == [USER, USER + 1]
    result = calls[0].kwargs
    assert result["reply_markup"].inline_keyboard[0][0].url == "https://t.me/friends/1"
    assert "19:00 <парк>" in visible_text(result["text"], result["parse_mode"])
    await message(feature)
    await drain(feature)
    assert feature.bot.send_message.await_count == 5
    await message(feature)
    await drain(feature)
    assert feature.bot.send_message.await_count == 5
    payload = json.loads(news.make_text_query.await_args.args[2][0][1])
    assert "Миша" in payload["previous"]


@pytest.mark.parametrize("answer", ["{}", "ошибка", '{"id":77,"summary":"чужой текст"}'])
async def test_no_news_or_invalid_result_stays_silent(feature, answer):
    subscribers(feature).add(USER)
    news.make_text_query.return_value = answer
    await message(feature)
    await drain(feature)
    feature.bot.send_message.assert_not_called()


@pytest.mark.parametrize("action", ["off", "unsub", "disabled_dm", "left", "unknown", "blocked"])
async def test_access_rechecked_before_delivery(feature, action):
    subscribers(feature).add(USER)
    await message(feature)

    async def summarize(*args, **kwargs):
        if action == "off":
            change_feature(feature.repository, CHAT_ID, "news", False)
        if action == "unsub":
            subscribers(feature).clear()
        if action == "disabled_dm":
            change_feature(feature.repository, USER, "news", False)
        if action == "left":
            feature.bot.get_chat_member.return_value = SimpleNamespace(status="restricted", is_member=False)
        if action == "unknown":
            feature.bot.get_chat_member.side_effect = TelegramError("timeout")
        if action == "blocked":
            feature.bot.send_message.side_effect = Forbidden("blocked")
        return '{"id": 1, "summary": "Парк"}'

    news.make_text_query.side_effect = summarize
    await drain(feature)
    if action != "blocked":
        feature.bot.send_message.assert_not_called()
    assert bool(subscribers(feature)) == (action in ("off", "disabled_dm", "unknown"))


async def test_departure_before_timer_removes_subscription(feature):
    subscribers(feature).add(USER)
    await message(feature)
    update = MagicMock(chat_member=None)
    update.effective_chat.id = CHAT_ID
    update.message.left_chat_member.id = USER
    await Bot([feature], feature.repository, MagicMock())._member_left(update, None)
    await drain(feature)
    assert not subscribers(feature)
    news.make_text_query.assert_not_called()


async def test_no_model_call_without_verified_member(feature):
    subscribers(feature).add(USER)
    feature.bot.get_chat_member.side_effect = TelegramError("timeout")
    await message(feature)
    await drain(feature)
    assert subscribers(feature) == {USER}
    news.make_text_query.assert_not_awaited()


async def test_stop_cancels_pending_timer(feature, monkeypatch):
    monkeypatch.setattr(news, "_WINDOW", 300)
    subscribers(feature).add(USER)
    await message(feature)
    await feature.stop()
    assert not feature.tasks and not feature.pending
    assert subscribers(feature) == {USER}
    news.make_text_query.assert_not_awaited()


async def test_dispatcher_respects_group_setting_and_keeps_routing(feature, monkeypatch):
    from steward.session import session_registry

    monkeypatch.setattr(session_registry, "sessions", {})
    monkeypatch.setattr(session_registry, "session_last_activity", {})
    repo = feature.repository
    subscribers(feature).add(USER)
    next_handler = MagicMock(only_for_admin=False, only_for_chat_admin=False, capability=None)
    next_handler.chat = AsyncMock(return_value=False)
    dispatcher = Bot([feature, next_handler], repo, MagicMock())
    ctx = make_text_context("Встретимся завтра?", repo=repo)
    ctx.message.has_protected_content = False
    ctx.message.chat.title = "Друзья"
    ctx.message.link = None
    ctx.update.message_reaction = None
    ctx.update.effective_chat.type = "group"
    ctx.bot = feature.bot
    change_feature(repo, CHAT_ID, "news", False)
    await dispatcher._action(ctx, "chat", None)
    assert not feature.pending
    change_feature(repo, CHAT_ID, "news", True)
    await dispatcher._action(ctx, "chat", None)
    await drain(feature)
    assert next_handler.chat.await_count == 2
    feature.bot.send_message.assert_awaited_once()
    assert feature.bot.send_message.await_args.kwargs["reply_markup"] is None
