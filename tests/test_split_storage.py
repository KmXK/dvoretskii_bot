import asyncio
import json
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from steward.data.models.channel_subscription import ChannelSubscription
from steward.data.models.db import Database, serialize_to_dict
from steward.data.repository import JsonEncoder, Repository
from steward.data.split_storage import SYSTEM_FIELDS, SplitJsonStorage
from steward.delayed_action.channel_subscription import ChannelSubscriptionDelayedAction
from steward.delayed_action.generators.constant_generator import ConstantGenerator
from steward.delayed_action.reminder import ReminderDelayedAction, ReminderGenerator


def legacy_database():
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    generator = ConstantGenerator(start=now, period=timedelta(days=1))
    subscription = ChannelSubscription(7, "channel", 123, [time(9)], 57, id=1)
    reminder = ReminderDelayedAction(
        generator=ReminderGenerator(now), id=2, chat_id=123, user_id=45,
        text="remember", created_at=now,
    )
    job = ChannelSubscriptionDelayedAction(generator=generator, subscription_id=1)
    db = Database(
        admin_ids={45}, channel_subscriptions=[subscription],
        delayed_actions=[job, reminder, job], last_message_at={123: now},
        data_offsets={"video": 1.5},
    )
    return json.loads(json.dumps(serialize_to_dict(db), cls=JsonEncoder))


