from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Update
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut
from telethon.helpers import TotalList
from telethon.tl.types import User

from steward.bot.bot import Bot
from steward.features.dmall import DmAllFeature
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, MockRequest, make_bot, make_context
from tests.telegram_markup import visible_text


def _context(args="Встречаемся в 19", users=None):
    ctx = make_context("dmall", args)
    ctx.message.chat.title = "Настолки"
    ctx.message.link = None
    ctx.bot.send_message = AsyncMock()
    ctx.bot.link = "https://t.me/testbot"
    ctx.client.get_participants = AsyncMock(return_value=users if users is not None else [User(2)])
    return ctx


@pytest.mark.parametrize("reply", [False, True])
async def test_group_member_sends_text_and_source_button_through_dispatcher(reply, monkeypatch):
    monkeypatch.setattr("steward.session.session_registry.sessions", {})
    monkeypatch.setattr("steward.session.session_registry.session_last_activity", {})
    request = MockRequest()
    bot, app = await make_bot(request)
    chat = {"id": CHAT_ID, "type": "supergroup", "title": "Настолки & <друзья>"}
    body = "Сегодня в 19\nСтол  <5> & 6"
    token = "/dmall@testbot"
    message = {
        "message_id": 20, "date": 1, "chat": chat,
        "from": {"id": DEFAULT_USER_ID, "first_name": "Ваня", "is_bot": False},
        "text": token if reply else f"{token}\n{body}",
        "entities": [{"type": "bot_command", "offset": 0, "length": len(token)}],
    }
    if reply:
        message["reply_to_message"] = {
            "message_id": 12, "date": 1, "chat": chat, "text": body, "has_protected_content": True,
            "from": {"id": 2, "first_name": "Маша", "is_bot": False},
        }
    ctx = make_context("dmall", bot=bot)
    ctx.update = Update.de_json({"update_id": 1, "message": message}, bot)
    ctx.message = ctx.update.message
    ctx.client.get_participants = AsyncMock(return_value=[
        User(DEFAULT_USER_ID), User(1, bot=True), User(2), User(3, deleted=True), User(4),
    ])
    try:
        await Bot([DmAllFeature()], ctx.repository, MagicMock())._action(ctx, "chat", None)
    finally:
        await app.shutdown()
    ctx.client.get_participants.assert_awaited_once_with(CHAT_ID)
    first, second, report = [params for api, params in request.calls if api == "sendMessage"]
    assert [first["chat_id"], second["chat_id"], report["chat_id"]] == [2, 4, CHAT_ID]
    for dm in (first, second):
        author = "Маша" if reply else "Ваня"
        assert visible_text(dm["text"], dm["parse_mode"]) == f"📢 Настолки & <друзья>\n\n{author}\n{body}"
        assert f"<b>{author}</b>" in dm["text"]
        assert bool(dm.get("protect_content")) == reply
        assert dm["reply_markup"]["inline_keyboard"] == [[{
            "text": "Перейти к сообщению ↗", "url": f"https://t.me/c/123456789/{12 if reply else 20}",
        }]]
    assert report["text"] == "Разослал всем в лс"
    assert report["reply_parameters"]["message_id"] == 20


async def test_only_members_with_closed_dms_are_mentioned_in_reply_to_command():
    ctx = _context(users=[User(2, username="petya"), User(3, first_name="Аня & Оля"), User(4), User(5)])
    ctx.bot.send_message.side_effect = [
        Forbidden("Bot can't initiate conversation with a user"), BadRequest("Chat not found"), TimedOut(), None,
    ]
    assert await DmAllFeature().chat(ctx)
    assert [call.kwargs["chat_id"] for call in ctx.bot.send_message.await_args_list] == [2, 3, 4, 5]
    notice, failure = [call.kwargs for call in ctx.message.reply_text.await_args_list]
    assert notice["reply_to_message_id"] == failure["reply_to_message_id"] == ctx.message.message_id
    assert 'href="tg://user?id=3"' in notice["text"]
    assert visible_text(notice["text"], notice["parse_mode"]) == (
        "@petya Аня & Оля, не смог написать вам в личку. Чтобы получать такие сообщения, "
        "отправьте мне /start в личку."
    )
    button = notice["reply_markup"].inline_keyboard[0][0]
    assert (button.text, button.url) == ("Написать Дворецкому ↗", "https://t.me/testbot")
    assert failure["text"] == "Не удалось отправить сообщение ещё 1 участнику. Попробуй позже."


async def test_unreachable_list_keeps_all_mentions_and_fits_telegram():
    users = [User(i, first_name="<&>" * 20) for i in range(2, 75)]
    ctx = _context(users=users)
    ctx.bot.send_message.side_effect = Forbidden("Bot was blocked by the user")
    assert await DmAllFeature().chat(ctx)
    notices = [call.kwargs["text"] for call in ctx.message.reply_text.await_args_list]
    assert all(len(n) <= 4096 and "/start" in visible_text(n, "HTML") for n in notices)
    for user in users:
        assert "".join(notices).count(f'tg://user?id={user.id}"') == 1


@pytest.mark.parametrize("case", ["empty", "no_text", "foreign_chat", "alias", "forward", "other_bot"])
async def test_no_unintended_sends_or_replies(case):
    ctx = _context("" if case in ("empty", "no_text", "foreign_chat") else "привет")
    if case in ("no_text", "foreign_chat"):
        msg = ctx.message.reply_to_message = make_context("source").message
        if case == "no_text":
            msg.text = None
        else:
            msg.chat.id = -200
    elif case == "alias":
        ctx.tg_context.alias_expanded = True
    elif case == "forward":
        ctx.message.forward_origin = MagicMock()
    elif case == "other_bot":
        ctx.message.text = "/dmall@otherbot привет"
        ctx.message.entities[0].length = len("/dmall@otherbot")
    await DmAllFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()
    ctx.bot.send_message.assert_not_awaited()
    ctx.message.reply_text.assert_not_awaited()


@pytest.mark.parametrize(("case", "reply"), [
    ("private", "Эта команда работает только в групповых чатах."),
    ("alone", "Тут некому писать, кроме тебя."),
    ("unavailable", "Не смог получить список участников чата."),
    ("incomplete", "Не смог получить список участников чата."),
])
async def test_no_recipients(case, reply):
    ctx = _context(users=[User(DEFAULT_USER_ID), User(2, bot=True)])
    if case == "private":
        ctx.message.chat.type = "private"
    elif case == "unavailable":
        ctx.client.get_participants.side_effect = ConnectionError()
    elif case == "incomplete":
        users = TotalList([User(DEFAULT_USER_ID), User(2)])
        users.total = 3
        ctx.client.get_participants.return_value = users
    assert await DmAllFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    assert ctx.message.reply_text.await_args.kwargs["text"] == reply


async def test_long_caption_in_basic_group_retries_only_rate_limited_part(monkeypatch):
    monkeypatch.setenv("PTB_TIMEDELTA", "1")
    ctx = _context("")
    source = ctx.message.reply_to_message = make_context("source").message
    source.chat.title = "Настолки"
    source.text = source.link = None
    source.caption = "&" * 1024
    ctx.bot.send_message.side_effect = [None, RetryAfter(0), None]
    assert await DmAllFeature().chat(ctx)
    header, limited, retried = [call.kwargs for call in ctx.bot.send_message.await_args_list]
    assert visible_text(header["text"], header["parse_mode"]) == "📢 Настолки\n\nTest"
    assert limited == retried
    assert retried["text"] == source.caption
    assert retried["parse_mode"] is retried["reply_markup"] is None
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Разослал всем в лс"
