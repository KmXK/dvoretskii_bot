from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message, Update
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut
from telethon.helpers import TotalList
from telethon.tl.types import User

from steward.bot.bot import Bot
from steward.data.models.chat_tunnel import TunnelMessage
from steward.features.dmall import DmAllFeature
from steward.features.registry import all_features
from steward.features.subscribe import SubscribeFeature
from steward.features.tunnel import TunnelFeature
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, MockRequest, make_bot, make_context
from tests.telegram_markup import visible_text


def _context(args="Встречаемся в 19", users=None):
    ctx = make_context("dmall", args)
    ctx.message.chat.title = "Настолки"
    ctx.message.link = None
    ctx.bot.send_message = AsyncMock()
    ctx.bot.copy_messages = AsyncMock(return_value=[MagicMock()])
    ctx.bot.username = "testbot"
    ctx.bot.link = "https://t.me/testbot"
    ctx.client.get_participants = AsyncMock(return_value=users if users is not None else [User(2)])
    return ctx


@pytest.mark.parametrize(("reply", "comment"), [
    (False, ""), (True, ""), (True, "Планы поменялись\nБуду в <20> & позже"),
])
async def test_group_member_sends_text_and_source_button_through_dispatcher(reply, comment, monkeypatch):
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
        "text": f"{token}\n{comment if reply else body}".rstrip(),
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
        expected = f"📢 Настолки & <друзья>\n\n{author}\n{body}"
        if comment:
            expected += f"\n\nВаня\n{comment}"
            assert "<b>Ваня</b>" in dm["text"]
        assert visible_text(dm["text"], dm["parse_mode"]) == expected
        assert f"<b>{author}</b>" in dm["text"]
        assert bool(dm.get("protect_content")) == reply
        assert dm["reply_markup"]["inline_keyboard"] == [[{
            "text": "Перейти к сообщению ↗", "url": f"https://t.me/c/123456789/{12 if reply else 20}",
        }]]
    assert report["text"] == "Разослал всем в лс"
    assert report["reply_parameters"]["message_id"] == 20


def _photo(**fields):
    return {
        "message_id": 12, "date": 1, "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Настолки"},
        "from": {"id": 2, "first_name": "Маша", "is_bot": False},
        "photo": [{"file_id": "photo", "file_unique_id": "img", "width": 42, "height": 42}],
        **fields,
    }


@pytest.mark.parametrize(("caption", "comment"), [
    ("Карта проезда", "Вход со двора"), (None, "Вход со двора"), (None, ""),
])
async def test_reply_copies_photo_even_without_text(caption, comment):
    ctx = _context(comment)
    photo = ctx.message.reply_to_message = Message.de_json(_photo(caption=caption), None)
    assert await DmAllFeature().chat(ctx)
    ctx.bot.send_message.assert_awaited_once()
    dm = ctx.bot.send_message.await_args.kwargs
    expected = "📢 Настолки\n\nМаша" + (f"\n{caption}" if caption else "")
    if comment:
        expected += f"\n\nTest\n{comment}"
    assert visible_text(dm["text"], dm["parse_mode"]) == expected
    assert dm["reply_markup"].inline_keyboard[0][0].url == photo.link
    ctx.bot.copy_messages.assert_awaited_once_with(
        chat_id=2, from_chat_id=CHAT_ID, message_ids=[12], remove_caption=True, protect_content=False,
    )


def _document(caption, **fields):
    return {
        "message_id": 30, "date": 1, "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Настолки"},
        "from": {"id": DEFAULT_USER_ID, "first_name": "Ваня", "is_bot": False},
        "document": {"file_id": "doc", "file_unique_id": "pdf"},
        "caption": caption, **fields,
    }


