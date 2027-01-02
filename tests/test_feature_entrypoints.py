"""User-visible contracts for commands and passive features with no dedicated suite."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.features import ai_related, chat_collect, highcast_cleanup, tarot, tts, user_memory
from steward.features.alice import AliceFeature
from steward.features.diana import DianaFeature
from steward.features.holidays import HolidaysFeature
from steward.features.id import IdFeature
from steward.features.joke import JokeFeature
from steward.features.link import LinkFeature
from steward.features.message_info import MessageInfoFeature
from steward.features.multiply import MultiplyFeature
from steward.features.news_video import NewsVideoFeature
from steward.features.newtext import NewTextFeature
from steward.features.pasha import PashaFeature
from steward.features.react import ReactFeature
from steward.features.shazam import ShazamFeature
from steward.framework import FeatureContext
from tests.conftest import DEFAULT_USER_ID, invoke, make_context, make_repository, make_text_context


async def test_link_uses_replied_document_caption(telegram_command):
    ctx, _ = telegram_command("link", reply={
        "document": {"file_id": "file", "file_unique_id": "id"},
        "caption": "См. https://example.org/item",
    })
    feature = LinkFeature()
    feature._shorten = AsyncMock()
    assert await feature.chat(ctx)
    assert feature._shorten.await_args.args[1:] == ("https://example.org/item", "")


@pytest.mark.parametrize(("feature", "command", "expected"), [
    (LinkFeature, "/link", "Укажи ссылку"),
    (NewsVideoFeature, "/make_news", "Ответь этой командой на сообщение с новостью"),
    (ShazamFeature, "/shazam", "Ответь этой командой на голосовое"),
    (ReactFeature, "/react 101", "Укажите число от 1 до 100"),
    (PashaFeature, "/pasha", "Слушаю..."),
    (DianaFeature, "/diana", "Диана работает только"),
])
async def test_command_without_required_input_or_permission(feature, command, expected):
    reply, handled = await invoke(feature, command, make_repository())
    assert handled and expected in reply


@pytest.mark.parametrize(("feature", "command", "wizard"), [
    (IdFeature, "/id 3", "id:loop"),
    (NewTextFeature, "/newtext", "newtext:run"),
    (MultiplyFeature, "/multiply", "multiply:start"),
    (MessageInfoFeature, "/debug_msg", "debug_msg:run"),
])
async def test_command_enters_its_registered_wizard(monkeypatch, feature, command, wizard):
    start = AsyncMock()
    monkeypatch.setattr(feature, "start_wizard", start)
    assert (await invoke(feature, command, make_repository()))[1]
    assert start.await_args.args[0] == wizard
    if feature is IdFeature:
        assert start.await_args.kwargs == {"repeat": 3, "current": 0}


async def test_cached_holiday_is_returned_without_fetch():
    repo = make_repository()
    from steward.features import holidays
    repo.db.holiday_caches.append(SimpleNamespace(date=holidays.date.today().isoformat(), holidays=["Тестовый праздник"]))
    reply, handled = await invoke(HolidaysFeature, "/holidays", repo)
    assert handled and "Тестовый праздник" in reply


async def test_joke_schedule_can_be_switched_on_and_off():
    repo = make_repository()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    assert "Буду присылать" in (await invoke(JokeFeature, "/joke 10m", repo))[0]
    assert "Автоматические анекдоты выключены" in (await invoke(JokeFeature, "/joke off", repo))[0]


async def test_tts_list_handles_empty_provider(monkeypatch):
    repo = make_repository()
    repo.db.admin_ids.add(DEFAULT_USER_ID)
    monkeypatch.setattr(tts, "list_eleven_voices", AsyncMock(return_value=[]))
    assert "Список пуст" in (await invoke(tts.TtsTestFeature, "/tts list", repo))[0]


async def test_tarot_reports_empty_card_set(monkeypatch, tmp_path):
    for name in ("_TAROT_JSON_PATH", "_TAROT_CARDS_PATH", "_TAROT_TABLE_PATH"):
        monkeypatch.setattr(tarot, name, tmp_path)
    monkeypatch.setattr(tarot, "_load_tarot_cards", lambda: [])
    assert "Не удалось загрузить карты" in (await invoke(tarot.TarotFeature, "/tarot", make_repository()))[0]


async def test_passive_chat_collection_is_idempotent(monkeypatch):
    monkeypatch.setattr(chat_collect, "has_cached_avatar", lambda _: True)
    repo = make_repository()
    handler = chat_collect.ChatCollectFeature()
    handler.repository = repo
    handler._populate_cache()
    ctx = FeatureContext(**vars(make_context("id", repo=repo)))
    ctx.message.chat.title = "Наш чат"
    for _ in range(2):
        assert await handler.collect(ctx) is False
    assert [c.name for c in repo.db.chats] == ["Наш чат"]
    assert [u.chat_ids for u in repo.db.users] == [[ctx.chat_id]]
    assert ctx.chat_id in repo.db.last_message_at


async def test_ai_continuation_leaves_slash_commands_to_the_dispatcher(monkeypatch):
    ctx = FeatureContext(**vars(make_context("id")))
    ctx.message.reply_to_message = SimpleNamespace(id=12)
    ctx.repository.db.ai_messages[f"{ctx.chat_id}_12"] = SimpleNamespace(handler="ai", explicit_dialogue=True)
    stream = AsyncMock()
    monkeypatch.setattr(ai_related, "get_ai_stream_handler", lambda _: stream)
    monkeypatch.setattr(ai_related, "get_ai_quick_handler", lambda _: None)
    execute = AsyncMock()
    monkeypatch.setattr(ai_related, "execute_ai_request_streaming", execute)
    feature = ai_related.AiRelatedFeature()
    assert await feature.reply_thread(ctx) is False
    ctx.message.text = "продолжай"
    assert await feature.reply_thread(ctx) is True
    execute.assert_awaited_once_with(ctx, "продолжай", stream, "ai", quick_call=None)


async def test_memory_collector_skips_bot_and_waits_for_a_batch(monkeypatch):
    ctx = FeatureContext(**vars(make_context("id")))
    observe = MagicMock(return_value=None)
    monkeypatch.setattr(user_memory.chat_memory_collector, "observe", observe)
    handler = user_memory.UserMemoryFeature()
    ctx.message.from_user.is_bot = True
    assert await handler.observe(ctx) is False
    observe.assert_not_called()
    ctx.message.from_user.is_bot = False
    assert await handler.observe(ctx) is False
    observe.assert_called_once_with(ctx.user_id, ctx.message.text)


async def test_highcast_cleanup_targets_the_original_message():
    ctx = FeatureContext(**vars(make_context("id")))
    ctx.bot.set_message_reaction = AsyncMock()
    ctx.message.text = "✅ Отправлено!"
    ctx.message.reply_to_message = SimpleNamespace(message_id=55)
    feature = highcast_cleanup.HighcastCleanupFeature()
    assert await feature.cleanup_sent(ctx) is False
    ctx.message.from_user.username = "highcast23bot"
    assert await feature.cleanup_sent(ctx) is True
    assert ctx.bot.set_message_reaction.await_args.kwargs["message_id"] == 55
    ctx.message.delete.assert_awaited_once()


@pytest.mark.parametrize("address", ["Паша, привет", "Пашка, привет"])
async def test_common_names_do_not_trigger_pasha(address):
    assert not await PashaFeature().chat(make_text_context(address))


@pytest.mark.parametrize(("feature_cls", "address"), [
    (AliceFeature, "Алиса, привет"),
    (AliceFeature, "ЯНДЕКС, привет"),
    (PashaFeature, "Пашок, привет"),
    (PashaFeature, "ПП, привет"),
    (DianaFeature, "Диана, привет"),
])
async def test_named_persona_wins_over_existing_dialogue(monkeypatch, feature_cls, address):
    from steward.features import _persona

    ctx = make_text_context(address)
    ctx.message.chat.type = "private"
    ctx.message.reply_to_message = SimpleNamespace(id=11)
    ctx.repository.db.ai_messages[f"{ctx.message.chat.id}_11"] = SimpleNamespace(handler="ai", explicit_dialogue=True)
    assert not await ai_related.AiRelatedFeature().chat(ctx)
    persona = feature_cls()
    persona.repository = ctx.repository
    monkeypatch.setattr(persona, "_within_rate", lambda _: True)
    execute = AsyncMock()
    monkeypatch.setattr(_persona, "execute_ai_request_streaming", execute)
    assert await persona.chat(ctx)
    assert execute.await_args.args[1:] == ("привет", persona._stream, persona.persona_name)


@pytest.mark.parametrize("event", ["message", "kicked", "left", "restricted"])
async def test_departure_revokes_only_the_left_chat_and_is_idempotent(event):
    from steward.bot.bot import Bot
    from steward.data.models.user import User

    repo = make_repository()
    repo.db.users = [User(1, chat_ids=[-10, -20]), User(2, chat_ids=[-10])]
    repo.save = AsyncMock()
    bot = Bot([], repo, MagicMock())
    update = MagicMock(chat_member=None)
    update.effective_chat.id = -10
    if event == "message":
        update.message.left_chat_member.id = 1
    else:
        member = MagicMock(status=event, is_member=False)
        member.user.id = 1
        update.chat_member = SimpleNamespace(new_chat_member=member)
    for _ in range(2):
        await bot._member_left(update, None)
    assert [u.id for u in repo.users_in_chat(-10)] == [2]
    assert [u.id for u in repo.users_in_chat(-20)] == [1]
    assert 1 not in {u.id for u in repo.users_visible_to_user(2)}
    repo.save.assert_awaited_once()
