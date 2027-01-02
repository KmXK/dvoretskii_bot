import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message, Update
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut
from telethon import errors, functions, types
from telethon.helpers import TotalList
from telethon.tl.types import User

from steward.bot.bot import Bot
from steward.data.models.chat_tunnel import TunnelMessage
from steward.features.announce import AnnounceFeature
from steward.features.registry import all_features
from steward.features.subscribe import SubscribeFeature
from steward.features.tunnel import TunnelFeature
from steward.helpers.ai import Model
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, MockRequest, make_bot, make_context
from tests.telegram_markup import visible_text


class AnnounceRequest(MockRequest):
    async def do_request(self, url, method, request_data=None, **kwargs):
        endpoint = url.split("/")[-1]
        if endpoint not in {"sendPoll", "forwardMessage", "sendMediaGroup"}:
            return await super().do_request(url, method, request_data=request_data, **kwargs)
        params = dict(request_data.parameters)
        self.calls.append((endpoint, params))
        chat_id = params["chat_id"]
        msg = {
            "message_id": 91, "date": 1,
            "chat": {"id": chat_id, "type": "supergroup" if chat_id == CHAT_ID else "private"},
        }
        if endpoint == "sendMediaGroup":
            result = [dict(msg, message_id=i) for i, _ in enumerate(params["media"], 1)]
        else:
            if endpoint == "sendPoll":
                self.poll = {
                    "id": "shared", "question": params["question"], "total_voter_count": 0, "is_closed": False,
                    "is_anonymous": False, "allows_multiple_answers": False, "type": "regular",
                    "allows_revoting": True, "members_only": False,
                    "options": [dict(option, persistent_id=str(i), voter_count=0)
                                for i, option in enumerate(params["options"])],
                }
            result = dict(msg, poll=self.poll)
        return 200, json.dumps({"ok": True, "result": result}).encode()


@pytest.fixture(autouse=True)
def classifier(monkeypatch):
    query = AsyncMock(return_value="INVITE")
    monkeypatch.setattr("steward.features.announce.make_text_query", query)
    return query


def _context(args="Кто с нами в 19?", users=None):
    ctx = make_context("announce", args)
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update(("chat_meta", "ai"))
    ctx.message.chat.title = "Настолки"
    ctx.message.link = None
    ctx.bot.send_message = AsyncMock()
    ctx.bot.copy_message = AsyncMock()
    ctx.bot.send_media_group = AsyncMock()
    ctx.bot.copy_messages = AsyncMock()
    poll = SimpleNamespace(id="shared")
    ctx.bot.send_poll = AsyncMock(return_value=SimpleNamespace(
        message_id=91, poll=poll, has_protected_content=False,
    ))
    ctx.bot.forward_message = AsyncMock(return_value=SimpleNamespace(poll=poll))
    ctx.bot.id = 1
    ctx.bot.username = "testbot"
    ctx.bot.link = "https://t.me/testbot"
    ctx.client = AsyncMock()
    ctx.client.get_me.return_value = User(1, bot=True)
    ctx.client.get_participants = AsyncMock(return_value=users if users is not None else [User(2)])
    return ctx


def test_announce_replaces_dmall_in_commands_and_help():
    feature = AnnounceFeature()
    assert feature.get_command_with_aliases() == ["announce"]
    assert "/announce" in feature.help()
    assert "/dmall" not in feature.help()