@pytest.mark.parametrize("enabled", [True, False])
async def test_captioned_document_reply_to_photo_stays_in_this_chat(enabled, monkeypatch):
    monkeypatch.setattr("steward.session.session_registry.sessions", {})
    monkeypatch.setattr("steward.session.session_registry.session_last_activity", {})
    request = MockRequest()
    bot, app = await make_bot(request)
    ctx = make_context("dmall", bot=bot)
    message = _document(
        "/dmall@testbot\nПлан <зала>", reply_to_message=_photo(caption="Вход & выход", has_protected_content=True),
        caption_entities=[{"type": "bot_command", "offset": 0, "length": len("/dmall@testbot")}],
    )
    ctx.update = Update.de_json({"update_id": 2, "message": message}, bot)
    ctx.message = ctx.update.message
    ctx.client.get_participants = AsyncMock(return_value=[User(DEFAULT_USER_ID), User(3), User(4)])
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    settings.enabled_capabilities.add("chat_meta")
    if not enabled:
        settings.disabled_features.add("dmall")
    ctx.repository.db.tunnel_messages.append(TunnelMessage(1, -555, 7, CHAT_ID, 12, 2))
    handlers = [h for h in all_features() if isinstance(h, (DmAllFeature, SubscribeFeature, TunnelFeature))]
    try:
        await Bot(handlers, ctx.repository, MagicMock())._action(ctx, "chat", None)
    finally:
        await app.shutdown()
    calls = [(api, params) for api, params in request.calls if api != "getMe"]
    if not enabled:
        assert calls == []
        return
    assert [(api, p["chat_id"]) for api, p in calls] == [
        ("sendMessage", 3), ("copyMessages", 3), ("sendMessage", 4), ("copyMessages", 4), ("sendMessage", CHAT_ID),
    ]
    for _, dm in (calls[0], calls[2]):
        assert visible_text(dm["text"], dm["parse_mode"]) == (
            "📢 Настолки\n\nМаша\nВход & выход\n\nВаня\nПлан <зала>"
        )
        assert dm["reply_markup"]["inline_keyboard"][0][0]["url"] == "https://t.me/c/123456789/12"
    for _, copy in (calls[1], calls[3]):
        assert copy["message_ids"] == [12, 30] and copy["from_chat_id"] == CHAT_ID
        assert copy["remove_caption"] and copy["protect_content"]
    assert calls[-1][1]["text"] == "Разослал всем в лс"
    assert calls[-1][1]["reply_parameters"]["message_id"] == 30


def _caption_context(caption="/dmall", **fields):
    ctx = _context()
    ctx.message.text = None
    ctx.message.entities = ()
    ctx.message.caption = caption
    ctx.message.caption_entities = ()
    ctx.message.effective_attachment = ctx.message.document = MagicMock()
    ctx.message.message_id = 30
    ctx.message.media_group_id = None
    for name, value in fields.items():
        setattr(ctx.message, name, value)
    return ctx


@pytest.mark.parametrize("caption", ["/dmall@otherbot", "/dmall_extra", "Пример /dmall", "файл"])
async def test_other_captions_do_not_send(caption):
    ctx = _caption_context(caption)
    assert not await DmAllFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()


async def test_quoted_command_in_caption_does_not_start_broadcast():
    ctx = _caption_context(caption_entities=[SimpleNamespace(type="code", offset=0)])
    assert not await DmAllFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()


async def test_uncaptioned_album_item_cannot_send_dmall_to_a_tunnel():
    ctx = _caption_context(None, media_group_id="200", reply_to_message=Message.de_json(_photo(), None))
    ctx.repository.db.tunnel_messages.append(TunnelMessage(1, -555, 7, CHAT_ID, 12, 2))
    ctx.client.get_messages.return_value = [
        SimpleNamespace(id=30, grouped_id=200, raw_text=None),
        SimpleNamespace(id=31, grouped_id=200, raw_text="/dmall@testbot План зала"),
    ]
    tunnel = TunnelFeature()
    tunnel.repository = ctx.repository
    tunnel.bot = ctx.bot
    assert not await tunnel.chat(ctx)
    ctx.client.get_messages.assert_awaited_once()
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()


async def test_only_first_command_in_album_sends_the_files_even_if_received_last():
    ctx = _caption_context("/dmall Второе", media_group_id="200", message_id=31)
    ctx.client.get_messages.return_value = [
        SimpleNamespace(id=30, grouped_id=200, raw_text="/dmall Первое"),
        SimpleNamespace(id=31, grouped_id=200, raw_text="/dmall Второе"),
    ]
    ctx.bot.copy_messages.return_value = [MagicMock(), MagicMock()]
    feature = DmAllFeature()
    assert await feature.chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.message.message_id = 30
    ctx.message.caption = "/dmall Первое"
    assert await feature.chat(ctx)
    ctx.bot.send_message.assert_awaited_once()
    dm = ctx.bot.send_message.await_args.kwargs
    assert visible_text(dm["text"], dm["parse_mode"]) == "📢 Настолки\n\nTest\nПервое\nВторое"
    ctx.bot.copy_messages.assert_awaited_once()
    assert ctx.bot.copy_messages.await_args.kwargs["message_ids"] == [30, 31]


