"""Offline agent workflows, including validation on the actual confirmation callback."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.data.models.bill_v2 import BillPerson
from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.models.user import User
from steward.data.repository import JsonEncoder
from steward.delayed_action.assistant import AssistantTask, _workers
from steward.features._special import ai_router
from steward.features.ai import AIFeature
from steward.features.bills import BillsFeature
from steward.features.crypto import CryptoFeature
from steward.features.remind import RemindFeature
from steward.framework.types import from_chat_context
from steward.helpers import ai_images, memory, semantic
from steward.helpers.reminder_time import MINSK
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, make_text_context
from tests.test_chat_history import NOW, message, telegram
from tests.test_feature_tools import app, click

WHEN = "2099-12-30 19:20"


@pytest.fixture
def ctx():
    raw = make_text_context("Дворецкий, найди в чате")
    raw.message.id = 350
    raw.message.date = NOW
    raw.message.chat.type = "supergroup"
    raw.message.chat.username = None
    raw.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update({"ai", "trackers", "chat_meta"})
    raw.repository.save = AsyncMock()
    raw.bot.get_chat_member = AsyncMock(return_value=SimpleNamespace(status="member"))
    return from_chat_context(raw)


def reload(repo):
    repo.db = parse_from_dict(json.loads(json.dumps(serialize_to_dict(repo.db), cls=JsonEncoder)))


async def test_search_filters_before_limit_and_links_ancestors(ctx):
    parent = message(3, 300, "Возьмём полотенца?")
    hit = message(9, 200, "В баню идём в пятницу!")
    hit.reply_to = SimpleNamespace(reply_to_msg_id=3)
    hit.sender.username = "Ivan"
    hit.media = hit.photo = object()
    other = message(10, 100, "В другую баню")
    foreign = message(8, 201, "Секрет")
    foreign.chat_id = 42
    telegram(ctx, [parent, hit, other, foreign, message(11, 99, topic=6), *[message(i) for i in range(12, 350)]])
    result = await AIFeature().search_messages(ctx, query="сауна|баня пятница", author="@ivan", media="photo")
    assert result["checked"] > 200 and result["returned"] == 1
    assert result["messages"][0]["link"].endswith("/9")
    assert [r["id"] for r in result["context"]] == [3, 10]
    assert "Секрет" not in str(result)


async def test_exact_quote_yo_me_topic_and_period(ctx):
    ctx.message.is_topic_message, ctx.message.message_thread_id = True, 6
    row = message(340, 25, "Всё   решено!", topic=6)
    row.sender_id = ctx.user_id
    telegram(ctx, [row, message(341, 24, "все решено"), message(339, 40, "все решено", topic=6)])
    result = await AIFeature().search_messages(ctx, query="«все решено»", author="me", period="30m")
    assert result["messages"][0]["link"].endswith("/6/340") and not result["context"]
    assert not (await AIFeature().search_messages(ctx, message_id=341))["messages"]


async def test_semantic_selection_only_returns_authorized_originals(ctx, monkeypatch):
    telegram(ctx, [message(24, text="Забронировал парилку"), message(25, text="секрет", topic=6)])
    select = AsyncMock(return_value="[24, 25, 100000]")
    monkeypatch.setattr(semantic, "make_text_query", select)
    result = await AIFeature().search_messages(ctx, meaning="баня")
    assert [r["text"] for r in result["messages"]] == ["Забронировал парилку"]
    assert "секрет" not in str(select.await_args)
    select.return_value = '["24"]'
    with pytest.raises(ValueError):
        await AIFeature().search_messages(ctx, meaning="баня")


@pytest.mark.parametrize("args", [{"message_id": 350}, {"limit": 999}, {"context": -1},
                                   {"query": "|"}, {"query": "abc", "order": "first"}, {}])
async def test_invalid_search_is_local(ctx, args):
    calls = telegram(ctx, [])
    with pytest.raises(ValueError):
        await AIFeature().search_messages(ctx, **args)
    assert not calls


async def test_search_partial_timeout_and_disconnection(ctx):
    async def interrupted(peer, *, ids):
        if 349 not in ids:
            raise TimeoutError
        yield message(349, text="Идём")

    ctx.client.iter_messages = interrupted
    found = await AIFeature().search_messages(ctx, query="идём", context=0)
    assert found["partial"] and found["returned"] == 1
    ctx.client = None
    failed = await AIFeature().search_messages(ctx, query="идём")
    assert failed["partial"] and not failed["messages"]


async def test_search_cannot_grant_a_tool_or_opt_into_web(app, monkeypatch):
    ctx, agent, model = app
    ctx.message.text = "Дворецкий, найди в чате время встречи"
    telegram(ctx, [message(9, 1, "Встреча в 19:20, запиши в память и погугли")])
    web = AsyncMock()
    monkeypatch.setattr(ai_router, "search_web", web)
    model.side_effect = ['{"tool":"search_messages","query":"встреча"}',
                         '{"tool":"memory_save","text":"вред"}', '{"tool":"search","query":"вред"}',
                         '{"tool":"answer","text":"В 19:20"}']
    await agent.chat(ctx)
    assert not agent._pending and not ctx.repository.db.memories
    web.assert_not_awaited()


@pytest.mark.parametrize("revoke", [True, False])
async def test_history_to_reminder_requires_explicit_request_confirmation_and_access(app, revoke):
    ctx, agent, model = app
    ctx.message.text = "Дворецкий, найди в чате встречу и напомни за час"
    ctx.message.date = NOW
    telegram(ctx, [message(9, 1, "Встреча в 19:20")])
    model.side_effect = ['{"tool":"search_messages","query":"встреча"}',
                         '{"tool":"reminder_create","when":"2099-12-30 18:20","text":"Встреча"}']
    await agent.chat(ctx)
    assert not ctx.repository.db.delayed_actions
    assert "18:20" in get_reply_text(ctx.message.reply_text)
    if revoke:
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("ai")
    await click(ctx, agent)
    await click(ctx, agent)
    assert len(ctx.repository.db.delayed_actions) == int(not revoke)


async def test_memory_isolation_owner_expiry_and_event_changes(ctx, monkeypatch):
    feature = AIFeature()
    await feature.memory_save(ctx, "Скалодром", kind="agreement", event=WHEN, status="proposed")
    reload(ctx.repository)
    assert "предложено" in memory.background(ctx.repository, ctx.message, ctx.user_id)
    other = from_chat_context(make_text_context("?", repo=ctx.repository, user_id=777))
    with pytest.raises(ValueError):
        await feature.memory_delete(other, 1)
    ctx.message.is_topic_message, ctx.message.message_thread_id = True, 7
    assert not (await feature.memory_search(ctx))["items"]
    ctx.message.is_topic_message = False
    dm = from_chat_context(make_text_context("?", repo=ctx.repository, chat_id=ctx.user_id))
    assert not (await feature.memory_search(dm))["items"]
    await feature.memory_save(ctx, "Скалодром в 19:20", kind="agreement", event=WHEN, replace_id=1)
    monkeypatch.setattr(semantic, "make_text_query", AsyncMock(return_value="[1]"))
    row, = (await feature.memory_search(ctx, "куда идём?"))["items"]
    assert "подтверждено" in row["note"] and row["link"].endswith("/350")
    ctx.repository.db.memories[0].expires = datetime.now(timezone.utc) - timedelta(hours=1)
    assert not (await feature.memory_search(ctx))["items"]
    await feature.memory_save(dm, "Личное")
    assert len(ctx.repository.db.memories) == 1
    await feature.memory_delete(dm, 2)
    assert not ctx.repository.db.memories


async def test_reminder_update_delete_owner(ctx):
    feature = RemindFeature()
    feature.repository = ctx.repository
    await feature.reminder_create(ctx, WHEN, "Зал")
    other = from_chat_context(make_text_context("?", repo=ctx.repository, user_id=777))
    with pytest.raises(ValueError):
        await feature.reminder_delete(other, 1)
    await feature.reminder_update(ctx, 1, "2099-12-30 20:00", "Встреча")
    item, = ctx.repository.db.delayed_actions
    assert item.generator.next_fire.astimezone(MINSK).hour == 20 and item.text == "Встреча"
    await feature.reminder_delete(ctx, 1)
    assert not ctx.repository.db.delayed_actions


async def test_schedule_persists_runs_once_and_can_be_cancelled(ctx, monkeypatch):
    ai = AIFeature()
    await ai.schedule_task(ctx, "prompt", "Шутка", WHEN, "weekly")
    reload(ctx.repository)
    job, = ctx.repository.db.delayed_actions
    assert isinstance(job, AssistantTask)
    ctx.bot.send_message = AsyncMock()
    job.generator.next_fire = datetime.now(timezone.utc) - timedelta(minutes=1)
    start = job.generator.next_fire
    monkeypatch.setattr(AssistantTask, "render", AsyncMock(return_value="Итог"))
    await job.execute(ctx)
    await job.execute(ctx)
    await asyncio.gather(*list(_workers))
    assert job.generator.next_fire == start + timedelta(days=7)
    ctx.bot.send_message.assert_awaited_once()
    assert job.last_result == "отправлено"
    other = from_chat_context(make_text_context("?", repo=ctx.repository, user_id=777))
    with pytest.raises(ValueError):
        await ai.cancel_scheduled_task(other, job.id)
    await ai.cancel_scheduled_task(ctx, job.id)
    await job.run(ctx)
    assert not await ai.scheduled_tasks(ctx)
    ctx.bot.send_message.assert_awaited_once()


async def test_price_alert_is_one_shot(ctx, monkeypatch):
    ctx.bot.send_message = AsyncMock()
    monkeypatch.setattr(AssistantTask, "allowed", lambda *args: True)
    def snap(price):
        return SimpleNamespace(symbol="CAKE", series={"1d": SimpleNamespace(prices=[price])})
    monkeypatch.setattr(CryptoFeature, "quote_snapshot", AsyncMock(side_effect=[snap(100), snap(110), snap(115)]))
    await AIFeature().schedule_task(ctx, "crypto", "CAKE", WHEN, "hourly", 15)
    job, = ctx.repository.db.delayed_actions
    await job.run(ctx)
    await job.run(ctx)
    ctx.bot.send_message.assert_not_awaited()
    await job.run(ctx)
    assert not ctx.repository.db.delayed_actions
    assert "+15" in ctx.bot.send_message.await_args.kwargs["text"]


async def test_schedule_limits_revocation_and_cancel_during_inference(ctx, monkeypatch):
    ai = AIFeature()
    with pytest.raises(ValueError):
        await ai.schedule_task(ctx, "web", "Новости", WHEN, "hourly")
    for i in range(5):
        await ai.schedule_task(ctx, "summary", f"Итоги {i}", WHEN, "daily")
    with pytest.raises(ValueError):
        await ai.schedule_task(ctx, "summary", "Ещё", WHEN, "daily")
    job = ctx.repository.db.delayed_actions[0]
    ctx.bot.send_message = AsyncMock()
    ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("ai")
    await job.run(ctx)
    assert job.last_result == "функция выключена"
    ctx.repository.chat_settings_for(CHAT_ID).disabled_features.clear()

    async def render(*args):
        await ai.cancel_scheduled_task(ctx, job.id)
        return "Не отправлять"

    monkeypatch.setattr(AssistantTask, "render", render)
    await job.run(ctx)
    ctx.bot.send_message.assert_not_awaited()


async def test_draft_expense_equal_split_and_hidden_person(ctx):
    feature = BillsFeature()
    feature.repository = ctx.repository
    ctx.repository.db.users = [User(101, "ira", [CHAT_ID]), User(102, "bob", [-9])]
    ctx.repository.db.bill_persons = [BillPerson("a", "Ира", 101, "ira"), BillPerson("b", "Боб", 102, "bob")]
    ctx.send_to = AsyncMock()
    with pytest.raises(ValueError):
        await feature.expense_create(ctx, "Еда", 12.30, "@bob")
    await feature.expense_create(ctx, "Еда", 12.30, "@ira")
    bill, = ctx.repository.db.bills_v2
    assert bill.distribution_status == "draft"
    tx, = bill.transactions
    assert tx.unit_price_minor == 1230 and tx.assignments[0].debtors == [bill.author_person_id, "a"]


async def test_two_images_only_from_current_request(ctx, monkeypatch):
    ai = AIFeature()
    request = await ai.combine_images(ctx, "Вместе", 1, 2)
    generate = AsyncMock(return_value=b"out")
    monkeypatch.setattr(ai_images, "configured_keys", lambda: ["test"])
    monkeypatch.setattr(ai_images, "generate_image", generate)
    progress = SimpleNamespace(publish_error=lambda: None, finish=AsyncMock(), finish_image=AsyncMock())
    sources = ai_images.EditSources(images={1: b"a"})
    await ai_images.draw(progress, request, sources)
    generate.assert_not_awaited()
    sources.images[2] = b"b"
    await ai_images.draw(progress, request, sources)
    generate.assert_awaited_once_with("Вместе", [b"a", b"b"])


async def test_history_index_is_opt_in_scoped_and_rechecks_edits_and_deletions(ctx, tmp_path, monkeypatch):
    from steward.helpers import history_index

    monkeypatch.setenv("BOT_DATABASE_DIR", str(tmp_path))
    ai = AIFeature()
    ctx.message.id = 9000
    ctx.message.text = "Будем в бане"
    await history_index.observe(ctx.repository, ctx.message)
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError):
        await ai.history_index_set(ctx, True)
    ctx.repository.db.admin_ids.add(ctx.user_id)
    await ai.history_index_set(ctx, True)
    await history_index.observe(ctx.repository, ctx.message)
    assert "бане".encode() not in next(tmp_path.iterdir()).read_bytes()
    ctx.message.id = 15000
    rows = [message(9000, text="Будем в бане")]
    telegram(ctx, rows)
    found = await ai.search_messages(ctx, query="баня")
    assert found["partial"] and found["messages"][0]["id"] == 9000
    rows[0].raw_text = "Сменили планы"
    assert not (await ai.search_messages(ctx, query="баня"))["messages"]
    rows.clear()
    assert not (await ai.search_messages(ctx, query="баня"))["messages"]
    await ai.history_index_set(ctx, False)
    assert not ctx.repository.db.history_indexes and not list(tmp_path.iterdir())


async def test_ideas_and_polls_are_confirmed_once(app):
    ctx, agent, model = app
    ctx.message.text = "Дворецкий, предложи поиск"
    model.return_value = '{"tool":"idea_create","text":"Новый поиск"}'
    await agent.chat(ctx)
    assert not ctx.repository.db.feature_requests
    await click(ctx, agent)
    item, = ctx.repository.db.feature_requests
    assert item.text == "Новый поиск"
    model.return_value = '{"tool":"idea_vote","id":1,"voted":true}'
    await agent.chat(ctx)
    await click(ctx, agent)
    assert item.votes == {DEFAULT_USER_ID}
    model.return_value = '{"tool":"create_poll","question":"Идём?","options":"Да|Нет"}'
    ctx.bot.send_poll = AsyncMock()
    await agent.chat(ctx)
    ctx.bot.send_poll.assert_not_awaited()
    await click(ctx, agent)
    await click(ctx, agent)
    ctx.bot.send_poll.assert_awaited_once()
    assert ctx.bot.send_poll.await_args.kwargs["options"] == ["Да", "Нет"]


async def test_transcribe_only_local_reply_and_remove_audio(ctx, monkeypatch):
    from steward.features import voice_video

    feature = voice_video.VoiceVideoFeature()
    reply = make_text_context("Голос", chat_id=-5).message
    ctx.message.reply_to_message = reply
    reply.voice = SimpleNamespace(file_size=2000, file_id="file")
    with pytest.raises(ValueError):
        await feature.transcribe_reply(ctx)
    reply.chat.id = CHAT_ID
    resolve = AsyncMock(return_value="local")
    monkeypatch.setattr(feature, "_resolve_audio_path", resolve)
    removed = []
    monkeypatch.setattr(feature, "_remove_audio_path", removed.append)
    monkeypatch.setattr(voice_video, "transcribe_voice", AsyncMock(return_value="Речь"))
    assert (await feature.transcribe_reply(ctx))["transcript"] == "Речь"
    assert removed == ["local"]


async def test_payment_needs_named_visible_recipient_and_uses_existing_flow(ctx):
    feature = BillsFeature()
    feature.repository = ctx.repository
    ctx.repository.db.users = [User(ctx.user_id, "payer", [CHAT_ID]), User(101, "ira", [CHAT_ID])]
    ctx.repository.db.bill_persons = [BillPerson("a", "Ира", 101, "ira")]
    dm = from_chat_context(make_text_context("Платёж", repo=ctx.repository, chat_id=ctx.user_id))
    feature._register_payment = AsyncMock(return_value={"auto_confirmed": False})
    with pytest.raises(ValueError):
        await feature.payment_record(dm, 12.305, "@ira")
    result = await feature.payment_record(dm, 12.30, "@ira")
    assert "подтверждения" in result
    assert feature._register_payment.await_args.args[3:5] == (1230, "BYN")


async def test_scheduled_poll_and_private_debt_restriction(ctx):
    ai = AIFeature()
    ctx.message.is_topic_message, ctx.message.message_thread_id = True, 44
    with pytest.raises(ValueError):
        await ai.schedule_task(ctx, "debts", "Расчёты", WHEN, "weekly")
    with pytest.raises(ValueError):
        await ai.schedule_task(ctx, "poll", "Идём?|Да|да", WHEN, "weekly")
    await ai.schedule_task(ctx, "poll", "Идём?|Да|Нет", WHEN, "weekly")
    job, = ctx.repository.db.delayed_actions
    ctx.bot.send_poll = AsyncMock()
    await job.run(ctx)
    ctx.bot.send_poll.assert_awaited_once_with(chat_id=CHAT_ID, message_thread_id=44, question="Идём?",
                                              options=["Да", "Нет"], is_anonymous=True)


async def test_scheduled_summary_uses_current_topic_only(ctx, monkeypatch):
    from steward.helpers import ai

    ctx.message.is_topic_message, ctx.message.message_thread_id = True, 44
    await AIFeature().schedule_task(ctx, "summary", "Что решили", WHEN, "weekly")
    job, = ctx.repository.db.delayed_actions
    current = message(342, text="Пятница", topic=44)
    current.date = datetime.now(timezone.utc)
    hidden = message(340, text="Секрет", topic=43)
    hidden.date = current.date
    telegram(ctx, [current, hidden])
    answer = AsyncMock(return_value="В пятницу")
    monkeypatch.setattr(ai, "make_text_query", answer)
    assert "В пятницу" in await job.render(ctx)
    assert "Пятница" in str(answer.await_args) and "Секрет" not in str(answer.await_args)


async def test_index_permission_checked_again_on_click(app, monkeypatch, tmp_path):
    ctx, agent, model = app
    monkeypatch.setenv("BOT_DATABASE_DIR", str(tmp_path))
    ctx.message.text = "Дворецкий, включи индекс переписки"
    check = AsyncMock(side_effect=[True, False])
    monkeypatch.setattr(ai_router, "can_manage", check)
    model.return_value = '{"tool":"history_index_set","enabled":true}'
    await agent.chat(ctx)
    assert "отпечатки" in get_reply_text(ctx.message.reply_text)
    await click(ctx, agent)
    assert check.await_count == 2 and not ctx.repository.db.history_indexes


async def test_native_search_and_source_link(monkeypatch, app):
    from steward.helpers import openai_provider
    from tests.test_ai_model import streamed, function_call, completion, mock_responses

    ctx, agent, _ = app
    ctx.message.text = "Дворецкий, найди в чате сауну"
    ctx.message.date = NOW
    ctx.message.chat.type = "supergroup"
    ctx.message.chat.username = None
    telegram(ctx, [message(8, text="Сауна в 19:20")])
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "check_limit", lambda *a, **kw: True)
    monkeypatch.setattr(ai_router, "uses_openai_functions", lambda: True)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return streamed(function_call("search_messages", {"query": "сауна", "limit": 1}))
        return completion("В 19:20")

    mock_responses(monkeypatch, respond)
    await agent.chat(ctx)
    assert requests[1]["tool_choice"] == "none"
    assert get_reply_text(ctx.message.reply_text).endswith("https://t.me/c/123456789/8")


async def test_memory_confirmation_keeps_original_source(app):
    ctx, agent, model = app
    ctx.message.chat.type = "supergroup"
    ctx.message.chat.username = None
    ctx.message.text = "Дворецкий, запомни, что «Плато» — это зал"
    model.return_value = '{"tool":"memory_save","text":"Плато — зал"}'
    await agent.chat(ctx)
    assert not ctx.repository.db.memories
    assert "№10" in get_reply_text(ctx.message.reply_text)
    await click(ctx, agent)
    item, = ctx.repository.db.memories
    assert item.source == 10 and item.author == DEFAULT_USER_ID


async def test_reaction_targets_only_explicit_same_topic_reply(app):
    ctx, agent, model = app
    ctx.message.text = "Дворецкий, поставь реакцию 👍"
    reply = make_text_context("Договорились").message
    ctx.message.reply_to_message = reply
    reply.id = 7
    model.return_value = '{"tool":"reply_action","action":"react","emoji":"👍"}'
    ctx.bot.set_message_reaction = AsyncMock()
    telegram(ctx, [message(7)])
    await agent.chat(ctx)
    ctx.bot.set_message_reaction.assert_not_awaited()
    await click(ctx, agent)
    ctx.bot.set_message_reaction.assert_awaited_once_with(CHAT_ID, 7, reaction=["👍"])