@pytest.mark.parametrize(("reply", "comment"), [
    (False, ""), (True, ""), (True, "Планы поменялись\nБуду в <20> & позже"),
])
async def test_group_member_sends_text_and_source_button_through_dispatcher(reply, comment, monkeypatch, classifier):
    monkeypatch.setattr("steward.session.session_registry.sessions", {})
    monkeypatch.setattr("steward.session.session_registry.session_last_activity", {})
    request = AnnounceRequest()
    bot, app = await make_bot(request)
    chat = {"id": CHAT_ID, "type": "supergroup", "title": "Настолки & <друзья>"}
    body = "Кто с нами сегодня в 19?\nСтол  <5> & 6"
    token = "/announce@testbot"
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
    ctx = make_context("announce", bot=bot)
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update(("chat_meta", "ai"))
    ctx.update = Update.de_json({"update_id": 1, "message": message}, bot)
    ctx.message = ctx.update.message
    ctx.client.get_participants = AsyncMock(return_value=[
        User(DEFAULT_USER_ID), User(1, bot=True), User(2), User(3, deleted=True), User(4),
    ])
    try:
        await Bot([AnnounceFeature()], ctx.repository, MagicMock())._action(ctx, "chat", None)
    finally:
        await app.shutdown()
    ctx.client.get_participants.assert_awaited_once_with(CHAT_ID)
    classifier.assert_awaited_once()
    user_id, model, messages, _ = classifier.await_args.args
    assert (user_id, model) == (DEFAULT_USER_ID, Model.FAST)
    expected_input = {"original": body} if reply else {"message": body}
    if comment:
        expected_input["message"] = comment
    assert messages == [("user", json.dumps(expected_input, ensure_ascii=False))]
    assert [(api, params["chat_id"]) for api, params in request.calls if api != "getMe"] == [
        ("sendPoll", CHAT_ID), ("sendMessage", 2), ("forwardMessage", 2),
        ("sendMessage", 4), ("forwardMessage", 4), ("sendMessage", CHAT_ID),
    ]
    poll = next(params for api, params in request.calls if api == "sendPoll")
    assert poll["question"] == "иду" and poll["options"] == [{"text": "да"}, {"text": "нет"}]
    assert poll["reply_parameters"]["message_id"] == 20
    assert poll["type"] == "regular" and "correct_option_id" not in poll and "correct_option_ids" not in poll
    assert poll["is_anonymous"] is False and poll["allows_multiple_answers"] is False
    assert poll["shuffle_options"] is False and poll["allows_revoting"] and poll["allow_adding_options"]
    for api, params in request.calls:
        if api == "forwardMessage":
            assert params["from_chat_id"] == CHAT_ID and params["message_id"] == 91
            assert bool(params.get("protect_content")) == reply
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
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_message.assert_awaited_once()
    dm = ctx.bot.copy_message.await_args.kwargs
    expected = "📢 Настолки\n\nМаша" + (f"\n{caption}" if caption else "")
    if comment:
        expected += f"\n\nTest\n{comment}"
    assert visible_text(dm["caption"], dm["parse_mode"]) == expected
    assert dm["reply_markup"].inline_keyboard[0][0].url == photo.link
    assert (dm["chat_id"], dm["from_chat_id"], dm["message_id"]) == (2, CHAT_ID, 12)


