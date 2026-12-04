from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from telegram import PhotoSize, User as TelegramUser
from telethon import functions, types

from steward.avatar_watcher import AvatarWatcher
from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.models.user import User
from steward.features.ava_watch import AvaWatchFeature, StoriesTestFeature
from steward.group_stories import GroupStories, StoryUnavailable
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, make_context, make_repository


def photos(key):
    return SimpleNamespace(photos=([[
        PhotoSize("small", key + "-small", 40, 40),
        PhotoSize("file-" + key, key, 640, 640),
    ]] if key else []))


def setup_watch():
    repo = make_repository()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("trackers")
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    repo.db.users.append(User(99, "martin", [CHAT_ID], first_name="Мартин"))
    bot = AsyncMock()
    bot.get_chat_member.return_value = SimpleNamespace(
        status="member", user=TelegramUser(99, "Мартин", False),
    )
    bot.get_user_profile_photos.return_value = photos("A")
    watcher = AvatarWatcher(repo, bot)
    watcher.stories = AsyncMock()
    return repo, watcher


def command(feature_class, watcher, args=""):
    feature = feature_class()
    feature.repository = watcher.repository
    feature.watcher = watcher
    ctx = make_context(feature.command, args, repo=feature.repository)
    ctx.message.chat.type = "supergroup"
    return feature, ctx


async def test_registers_by_name_and_deletes_both_messages(monkeypatch):
    repo, watcher = setup_watch()
    feature, ctx = command(AvaWatchFeature, watcher, "Мартин")
    ack = AsyncMock()
    ctx.message.reply_text.return_value = ack
    monkeypatch.setattr("steward.features.ava_watch.asyncio.sleep", AsyncMock())
    assert await feature.chat(ctx)
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Ок"
    ctx.message.delete.assert_awaited_once()
    ack.delete.assert_awaited_once()
    await watcher.subscribe(CHAT_ID, 99)
    assert [(w.user_id, w.photo_id) for w in repo.db.avatar_watches] == [(99, "A")]
    watcher.stories.publish.assert_not_awaited()


async def test_ambiguous_names_and_unconfigured_group():
    repo, watcher = setup_watch()
    repo.db.users.append(User(100, "other", [CHAT_ID], first_name="Мартин"))
    feature, ctx = command(AvaWatchFeature, watcher, "мартин")
    assert await feature.chat(ctx)
    assert "@username" in ctx.message.reply_text.await_args.kwargs["text"]
    watcher.stories.check.side_effect = StoryUnavailable("Нужны бусты")
    feature, ctx = command(AvaWatchFeature, watcher, "@martin")
    assert await feature.chat(ctx)
    assert ctx.message.reply_text.await_args.kwargs["text"] == "Нужны бусты"
    assert not repo.db.avatar_watches
    ctx.message.delete.assert_not_awaited()


async def test_change_retry_restart_and_hidden_photo(monkeypatch):
    repo, watcher = setup_watch()
    await watcher.subscribe(CHAT_ID, 99)
    watch, = repo.db.avatar_watches
    publish = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(watcher, "_publish", publish)
    for unchanged in (None, "A"):
        watcher.bot.get_user_profile_photos.return_value = photos(unchanged)
        await watcher.check_watch(watch)
    publish.assert_not_awaited()
    watcher.bot.get_user_profile_photos.return_value = photos("B")
    with pytest.raises(TimeoutError):
        await watcher.check_watch(watch)
    first_id = publish.await_args.args[-1]
    repo.db = parse_from_dict(serialize_to_dict(repo.db))
    watch, = repo.db.avatar_watches
    assert watch.photo_id == "A"
    publish.side_effect = None
    await watcher.check_watch(watch)
    assert publish.await_args.args[-1] == first_id
    await watcher.check_watch(watch)
    assert publish.await_count == 2
    assert watch.photo_id == "B"