async def test_both_albums_are_resolved_once_and_only_their_items_are_copied():
    ctx = _caption_context("/dmall Схема", media_group_id="200", reply_to_message=Message.de_json(
        _photo(media_group_id="100"), None,
    ))
    ctx.client.get_participants.return_value = [User(3), User(4)]
    ctx.bot.copy_messages.return_value = [MagicMock()] * 4
    ctx.client.get_messages.side_effect = [
        [SimpleNamespace(id=12, grouped_id=100), SimpleNamespace(id=11, grouped_id=100, raw_text="Вход"),
         None, SimpleNamespace(id=13, grouped_id=101, raw_text="Чужое")],
        [SimpleNamespace(id=31, grouped_id=200, raw_text="Второй этаж"), SimpleNamespace(id=30, grouped_id=200)],
    ]
    assert await DmAllFeature().chat(ctx)
    assert ctx.client.get_messages.await_count == ctx.bot.copy_messages.await_count == 2
    for call in ctx.bot.copy_messages.await_args_list:
        assert call.kwargs["message_ids"] == [11, 12, 30, 31]
    dm = ctx.bot.send_message.await_args.kwargs
    assert visible_text(dm["text"], dm["parse_mode"]) == "📢 Настолки\n\nМаша\nВход\n\nTest\nСхема\nВторой этаж"


async def test_missing_album_prevents_partial_broadcast():
    ctx = _caption_context(media_group_id="200")
    ctx.client.get_messages.return_value = [None, SimpleNamespace(id=31, grouped_id=201)]
    assert await DmAllFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()
    assert "Ничего не разослал" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_failed_file_copy_is_not_reported_as_closed_dm_or_full_success(monkeypatch):
    monkeypatch.setenv("PTB_TIMEDELTA", "1")
    ctx = _caption_context()
    ctx.client.get_participants.return_value = [User(i) for i in range(2, 6)]
    ctx.bot.send_message.side_effect = [Forbidden("Blocked"), None, None, None]
    ctx.bot.copy_messages.side_effect = [(), Forbidden("Media restricted"), RetryAfter(0), (MagicMock(),)]
    assert await DmAllFeature().chat(ctx)
    assert [c.kwargs["chat_id"] for c in ctx.bot.copy_messages.await_args_list] == [3, 4, 5, 5]
    assert ctx.bot.send_message.await_count == 4
    closed, incomplete = [call.kwargs["text"] for call in ctx.message.reply_text.await_args_list]
    assert "tg://user?id=2" in closed and "/start" in closed
    assert incomplete == "Не удалось отправить все вложения 2 участникам."


async def test_long_reply_keeps_both_authors_and_protects_both_parts():
    comment = "б" * 3000
    ctx = _context(comment)
    ctx.message.has_protected_content = True
    source = ctx.message.reply_to_message = make_context("source").message
    source.chat.title = "Настолки"
    source.from_user.full_name = "Маша"
    source.text = "а" * 3000
    source.link = "https://t.me/c/123456789/12"
    assert await DmAllFeature().chat(ctx)
    first, second = [call.kwargs for call in ctx.bot.send_message.await_args_list]
    assert visible_text(first["text"], first["parse_mode"]) == f"📢 Настолки\n\nМаша\n{source.text}"
    assert visible_text(second["text"], second["parse_mode"]) == f"Test\n{comment}"
    assert first["protect_content"] and second["protect_content"]
    assert first["reply_markup"] is None
    assert second["reply_markup"].inline_keyboard[0][0].url == source.link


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
            msg.effective_attachment = None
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
    source.media_group_id = None
    source.effective_attachment = MagicMock()
    source.caption = "&" * 1024
    ctx.bot.send_message.side_effect = [None, RetryAfter(0), None]
    assert await DmAllFeature().chat(ctx)
    header, limited, retried = [call.kwargs for call in ctx.bot.send_message.await_args_list]
    assert visible_text(header["text"], header["parse_mode"]) == "📢 Настолки\n\nTest"
    assert limited == retried
    assert retried["text"] == source.caption
    assert retried["parse_mode"] is retried["reply_markup"] is None
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Разослал всем в лс"