def _document(caption, **fields):
    return {
        "message_id": 30, "date": 1, "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Настолки"},
        "from": {"id": DEFAULT_USER_ID, "first_name": "Ваня", "is_bot": False},
        "document": {"file_id": "doc", "file_unique_id": "pdf"},
        "caption": caption, **fields,
    }


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("as_photo", [True, False])
async def test_captioned_reply_to_photo_stays_in_this_chat(enabled, as_photo, monkeypatch):
    monkeypatch.setattr("steward.session.session_registry.sessions", {})
    monkeypatch.setattr("steward.session.session_registry.session_last_activity", {})
    request = AnnounceRequest()
    bot, app = await make_bot(request)
    ctx = make_context("announce", bot=bot)
    message = _document(
        "/announce@testbot\nПлан <зала>", reply_to_message=_photo(caption="Вход & выход", has_protected_content=True),
        caption_entities=[{"type": "bot_command", "offset": 0, "length": len("/announce@testbot")}],
    )
    if as_photo:
        del message["document"]
        message["photo"] = [dict(_photo()["photo"][0], file_id="second")]
        message["has_media_spoiler"] = True
    ctx.update = Update.de_json({"update_id": 2, "message": message}, bot)
    ctx.message = ctx.update.message
    ctx.client.get_participants = AsyncMock(return_value=[User(DEFAULT_USER_ID), User(3), User(4)])
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    settings.enabled_capabilities.update(("chat_meta", "ai"))
    if not enabled:
        settings.disabled_features.add("dmall")
    ctx.repository.db.tunnel_messages.append(TunnelMessage(1, -555, 7, CHAT_ID, 12, 2))
    handlers = [h for h in all_features() if isinstance(h, (AnnounceFeature, SubscribeFeature, TunnelFeature))]
    try:
        await Bot(handlers, ctx.repository, MagicMock())._action(ctx, "chat", None)
    finally:
        await app.shutdown()
    calls = [(api, params) for api, params in request.calls if api != "getMe"]
    if not enabled:
        assert calls == []
        return
    assert calls[0][0] == "sendPoll" and calls[0][1]["chat_id"] == CHAT_ID
    assert [(api, params["chat_id"]) for api, params in calls[1:] if api == "forwardMessage"] == [
        ("forwardMessage", 3), ("forwardMessage", 4),
    ]
    for i, (api, params) in enumerate(calls):
        if api == "forwardMessage":
            assert calls[i - 1][1]["chat_id"] == params["chat_id"]
            assert params["from_chat_id"] == CHAT_ID and params["message_id"] == 91
    calls = [(api, params) for api, params in calls if api not in ("sendPoll", "forwardMessage")]
    body = "📢 Настолки\n\nМаша\nВход & выход\n\nВаня\nПлан <зала>"
    link = '<a href="https://t.me/c/123456789/12">Перейти к сообщению ↗</a>'
    assert all(params["protect_content"] for _, params in calls[:-1])
    if as_photo:
        assert [(api, p["chat_id"]) for api, p in calls] == [
            ("sendMediaGroup", 3), ("sendMediaGroup", 4), ("sendMessage", CHAT_ID),
        ]
        for _, dm in calls[:-1]:
            first, second = dm["media"]
            assert [first["media"], second["media"]] == ["photo", "second"]
            assert second["has_spoiler"] and not second.get("caption")
            assert visible_text(first["caption"], first["parse_mode"]) == body + "\n\nПерейти к сообщению ↗"
            assert first["caption"].endswith(link) and "reply_markup" not in dm
    else:
        # Telegram doesn't allow documents and photos in the same album.
        assert [(api, p["chat_id"]) for api, p in calls] == [
            ("copyMessage", 3), ("copyMessage", 3), ("copyMessage", 4), ("copyMessage", 4), ("sendMessage", CHAT_ID),
        ]
        for i in (0, 2):
            first, second = calls[i][1], calls[i + 1][1]
            assert [first["message_id"], second["message_id"]] == [12, 30]
            assert visible_text(first["caption"], first["parse_mode"]) == body
            assert second["caption"] == link
    assert calls[-1][1]["text"] == "Разослал всем в лс"
    assert calls[-1][1]["reply_parameters"]["message_id"] == 30


def _caption_context(caption="/announce", **fields):
    ctx = _context()
    ctx.message.text = None
    ctx.message.entities = ()
    ctx.message.caption = caption
    ctx.message.caption_entities = ()
    ctx.message.animation = ctx.message.voice = ctx.message.audio = ctx.message.video = None
    ctx.message.live_photo = None
    ctx.message.effective_attachment = ctx.message.document = MagicMock()
    ctx.message.message_id = 30
    ctx.message.media_group_id = None
    for name, value in fields.items():
        setattr(ctx.message, name, value)
    return ctx


@pytest.mark.parametrize("caption", ["/dmall", "/announce@otherbot", "/announce_extra", "Пример /announce", "файл"])
async def test_other_captions_do_not_send(caption):
    ctx = _caption_context(caption)
    assert not await AnnounceFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()


async def test_quoted_command_in_caption_does_not_start_broadcast():
    ctx = _caption_context(caption_entities=[SimpleNamespace(type="code", offset=0)])
    assert not await AnnounceFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()


async def test_uncaptioned_album_item_cannot_send_announce_to_a_tunnel():
    ctx = _caption_context(None, media_group_id="200", reply_to_message=Message.de_json(_photo(), None))
    ctx.repository.db.tunnel_messages.append(TunnelMessage(1, -555, 7, CHAT_ID, 12, 2))
    ctx.client.get_messages.return_value = [
        SimpleNamespace(id=30, grouped_id=200, raw_text=None),
        SimpleNamespace(id=31, grouped_id=200, raw_text="/announce@testbot План зала"),
    ]
    tunnel = TunnelFeature()
    tunnel.repository = ctx.repository
    tunnel.bot = ctx.bot
    assert not await tunnel.chat(ctx)
    ctx.client.get_messages.assert_awaited_once()
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()