async def test_disabled_watch_and_departed_member():
    repo, watcher = setup_watch()
    await watcher.subscribe(CHAT_ID, 99)
    watch, = repo.db.avatar_watches
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.clear()
    watcher.bot.get_user_profile_photos.reset_mock()
    await watcher.check_watch(watch)
    watcher.bot.get_user_profile_photos.assert_not_awaited()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("trackers")
    watcher.bot.get_user_profile_photos.return_value = photos("B")
    watcher.bot.get_chat_member.return_value.status = "left"
    await watcher.check_watch(watch)
    assert not repo.db.avatar_watches
    watcher.stories.publish.assert_not_awaited()


async def test_stories_test_posts_polaroid_without_creating_watch():
    repo, watcher = setup_watch()
    feature, ctx = command(StoriesTestFeature, watcher)
    ctx.message.from_user = TelegramUser(DEFAULT_USER_ID, "Мартин", False)
    watcher.bot.get_user_profile_photos.return_value = photos(None)
    assert await feature.chat(ctx)
    chat_id, jpeg, caption, _ = watcher.stories.publish.await_args.args
    assert chat_id == CHAT_ID
    assert caption == "Тест · 🎉 У Мартина новая ава! 🥳"
    with Image.open(BytesIO(jpeg)) as image:
        assert image.size == (1080, 1920) and image.format == "JPEG"
    assert not repo.db.avatar_watches


async def test_publisher_targets_checked_peer_with_user_session(tmp_path, monkeypatch):
    path = tmp_path / "admin.session"
    path.touch()
    monkeypatch.setenv("STORIES_SESSION_PATH", str(path))
    client = AsyncMock()
    client.get_me.return_value = types.User(id=123, first_name="Админ", bot=False)
    peer = types.InputPeerChannel(867, 5309)
    client.get_input_entity.return_value = peer
    client.return_value = SimpleNamespace(count_remains=1)
    monkeypatch.setattr("steward.group_stories.session_client", lambda path: client)
    await GroupStories().publish(CHAT_ID, b"jpeg", "🎉 У Мартина новая ава! 🥳", 17)
    check, send = (call.args[0] for call in client.await_args_list)
    assert isinstance(check, functions.stories.CanSendStoryRequest)
    assert isinstance(send, functions.stories.SendStoryRequest)
    assert check.peer == send.peer == peer
    assert send.random_id == 17 and send.period == 86400
    assert len(send.privacy_rules) == 1
    assert isinstance(send.privacy_rules[0], types.InputPrivacyValueAllowAll)
    assert isinstance(send.media, types.InputMediaUploadedPhoto)
    client.disconnect.assert_awaited_once()


async def test_first_visible_photo_after_empty_baseline_is_downloaded_and_published(monkeypatch):
    repo, watcher = setup_watch()
    watcher.bot.get_user_profile_photos.return_value = photos(None)
    await watcher.subscribe(CHAT_ID, 99)
    watch, = repo.db.avatar_watches
    data = BytesIO()
    Image.new("RGB", (240, 240), "#a75b4b").save(data, "JPEG")
    download = AsyncMock(return_value=data.getvalue())
    monkeypatch.setattr("steward.avatar_watcher.fetch_tg_file_bytes", download)
    watcher.bot.get_user_profile_photos.return_value = photos("new")
    await watcher.check_watch(watch)
    download.assert_awaited_once_with(watcher.bot, "file-new")
    chat_id, _, caption, _ = watcher.stories.publish.await_args.args
    assert (chat_id, caption) == (CHAT_ID, "🎉 У Мартина новая ава! 🥳")
    assert watch.photo_id == "new"


async def test_missing_session_never_posts(tmp_path, monkeypatch):
    monkeypatch.setenv("STORIES_SESSION_PATH", str(tmp_path / "absent.session"))
    with pytest.raises(StoryUnavailable, match="ещё не создана"):
        await GroupStories().publish(CHAT_ID, b"jpeg", "Тест", 62)
