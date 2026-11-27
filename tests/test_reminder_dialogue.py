import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.repository import JsonEncoder
from steward.delayed_action.reminder import ReminderGenerator
from steward.features.remind import RemindFeature
from steward.framework.types import from_chat_context
from steward.helpers import reminder_ai
from steward.helpers.reminder_time import MINSK
from tests.conftest import make_repository, make_text_context


def message(text, mid, repo, user=12345, chat=-100, topic=None):
    ctx = make_text_context(text, repo=repo, chat_id=chat, user_id=user)
    ctx.bot.id = 810
    ctx.bot.username = "testbot"
    ctx.message.message_id = mid
    ctx.message.message_thread_id = topic
    sent = ctx.message.reply_text.return_value
    sent.message_id = mid + 100
    sent.from_user.id = ctx.bot.id
    sent.forward_origin = None
    return ctx


def click(ctx, mid):
    result = from_chat_context(ctx)
    result.message = None
    result.callback_query = MagicMock(message=MagicMock(message_id=mid))
    result.callback_query.message.reply_text = AsyncMock(return_value=MagicMock(message_id=mid + 100))
    result.toast = AsyncMock()
    result.edit = AsyncMock()
    return result


async def test_question_free_reply_correction_and_save(monkeypatch):
    repo = make_repository()
    feature = RemindFeature()
    model = AsyncMock(side_effect=[
        {"question": "В пятницу во сколько?", "choices": ["09:00", "13:00", "19:00"]},
        {"schedule": "07.08.2037 07:30", "text": "Купить билеты"},
        {"schedule": "08.08.2037 07:30", "text": "Купить билеты"},
    ])
    monkeypatch.setattr(reminder_ai, "ask_json", model)
    first = message("Напомни в пятницу купить билеты", 1, repo, chat=12345)
    assert await feature.chat(first)
    question, = feature.drafts.values()
    assert question.choices == ["09:00", "13:00", "19:00"]
    answer = message("В половине восьмого утра", 2, repo, chat=12345)
    assert await feature.chat(answer)
    assert model.await_args.args[2]["dialogue"][0] == first.message.text
    first_preview, = feature.drafts
    correction = message("Нет, в субботу", 3, repo, chat=12345)
    correction.message.reply_to_message = answer.message.reply_text.return_value
    assert await feature.chat(correction)
    assert first_preview not in feature.drafts
    key, = feature.drafts
    assert not repo.db.delayed_actions
    await feature.draft_action(click(correction, 103), key, "save")
    await feature.draft_action(click(correction, 103), key, "save")
    reminder, = repo.db.delayed_actions
    assert reminder.generator.next_fire.astimezone(MINSK) == datetime(2037, 8, 8, 7, 30, tzinfo=MINSK)
    assert reminder.source_message_id == 1


async def test_poster_clarify_choice_and_compute_offset(monkeypatch):
    feature = RemindFeature()
    repo = make_repository()
    ctx = message("Напомни за два дня", 5, repo)
    poster = message("Концерт", 1, repo).message
    poster.photo = [SimpleNamespace(file_id="poster")]
    ctx.message.reply_to_message = poster
    ocr = AsyncMock(return_value=("Летний концерт", ["15.06 · Продажи", "20.06.2037 19:30 · Концерт"]))
    monkeypatch.setattr(reminder_ai, "read_poster", ocr)
    model = AsyncMock(side_effect=[
        {"event_at": "20.06.2037 19:30", "lead_minutes": 2880, "text": "Концерт"},
    ])
    monkeypatch.setattr(reminder_ai, "ask_json", model)
    assert await feature.chat(ctx)
    key, = feature.drafts
    wrong = message("x", 6, repo, user=211)
    await feature.draft_action(click(wrong, 105), key, "1")
    model.assert_not_awaited()
    await feature.draft_action(click(ctx, 105), key, "1")
    ocr.assert_awaited_once()
    assert "20.06.2037 19:30 · Концерт" == model.await_args.args[2]["dialogue"][-1]
    key, = feature.drafts
    draft = feature.drafts[key]
    assert draft.generator.next_fire.astimezone(MINSK) == datetime(2037, 6, 18, 19, 30, tzinfo=MINSK)
    assert "20.06.2037" in draft.turns[-1] and "18.06.2037" in draft.turns[-1]
    await feature.draft_action(click(ctx, draft.card_id), key, "save")
    assert repo.db.delayed_actions[0].source_message_id == 1