def _album_item(mid, gid, caption=None):
    media = types.MessageMediaPhoto(photo=types.Photo(
        id=mid, access_hash=42, file_reference=b"ref", date=None, sizes=[], dc_id=2,
    ))
    return SimpleNamespace(id=mid, grouped_id=gid, raw_text=caption, media=media)


async def test_only_first_command_in_album_sends_the_files_even_if_received_last():
    ctx = _caption_context("/announce Второе", media_group_id="200", message_id=31)
    ctx.client.get_messages.return_value = [
        _album_item(30, 200, "/announce Первое"),
        _album_item(31, 200, "/announce Второе"),
    ]
    feature = AnnounceFeature()
    assert await feature.chat(ctx)
    ctx.client.assert_not_awaited()
    ctx.bot.send_poll.assert_not_awaited()
    ctx.message.message_id = 30
    ctx.message.caption = "/announce Первое"
    assert await feature.chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.client.assert_awaited_once()
    ctx.bot.send_poll.assert_awaited_once()
    ctx.bot.forward_message.assert_awaited_once()
    items = ctx.client.await_args.args[0].multi_media
    assert [item.media.id.id for item in items] == [30, 31]
    assert [item.message for item in items] == ["📢 Настолки\n\nTest\nПервое\nВторое", ""]


def _two_albums(first_size, second_size):
    ctx = _caption_context("/announce Схема", photo=_photo()["photo"], media_group_id="200",
                           reply_to_message=Message.de_json(
                               _photo(media_group_id="100", has_protected_content=True), None,
                           ))
    ctx.client.get_messages.side_effect = [
        [_album_item(12 - i, 100, "Вход" if i == 1 else None) for i in range(first_size)]
        + [None, _album_item(13, 101, "Чужое")],
        [_album_item(30 + i, 200, "Второй этаж" if i == 1 else None) for i in range(second_size)],
    ]
    return ctx


@pytest.mark.parametrize(("first_size", "second_size"), [(2, 2), (6, 4), (6, 5), (10, 10)])
async def test_album_text_appears_once_and_link_is_on_last_batch(first_size, second_size, classifier):
    ctx = _two_albums(first_size, second_size)
    ctx.client.get_participants.return_value = [User(3), User(4)]
    assert await AnnounceFeature().chat(ctx)
    assert ctx.client.get_messages.await_count == 2
    classifier.assert_awaited_once()
    assert json.loads(classifier.await_args.args[2][0][1]) == {
        "original": "Вход", "message": "Схема\nВторой этаж",
    }
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()
    requests = [call.args[0] for call in ctx.client.await_args_list]
    ctx.bot.send_poll.assert_awaited_once()
    assert [c.kwargs["chat_id"] for c in ctx.bot.forward_message.await_args_list] == [3, 4]
    first, second = list(range(13 - first_size, 13)), list(range(30, 30 + second_size))
    expected = [first + second] if first_size + second_size <= 10 else [first, second]
    assert len(requests) == 2 * len(expected)
    random_ids = set()
    for user_id in (3, 4):
        albums = [req for req in requests if req.peer.id == user_id]
        assert all(isinstance(req, functions.messages.SendMultiMediaRequest) and req.noforwards for req in albums)
        assert [[item.media.id.id for item in req.multi_media] for req in albums] == expected
        for req in albums:
            assert all(not item.message for item in req.multi_media[1:])
            for item in req.multi_media:
                assert item.random_id not in random_ids
                random_ids.add(item.random_id)
                assert item.media.id.file_reference == b"ref"
                assert bytes(item)
        body = "📢 Настолки\n\nМаша\nВход\n\nTest\nСхема\nВторой этаж"
        label = "Перейти к сообщению ↗"
        assert [req.multi_media[0].message for req in albums] == (
            [body + "\n\n" + label] if len(expected) == 1 else [body, label]
        )
        links = [entity.url for req in albums for entity in req.multi_media[0].entities
                 if isinstance(entity, types.MessageEntityTextUrl)]
        assert links == ["https://t.me/c/123456789/12"]
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Разослал всем в лс"


