"""Tests for RemindFeature/RemindersFeature: add, remove, list."""
import datetime
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from steward.delayed_action.reminder import ReminderDelayedAction, ReminderGenerator
from steward.features.remind import RemindFeature, RemindersFeature
from steward.helpers.reminder_time import MINSK, parse_reminder_time
from tests.conftest import invoke, make_context, make_repository

CHAT_ID = -100123456789


def _reminder(id: str, text: str) -> ReminderDelayedAction:
    return ReminderDelayedAction(
        id=int(id) if str(id).isdigit() else 1,
        chat_id=CHAT_ID,
        user_id=12345,
        text=text,
        created_at=datetime.datetime.now(datetime.timezone.utc),
        generator=ReminderGenerator(
            next_fire=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1),
        ),
    )


class TestReminders:
    async def test_empty(self):
        repo = make_repository()
        reply, ok = await invoke(RemindersFeature, "/reminders", repo)
        assert ok
        assert "нет" in reply

    async def test_shows_active_reminders(self):
        repo = make_repository()
        repo.db.delayed_actions = [_reminder("1", "купить молоко")]
        reply, ok = await invoke(RemindersFeature, "/reminders", repo)
        assert ok
        assert "купить молоко" in reply

    async def test_accessible_via_remind_list(self):
        repo = make_repository()
        repo.db.delayed_actions = [_reminder("1", "позвонить")]
        reply, ok = await invoke(RemindFeature, "/remind list", repo)
        assert ok
        assert "позвонить" in reply


class TestRemindRemove:
    async def test_removes_reminder(self):
        repo = make_repository()
        repo.db.delayed_actions = [_reminder("1", "купить молоко")]
        reply, ok = await invoke(RemindFeature, "/remind remove 1", repo)
        assert ok
        assert "Удалено" in reply
        assert len(repo.db.delayed_actions) == 0

    async def test_not_found(self):
        repo = make_repository()
        reply, ok = await invoke(RemindFeature, "/remind remove 999", repo)
        assert ok
        assert "не найдено" in reply


class TestRemindEdit:
    async def test_edits_reminder(self):
        repo = make_repository()
        repo.db.delayed_actions = [_reminder("1", "старый текст")]
        reply, ok = await invoke(RemindFeature, "/remind edit 1 новый текст", repo)
        assert ok
        assert "новый текст" in reply
        assert repo.db.delayed_actions[0].text == "новый текст"

    async def test_not_found(self):
        repo = make_repository()
        reply, ok = await invoke(RemindFeature, "/remind edit 999 новый текст", repo)
        assert ok
        assert "не найдено" in reply


class TestRemindAdd:
    async def test_adds_reminder_with_interval(self):
        repo = make_repository()
        reply, ok = await invoke(RemindFeature, "/remind 10m купить молоко", repo)
        assert ok
        assert "✅" in reply
        assert len(repo.db.delayed_actions) == 1
        assert repo.db.delayed_actions[0].text == "купить молоко"
        assert isinstance(repo.db.delayed_actions[0].id, int)
        assert repo.db.delayed_actions[0].id > 0

    async def test_invalid_time(self):
        repo = make_repository()
        reply, ok = await invoke(RemindFeature, "/remind notatime купить молоко", repo)
        assert ok
        assert "распознать" in reply
        assert len(repo.db.delayed_actions) == 0

    async def test_no_text(self):
        repo = make_repository()
        reply, ok = await invoke(RemindFeature, "/remind 10m", repo)
        assert ok
        assert "текст" in reply
        assert len(repo.db.delayed_actions) == 0


NOW = datetime.datetime(2026, 11, 25, 14, 25, tzinfo=MINSK)
GRADUATION = 'надо проникнуть к кому-то на выпускной. В прошлый раз "22:30 был салют 29 июня понедельник"'


@pytest.mark.parametrize("when", ["12:00 20.06.2027", "20.06.2027 12:00", "20 июня 2027 в 12"])
async def test_graduation_date_and_quote(monkeypatch, when):
    from steward.features import remind

    monkeypatch.setattr(remind, "datetime", MagicMock(now=lambda tz: NOW.astimezone(tz)))
    repo = make_repository()
    reply, ok = await invoke(RemindFeature, f"/remind@testbot {when} {GRADUATION}", repo)
    assert ok
    reminder, = repo.db.delayed_actions
    assert reminder.generator.next_fire == datetime.datetime(2027, 6, 20, 9, tzinfo=datetime.timezone.utc)
    assert reminder.text == GRADUATION
    assert "20.06.2027 в 12:00" in reply and GRADUATION in reply and "№1" in reply
    listing, _ = await invoke(RemindersFeature, "/reminders", repo)
    assert "20.06.2027 в 12:00" in listing and GRADUATION in listing