async def test_saved_correction_keeps_text_id_and_series(monkeypatch):
    repo = make_repository()
    feature = RemindFeature()
    ctx = message("x", 10, repo)
    at = datetime(2037, 5, 18, 11, tzinfo=timezone.utc)
    await feature.store_reminder(from_chat_context(ctx), ReminderGenerator(at, 86400, 4), "цитата 29 июня", 10)
    saved, = repo.db.delayed_actions
    correction = message("Нет, 20 июня", 11, repo)
    correction.message.reply_to_message = ctx.message.reply_text.return_value
    model = AsyncMock(return_value={"schedule": "20.06.2037 14:00", "text": "перефразировано"})
    monkeypatch.setattr(reminder_ai, "ask_json", model)
    assert await feature.chat(correction)
    assert saved.generator.next_fire == at
    key, = feature.drafts
    await feature.draft_action(click(correction, 111), key, "save")
    assert repo.db.delayed_actions == [saved]
    assert saved.generator.next_fire == datetime(2037, 6, 20, 11, tzinfo=timezone.utc)
    assert saved.text == "цитата 29 июня" and saved.generator.repeat_remaining == 4
    assert saved.confirmation_message_id == 211


@pytest.mark.parametrize(("interval", "delay"), [(None, "10"), (86400, "day")])
async def test_snooze_is_once_survives_reload_and_keeps_recurrence(interval, delay):
    repo = make_repository()
    feature = RemindFeature()
    ctx = message("x", 1, repo)
    await feature.store_reminder(from_chat_context(ctx), ReminderGenerator(datetime.now(timezone.utc), interval), "книга", 1)
    source, = repo.db.delayed_actions
    ctx.bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=40))
    await source.execute(ctx)
    payload = serialize_to_dict(repo.db)
    repo.db = parse_from_dict(json.loads(json.dumps(payload, cls=JsonEncoder)))
    callback = click(ctx, 40)
    callback.callback_query.message.date = datetime(2026, 1, 5, 6, 15, tzinfo=timezone.utc)
    await feature.snooze(click(message("x", 2, repo, user=23), 40), delay, source.id)
    next_original = repo.db.delayed_actions[0].generator.next_fire if interval else None
    await feature.snooze(callback, delay, source.id)
    await feature.snooze(callback, delay, source.id)
    copies = [r for r in repo.db.delayed_actions if r.id != source.id]
    copy, = copies
    assert copy.source_message_id == 1 and copy.generator.interval_seconds is None
    now = datetime.now(MINSK)
    if interval:
        assert repo.db.delayed_actions[0].generator.next_fire == next_original
        local = copy.generator.next_fire.astimezone(MINSK)
        assert local.date() == now.date() + timedelta(days=1) and (local.hour, local.minute) == (9, 15)
    else:
        assert abs((copy.generator.next_fire - now - timedelta(minutes=10)).total_seconds()) < 5