async def test_album_and_one_photo_are_combined():
    ctx = _caption_context("/announce Схема", photo=_photo()["photo"],
                           reply_to_message=Message.de_json(_photo(media_group_id="100"), None))
    ctx.client.get_messages.side_effect = [
        [_album_item(12, 100), _album_item(11, 100, "Вход")], [_album_item(30, None)],
    ]
    assert await AnnounceFeature().chat(ctx)
    ctx.client.assert_awaited_once()
    items = ctx.client.await_args.args[0].multi_media
    assert [item.media.id.id for item in items] == [11, 12, 30]
    assert items[0].message == "📢 Настолки\n\nМаша\nВход\n\nTest\nСхема\n\nПерейти к сообщению ↗"


async def test_ten_photos_followed_by_one_keep_the_text_and_link_separate():
    ctx = _caption_context("/announce Схема", photo=_photo()["photo"],
                           reply_to_message=Message.de_json(_photo(media_group_id="100"), None))
    ctx.client.get_messages.return_value = [_album_item(i, 100) for i in range(3, 13)]
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.client.assert_awaited_once()
    items = ctx.client.await_args.args[0].multi_media
    assert len(items) == 10 and items[0].message == "📢 Настолки\n\nМаша\n\nTest\nСхема"
    ctx.bot.copy_message.assert_awaited_once()
    dm = ctx.bot.copy_message.await_args.kwargs
    assert dm["message_id"] == 30 and dm["reply_markup"] is None
    assert dm["caption"] == '<a href="https://t.me/c/123456789/12">Перейти к сообщению ↗</a>'


async def test_long_captions_use_both_albums_instead_of_a_third_message():
    ctx = _two_albums(10, 10)
    ctx.message.reply_to_message = Message.de_json(_photo(media_group_id="100", caption="&" * 850), None)
    ctx.message.caption = "/announce " + "б" * 500
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    first, second = [call.args[0].multi_media[0].message for call in ctx.client.await_args_list]
    assert first == "📢 Настолки\n\nМаша\nВход\n" + "&" * 850
    assert second == "Test\n" + "б" * 500 + "\nВторой этаж\n\nПерейти к сообщению ↗"


async def test_oversized_caption_is_sent_once_and_album_keeps_the_link():
    ctx = _two_albums(2, 2)
    ctx.message.caption = "/announce " + "б" * 1000
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_awaited_once()
    assert "б" * 1000 in ctx.bot.send_message.await_args.kwargs["text"]
    assert ctx.bot.send_message.await_args.kwargs["reply_markup"] is None
    ctx.client.assert_awaited_once()
    items = ctx.client.await_args.args[0].multi_media
    assert [item.message for item in items] == ["Перейти к сообщению ↗", "", "", ""]


async def test_live_photos_retain_motion_when_combined():
    photo = Message.de_json(_photo(live_photo={
        "file_id": "video", "file_unique_id": "vid", "width": 42, "height": 42, "duration": 1,
    }), None)
    ctx = _caption_context(photo=photo.photo, reply_to_message=photo)
    assert await AnnounceFeature().chat(ctx)
    live, still = ctx.bot.send_media_group.await_args.kwargs["media"]
    assert (live.media, live.photo, still.media) == ("video", "photo", "photo")

    ctx = _caption_context(media_group_id="200")
    animated = _album_item(31, 200)
    animated.media.live_photo = True
    animated.media.video = types.Document(101, 42, b"video", None, "video/mp4", 280, 2, [])
    ctx.client.get_messages.return_value = [_album_item(30, 200), animated]
    assert await AnnounceFeature().chat(ctx)
    item = ctx.client.await_args.args[0].multi_media[1]
    assert item.media.live_photo and item.media.video.id == 101 and bytes(item)


async def test_media_restrictions_do_not_trigger_public_start_mentions():
    ctx = _caption_context()
    ctx.bot.copy_message.side_effect = Forbidden("Media restricted")
    assert await AnnounceFeature().chat(ctx)
    ctx.message.reply_text.assert_awaited_once()
    assert ctx.message.reply_text.await_args.kwargs["text"] == (
        "Не удалось отправить сообщение ещё 1 участнику. Попробуй позже."
    )