def read(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize("use_legacy_mount", [False, True])
async def test_migration_and_restart(tmp_path, use_legacy_mount):
    directory = tmp_path / "volume" if use_legacy_mount else tmp_path
    source = tmp_path / "db.json"
    previous = legacy_database()
    source.write_text(json.dumps(previous))
    storage = SplitJsonStorage(directory, legacy=source)
    repo = Repository(storage)
    await repo.migrate()

    primary = read(storage.primary)
    system = read(storage.system)
    assert SYSTEM_FIELDS.isdisjoint(primary)
    assert SYSTEM_FIELDS <= system.keys()
    assert primary["admin_ids"] == [45]
    assert system["data_offsets"] == previous["data_offsets"]
    assert [a["id"] for a in primary["delayed_actions"]] == [2]
    assert [entry["index"] for entry in system["delayed_actions"]] == [0, 2]
    assert "last_post_id" not in primary["channel_subscriptions"][0]
    assert system["subscription_last_post_ids"] == {"1": 57}
    assert await storage.read_dict() == previous

    if use_legacy_mount:
        source.write_text("{}")  # Replacements of the old mount must be ignored.
    repo.db.channel_subscriptions[0].last_post_id = 60
    primary_inode = storage.primary.stat().st_ino
    await asyncio.gather(repo.save(), repo.save())
    assert storage.primary.stat().st_ino == primary_inode

    restarted = Repository(SplitJsonStorage(directory, legacy=source))
    await restarted.migrate()
    assert restarted.db.channel_subscriptions[0].last_post_id == 60
    assert restarted.db.delayed_actions == repo.db.delayed_actions
    assert restarted.db.last_message_at == repo.db.last_message_at
    assert not restarted.db.bill_activity

    repo.db.channel_subscriptions.clear()
    repo.db.delayed_actions = [repo.db.delayed_actions[1]]
    await repo.save()
    assert read(storage.system)["subscription_last_post_ids"] == {}
    assert read(storage.system)["delayed_actions"] == []


@pytest.mark.parametrize(("destination", "expect_new"), [
    ("db.json.pending", False), ("db2.json", True), ("db.json", True),
])
async def test_recover_interrupted_pair(tmp_path, monkeypatch, destination, expect_new):
    storage = SplitJsonStorage(tmp_path)
    old = legacy_database()
    await storage.write_dict(old)
    new = {**old, "admin_ids": [99], "data_offsets": {"video": 4.5}}
    replace = Path.replace

    def interrupt(path, target):
        if target.name == destination:
            raise OSError("interrupted")
        return replace(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            await storage.write_dict(new)
    reopened = SplitJsonStorage(tmp_path)
    assert await reopened.read_dict() == (new if expect_new else old)
    await reopened.write_dict(new)
    assert await SplitJsonStorage(tmp_path).read_dict() == new


@pytest.mark.parametrize("missing", ["db.json", "db2.json"])
async def test_missing_half_is_not_reinitialized(tmp_path, missing):
    storage = SplitJsonStorage(tmp_path)
    await storage.write_dict(legacy_database())
    (tmp_path / missing).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        await Repository(SplitJsonStorage(tmp_path)).migrate()
    assert not (tmp_path / missing).exists()


async def test_empty_database_and_corrupt_sidecar(tmp_path):
    directory = tmp_path / "new"
    storage = SplitJsonStorage(directory)
    repo = Repository(storage)
    await repo.migrate()
    primary = storage.primary.read_bytes()
    expected = json.loads(json.dumps(serialize_to_dict(repo.db), cls=JsonEncoder))
    assert await storage.read_dict() == expected
    storage.system.write_text("{")
    with pytest.raises(json.JSONDecodeError):
        await Repository(SplitJsonStorage(directory)).migrate()
    assert storage.primary.read_bytes() == primary
    assert storage.system.read_text() == "{"


async def test_db_command_exports_restorable_pair(tmp_path):
    from unittest.mock import AsyncMock, MagicMock

    from steward.features.db import DbFeature
    from steward.framework import CommandInput, FeatureContext, MessageContent

    directory = tmp_path / "restored"
    directory.mkdir()
    storage = SplitJsonStorage(tmp_path)
    data = legacy_database()
    await storage.write_dict(data)

    update = MagicMock()
    update.message.chat.id = 123
    ctx = FeatureContext(update, MagicMock(), Repository(storage), AsyncMock(), MagicMock(), MagicMock())
    ctx.reply = AsyncMock()
    content = CommandInput(MessageContent(update.message, ""))
    feature = DbFeature()
    assert await feature.send_db(ctx, content) is False
    ctx.bot.send_media_group.assert_not_awaited()

    update.message.chat.id = feature.TARGET_CHAT_ID
    await feature.send_db(ctx, content)
    ctx.bot.send_media_group.assert_awaited_once()
    request = ctx.bot.send_media_group.await_args.kwargs
    assert request["chat_id"] == feature.TARGET_CHAT_ID
    documents = [item.media for item in request["media"]]
    assert [doc.filename for doc in documents] == ["db.json", "db2.json"]
    for doc in documents:
        (directory / doc.filename).write_bytes(doc.input_file_content)
    assert await SplitJsonStorage(directory).read_dict() == data

    ctx.bot.reset_mock()
    storage.system.unlink()
    await feature.send_db(ctx, content)
    ctx.bot.send_media_group.assert_not_awaited()
    assert "db2.json" in ctx.reply.await_args.args[0]


@pytest.mark.parametrize("already_split", [False, True])
async def test_crypto_cards_and_tiktok_cursors_survive_upgrade(tmp_path, already_split):
    storage = SplitJsonStorage(tmp_path)
    data = legacy_database()
    chat_id = -123
    preferences = {"symbol": "ETH", "period": "7d", "style": "candles", "quote": "BTC",
                   "comparisons": ["SOL"], "date_from": "", "date_to": ""}
    cards = {"42": "w_example"}
    chats = [{"chat_id": chat_id, "crypto": preferences, "crypto_cards": cards}, {"chat_id": 321}]
    data["chat_settings"] = chats
    subscription = data["channel_subscriptions"][0]
    subscription.update(source="tiktok", last_post_id=7412345678901234567)
    if already_split:
        await storage.write_dict(data)
        primary, system = read(storage.primary), read(storage.system)
        primary["chat_settings"] = chats
        del system["crypto_cards"]
        storage.primary.write_text(json.dumps(primary))
        storage.system.write_text(json.dumps(system))
    else:
        storage.primary.write_text(json.dumps(data))

    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    primary, system = read(storage.primary), read(storage.system)
    assert primary["chat_settings"][0]["crypto"] == preferences
    assert all("crypto_cards" not in chat for chat in primary["chat_settings"])
    assert system["crypto_cards"] == {str(chat_id): cards}
    assert primary["channel_subscriptions"][0]["source"] == "tiktok"
    assert "last_post_id" not in primary["channel_subscriptions"][0]
    assert system["subscription_last_post_ids"] == {"1": subscription["last_post_id"]}

    primary_inode = storage.primary.stat().st_ino
    repo.chat_settings_for(chat_id).crypto_cards.clear()
    repo.db.channel_subscriptions[0].last_post_id += 1
    await repo.save()
    assert storage.primary.stat().st_ino == primary_inode
    assert read(storage.system)["crypto_cards"] == {}

    restarted = Repository(SplitJsonStorage(tmp_path))
    await restarted.migrate()
    assert restarted.chat_settings_for(chat_id).crypto_cards == {}
    assert restarted.chat_settings_for(chat_id).crypto.quote == "BTC"
    assert restarted.db.channel_subscriptions[0].last_post_id == subscription["last_post_id"] + 1
    assert restarted.db.channel_subscriptions[0].source == "tiktok"