async def test_summary_is_scoped_and_only_selected_item_becomes_draft(monkeypatch):
    feature = RemindFeature()
    repo = make_repository()
    for mid, author, topic, text in [(1, 55, 7, "секрет"), (2, 12345, 8, "другая тема"),
                                     (3, 12345, 7, "Беру мяч"), (4, 12345, 7, "Зал ещё не забронирован")]:
        ctx = message(text, mid, repo, user=author, topic=topic)
        ctx.message.forward_origin = SimpleNamespace(sender_user_name="Иван", date=datetime.now(MINSK))
        assert not await feature.chat(ctx)
    ctx = message("что мы решили?", 5, repo, topic=7)
    model = AsyncMock(side_effect=[
        {"items": [{"source": 1, "text": "Иван берёт мяч", "action": True},
                   {"source": 2, "text": "Бронь остаётся открытой", "action": False}]},
        {"question": "Когда напомнить о мяче?", "choices": []},
    ])
    monkeypatch.setattr(reminder_ai, "ask_json", model)
    assert await feature.chat(ctx)
    excerpts = model.await_args.args[2]
    assert len(excerpts) == 2 and "Иван" in excerpts["1"] and "Беру мяч" in excerpts["1"]
    key, = feature.drafts
    await feature.draft_action(click(ctx, 105), key, "item")
    assert "мяч" in model.await_args.args[2]["source"]
    assert not repo.db.delayed_actions
    assert not feature._forward_batch(from_chat_context(ctx))


async def test_stale_correction_does_not_overwrite_another_edit(monkeypatch):
    repo = make_repository()
    feature = RemindFeature()
    ctx = message("x", 9, repo)
    await feature.store_reminder(from_chat_context(ctx), ReminderGenerator(datetime.now(timezone.utc)), "мяч", 1)
    reminder, = repo.db.delayed_actions
    reply = message("в 2037 году", 20, repo)
    reply.message.reply_to_message = ctx.message.reply_text.return_value
    monkeypatch.setattr(reminder_ai, "ask_json", AsyncMock(return_value={"schedule": "10.01.2037 15:00", "text": "мяч"}))
    assert await feature.chat(reply)
    key, = feature.drafts
    reminder.text = "Новое описание"
    await feature.draft_action(click(reply, 120), key, "save")
    assert reminder.text == "Новое описание" and len(repo.db.delayed_actions) == 1


async def test_old_record_loads_and_legacy_receipt_can_be_corrected(monkeypatch):
    repo = make_repository()
    feature = RemindFeature()
    ctx = message("x", 9, repo)
    await feature.store_reminder(from_chat_context(ctx), ReminderGenerator(datetime.now(timezone.utc)), "мяч", 1)
    payload = json.loads(json.dumps(serialize_to_dict(repo.db), cls=JsonEncoder))
    for name in ("confirmation_message_id", "delivery_message_id"):
        payload["delayed_actions"][0].pop(name)
    repo.db = parse_from_dict(payload)
    reply = message("перенеси на среду", 10, repo)
    reply.message.reply_to_message = ctx.message.reply_text.return_value
    reply.message.reply_to_message.text = ctx.message.reply_text.await_args.kwargs["text"]
    monkeypatch.setattr(reminder_ai, "ask_json", AsyncMock(return_value={"schedule": "10.01.2037 15:00", "text": "мяч"}))
    assert await feature.chat(reply)
    key, = feature.drafts
    assert feature.drafts[key].target is repo.db.delayed_actions[0]


async def test_poster_dates_from_vision_keep_their_labels(monkeypatch):
    ctx = from_chat_context(message("афиша", 2, make_repository()))
    photo = SimpleNamespace(file_id="photo")

    async def fetch(bot, file_id, path, *, max_bytes):
        assert file_id == "photo"
        path.write_bytes(b"test")

    monkeypatch.setattr(reminder_ai, "fetch_tg_file_to", fetch)
    model = AsyncMock(return_value=json.dumps({
        "title": "Летний концерт",
        "events": [{"when": "10 июня", "label": "Продажи"},
                   {"when": "20 июня 19:30", "label": "Концерт"}],
    }))
    monkeypatch.setattr(reminder_ai, "make_openrouter_query", model)
    text, choices = await reminder_ai.read_poster(ctx, (photo, "image/png"))
    assert "Летний концерт" in text and choices == ["10 июня · Продажи", "20 июня 19:30 · Концерт"]
    image = model.await_args.args[2][0][1][0]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")