async def test_never_send_albums_from_a_different_account():
    ctx = _two_albums(2, 2)
    ctx.client.get_me.return_value = User(7, bot=False)
    assert await AnnounceFeature().chat(ctx)
    ctx.client.assert_not_awaited()
    ctx.bot.send_message.assert_not_awaited()
    assert "Ничего не разослал" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_missing_album_prevents_partial_broadcast():
    ctx = _caption_context(media_group_id="200")
    ctx.client.get_messages.return_value = [None, SimpleNamespace(id=31, grouped_id=201)]
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.copy_messages.assert_not_awaited()
    assert "Ничего не разослал" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_album_error_does_not_repeat_the_first_batch_or_misreport_closed_dms():
    ctx = _two_albums(10, 10)
    ctx.client.get_participants.return_value = [User(i) for i in range(2, 6)]
    ctx.client.side_effect = [
        errors.PeerIdInvalidError(None), None, errors.ChatSendMediaForbiddenError(None),
        None, errors.UserIsBlockedError(None), None, errors.FloodWaitError(None, capture=0), None,
    ]
    assert await AnnounceFeature().chat(ctx)
    requests = [c.args[0] for c in ctx.client.await_args_list]
    assert [r.peer.id for r in requests] == [2, 3, 3, 4, 4, 5, 5, 5]
    assert requests[-1] is requests[-2]
    assert requests[-1].multi_media[0].message == "Перейти к сообщению ↗"
    ctx.bot.forward_message.assert_awaited_once()
    assert ctx.bot.forward_message.await_args.kwargs["chat_id"] == 5
    closed, incomplete = [call.kwargs["text"] for call in ctx.message.reply_text.await_args_list]
    assert "tg://user?id=2" in closed and "/start" in closed
    assert incomplete == "Не удалось отправить все вложения 2 участникам."


async def test_one_poll_in_the_topic_then_both_albums_and_original_poll_for_each_member():
    ctx = _two_albums(10, 10)
    ctx.message.is_topic_message = True
    ctx.message.message_thread_id = 123
    ctx.client.get_participants.return_value = [User(3), User(4)]
    order = []

    async def create(**kwargs):
        order.append(("poll", kwargs["chat_id"], kwargs["message_thread_id"]))
        return ctx.bot.send_poll.return_value

    async def album(request):
        order.append(("album", request.peer.id, request.multi_media[0].media.id.id))

    async def forward(**kwargs):
        order.append(("forward", kwargs["chat_id"], kwargs["message_id"]))
        return ctx.bot.forward_message.return_value

    ctx.bot.send_poll.side_effect = create
    ctx.client.side_effect = album
    ctx.bot.forward_message.side_effect = forward
    assert await AnnounceFeature().chat(ctx)
    assert order == [
        ("poll", CHAT_ID, 123),
        ("album", 3, 3), ("album", 3, 30), ("forward", 3, 91),
        ("album", 4, 3), ("album", 4, 30), ("forward", 4, 91),
    ]


@pytest.mark.parametrize("decision", ["INFO", "INVITE or INFO", "", None, TimeoutError(), RuntimeError()])
async def test_info_or_unavailable_classifier_sends_only_the_announcement(decision, classifier):
    ctx = _context("Расписание на январь уже на сайте", users=[User(2), User(3)])
    if isinstance(decision, Exception):
        classifier.side_effect = decision
    else:
        classifier.return_value = decision
    assert await AnnounceFeature().chat(ctx)
    classifier.assert_awaited_once()
    ctx.bot.send_poll.assert_not_awaited()
    ctx.bot.forward_message.assert_not_awaited()
    assert [c.kwargs["chat_id"] for c in ctx.bot.send_message.await_args_list] == [2, 3]
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Разослал всем в лс"