@pytest.mark.parametrize(("when", "expected"), [
    ("через полчаса", "2026-11-25 14:55"), ("через 15 минут", "2026-11-25 14:40"),
    ("через час и 30 минут", "2026-11-25 15:55"), ("2h30m", "2026-11-25 16:55"),
    ("завтра в 9", "2026-11-26 09:00"), ("в пятницу в 6 вечера", "2026-11-27 18:00"),
    ("послезавтра в 12", "2026-11-27 12:00"), ("12:00", "2026-11-26 12:00"),
    ("1.01 12:00", "2027-01-01 12:00"), ("29.02 09:00", "2028-02-29 09:00"),
])
def test_schedule_prefix(when, expected):
    when_utc, _, text = parse_reminder_time(when + " вспомнить 12:00 01.01.2029", NOW)
    assert when_utc.astimezone(MINSK).strftime("%Y-%m-%d %H:%M") == expected
    assert text == "вспомнить 12:00 01.01.2029"


@pytest.mark.parametrize("when", ["12:00 31.02.2027", "20.06.2027 25:00", "12:99",
                                  "сегодня в 9", "12:00 15.01.2020", "завтра", "0m", "9" * 100 + "d"])
async def test_bad_schedule_is_not_saved(when, monkeypatch):
    monkeypatch.setattr("steward.features.remind.datetime", MagicMock(now=lambda tz: NOW.astimezone(tz)))
    repo = make_repository()
    monkeypatch.setattr("steward.helpers.reminder_ai.ask_json", AsyncMock(return_value={"question": "Во сколько?"}))
    reply, ok = await invoke(RemindFeature, f"/remind {when} встреча", repo)
    assert ok and reply and "✅" not in reply
    assert not repo.db.delayed_actions


async def test_repeat_uses_local_weekday_and_shows_actual_first_date(monkeypatch):
    monkeypatch.setattr("steward.features.remind.datetime", MagicMock(now=lambda tz: NOW.astimezone(tz)))
    repo = make_repository()
    reply, _ = await invoke(RemindFeature, "/remind 00:30 x3 пн xylophone", repo)
    reminder, = repo.db.delayed_actions
    assert "30.11.2026 в 00:30" in reply
    assert reminder.generator.next_fire.astimezone(MINSK).weekday() == 0
    assert reminder.generator.repeat_remaining == 3 and reminder.text == "xylophone"


@pytest.mark.parametrize(("command", "source_text", "caption", "expected"), [
    ("через полчаса", "Цена *100* < 200", None, "Цена *100* < 200"),
    ("завтра в 9", None, "Фото договора", "Фото договора"),
    ("через час", None, None, "Вернуться к сообщению"),
    ("через час свой текст", "пост", None, "свой текст"),
])
async def test_reply_reminder_creation_and_delivery(command, source_text, caption, expected):
    ctx = make_context("remind", args=command)
    ctx.message.reply_to_message = MagicMock(chat=ctx.message.chat, message_id=22, text=source_text, caption=caption)
    feature = RemindFeature()
    feature.repository = ctx.repository
    assert await feature.chat(ctx)
    reminder, = ctx.repository.db.delayed_actions
    assert reminder.text == expected and reminder.source_message_id == 22
    assert ctx.message.reply_text.call_args.kwargs["parse_mode"] is None
    ctx.bot.send_message = AsyncMock()
    await reminder.execute(ctx)
    ctx.bot.send_message.assert_awaited_once_with(
        CHAT_ID, "🔔 " + expected, reply_to_message_id=22, allow_sending_without_reply=True, reply_markup=ANY,
    )
    assert not ctx.repository.db.delayed_actions
    assert ctx.repository.db.completed_reminders[0].text == expected


@pytest.mark.parametrize(("comment", "expected"), [
    ("", "Вернуться к сообщению"), (" проверить билет", "проверить билет"),
])
async def test_reminder_on_direct_upload_does_not_repeat_its_schedule(comment, expected):
    ctx = make_context("remind")
    ctx.message.message_id = 23
    ctx.message.text, ctx.message.caption = None, f"/remind 10m{comment}"
    ctx.message.effective_attachment = ctx.message.document = MagicMock()
    feature = RemindFeature()
    feature.repository = ctx.repository
    assert await feature.chat(ctx)
    reminder, = ctx.repository.db.delayed_actions
    assert (reminder.source_message_id, reminder.text) == (23, expected)