async def test_cancellation_reply_is_classified_with_original_and_keeps_the_photo(classifier):
    ctx = _context("Отмена, сегодня не собираемся")
    ctx.message.reply_to_message = Message.de_json(_photo(caption="Кто сегодня в кино?"), None)
    classifier.return_value = "INFO"
    assert await AnnounceFeature().chat(ctx)
    classifier.assert_awaited_once()
    assert json.loads(classifier.await_args.args[2][0][1]) == {
        "original": "Кто сегодня в кино?", "message": "Отмена, сегодня не собираемся",
    }
    ctx.bot.copy_message.assert_awaited_once()
    ctx.bot.send_poll.assert_not_awaited()
    ctx.bot.forward_message.assert_not_awaited()


@pytest.mark.parametrize("reason", ["no_text", "ai_disabled", "category_disabled"])
async def test_no_ai_request_without_text_or_permission(reason, classifier):
    ctx = _context("" if reason == "no_text" else "Кто с нами?")
    ctx.message.reply_to_message = Message.de_json(_photo(), None)
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    if reason == "ai_disabled":
        settings.disabled_features.add("ai")
    elif reason == "category_disabled":
        settings.enabled_capabilities.discard("ai")
    assert await AnnounceFeature().chat(ctx)
    classifier.assert_not_awaited()
    ctx.bot.copy_message.assert_awaited_once()
    ctx.bot.send_poll.assert_not_awaited()
    ctx.bot.forward_message.assert_not_awaited()


async def test_poll_creation_failure_stops_before_sending_dms():
    ctx = _context()
    ctx.bot.send_poll.side_effect = Forbidden("Polls not allowed")
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.forward_message.assert_not_awaited()
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Не смог создать опрос. Ничего не разослал."


async def test_failed_or_unrelated_poll_forward_is_reported_without_repeating_the_dm(monkeypatch):
    monkeypatch.setenv("PTB_TIMEDELTA", "1")
    ctx = _context(users=[User(2), User(3), User(4)])
    ctx.bot.forward_message.side_effect = [
        Forbidden("Forwarding restricted"), SimpleNamespace(poll=SimpleNamespace(id="other")),
        RetryAfter(0), ctx.bot.forward_message.return_value,
    ]
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_poll.assert_awaited_once()
    assert ctx.bot.send_message.await_count == 3
    assert [c.kwargs["chat_id"] for c in ctx.bot.forward_message.await_args_list] == [2, 3, 4, 4]
    ctx.message.reply_text.assert_awaited_once()
    assert ctx.message.reply_text.await_args.kwargs["text"] == (
        "Не смог переслать опрос 2 участникам. Проголосовать можно в чате."
    )


async def test_protected_poll_stays_in_the_group_and_is_never_recreated():
    ctx = _context()
    ctx.bot.send_poll.return_value.has_protected_content = True
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_poll.assert_awaited_once()
    ctx.bot.forward_message.assert_not_awaited()
    ctx.bot.send_message.assert_awaited_once()
    assert "Не смог переслать опрос 1 участнику" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_long_reply_keeps_both_authors_and_protects_both_parts():
    comment = "б" * 3000
    ctx = _context(comment)
    ctx.message.has_protected_content = True
    source = ctx.message.reply_to_message = make_context("source").message
    source.chat.title = "Настолки"
    source.from_user.full_name = "Маша"
    source.text = "а" * 3000
    source.link = "https://t.me/c/123456789/12"
    assert await AnnounceFeature().chat(ctx)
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
    assert await AnnounceFeature().chat(ctx)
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
    assert await AnnounceFeature().chat(ctx)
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
        ctx.message.text = "/announce@otherbot привет"
        ctx.message.entities[0].length = len("/announce@otherbot")
    await AnnounceFeature().chat(ctx)
    ctx.client.get_participants.assert_not_awaited()
    ctx.bot.send_poll.assert_not_awaited()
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
    assert await AnnounceFeature().chat(ctx)
    ctx.bot.send_message.assert_not_awaited()
    ctx.bot.send_poll.assert_not_awaited()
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
    assert await AnnounceFeature().chat(ctx)
    header, limited, retried = [call.kwargs for call in ctx.bot.send_message.await_args_list]
    assert visible_text(header["text"], header["parse_mode"]) == "📢 Настолки\n\nTest"
    assert limited == retried
    assert retried["text"] == source.caption
    assert retried["parse_mode"] is retried["reply_markup"] is None
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Разослал всем в лс"