async def test_mini_app_uses_same_date_and_rejects_leftover_text(monkeypatch):
    from steward.features.remind import http as server

    repo = make_repository()
    request = MagicMock(app={"repository": repo})
    monkeypatch.setattr(server, "session_user_id", lambda req: 123)
    body = {"time": "12:00 20.06.2037", "text": "встреча", "chat_id": CHAT_ID}
    request.json = AsyncMock(return_value=body)
    response = await server.handle_reminder_create(request)
    assert response.status == 201
    assert repo.db.delayed_actions[0].generator.next_fire.astimezone(MINSK).year == 2037
    body["time"] += " завтра"
    assert (await server.handle_reminder_create(request)).status == 400
    assert len(repo.db.delayed_actions) == 1


async def test_ai_suggestion_requires_author_confirmation(monkeypatch):
    from steward.features._special import ai_router
    from steward.framework.types import from_chat_context
    from tests.conftest import make_text_context

    ctx = make_text_context("Дворецкий, напомни про <книгу> через полчаса")
    ctx.bot.username = "testbot"
    ctx.message.get_bot.return_value.username = "testbot"
    remind = RemindFeature()
    remind.repository = ctx.repository
    router = ai_router.AiRouterHandler([remind])
    router.repository = ctx.repository
    ctx.repository.chat_settings_for(ctx.message.chat.id).enabled_capabilities.add("trackers")
    model = AsyncMock(return_value='{"schedule":"30m","text":"про <книгу>"}')
    monkeypatch.setattr("steward.helpers.reminder_ai.make_text_query", model)
    sent = ctx.message.reply_text.return_value
    sent.message_id = 42
    assert await router.chat(ctx)
    model.assert_awaited_once()
    assert not ctx.repository.db.delayed_actions
    preview = ctx.message.reply_text.call_args.kwargs
    assert "<книгу>" in preview["text"] and "(Минск)" in preview["text"]
    assert preview["parse_mode"] is None
    key, = remind.drafts
    callback = from_chat_context(ctx)
    callback.callback_query = MagicMock(message=sent)
    callback.edit = AsyncMock()
    await remind.draft_action(callback, key, "save")
    reminder, = ctx.repository.db.delayed_actions
    assert reminder.text == "про <книгу>"
    assert not remind.drafts


@pytest.mark.parametrize("response", ["?", "/remind remove 1", "/ban 12", "/remind 10m а\n/ban 12", TimeoutError()])
async def test_ai_failure_and_invalid_suggestion(response, monkeypatch):
    from steward.features._special.ai_router import AiRouterHandler
    from tests.conftest import make_text_context

    ctx = make_text_context("Дворецкий, напомни про встречу")
    ctx.bot.username = "testbot"
    feature = RemindFeature()
    router = AiRouterHandler([feature])
    ctx.repository.chat_settings_for(ctx.message.chat.id).enabled_capabilities.add("trackers")
    model = AsyncMock(side_effect=response) if isinstance(response, Exception) else AsyncMock(return_value=response)
    monkeypatch.setattr("steward.helpers.reminder_ai.make_text_query", model)
    assert await router.chat(ctx)
    assert not ctx.repository.db.delayed_actions
    assert all(d.mode == "question" for d in feature.drafts.values())
    assert "завтра в 9" in ctx.message.reply_text.call_args.kwargs["text"]


async def test_move_corrects_existing_reminder_in_place():
    repo = make_repository()
    existing = _reminder("29", GRADUATION)
    repo.db.delayed_actions = [existing]
    command = "/remind move 29 12:00 20.06.2037"
    original = existing.generator.next_fire
    await invoke(RemindFeature, command, repo, chat_id=CHAT_ID - 1)
    await invoke(RemindFeature, command + " лишний текст", repo)
    assert existing.generator.next_fire == original
    reply, _ = await invoke(RemindFeature, command, repo)
    assert repo.db.delayed_actions == [existing] and existing.text == GRADUATION
    assert existing.generator.next_fire == datetime.datetime(2037, 6, 20, 9, tzinfo=datetime.timezone.utc)
    assert "№29" in reply and "20.06.2037 в 12:00" in reply
