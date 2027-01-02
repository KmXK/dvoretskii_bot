from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.bot import Bot
from steward.features import summarize
from steward.features.admin_stats import AdminStatsFeature
from tests.conftest import CHAT_ID, make_context


async def _items(items):
    for item in items:
        yield item


_ANNA = SimpleNamespace(id=1, first_name="Анна", last_name="Котова")
_BORIS = SimpleNamespace(id=2, username="boris")


def _item(text, reply=None, chat_id=CHAT_ID, sender=_BORIS, sender_id=None):
    return SimpleNamespace(
        raw_text=text, reply_to=reply, chat_id=chat_id, sender=sender,
        sender_id=sender.id if sender else sender_id,
    )


def _command(monkeypatch, items=(), anchor_text="Начало", topic=None):
    ctx = make_context("summarize")
    ctx.message.message_id = 50
    ctx.message.is_topic_message = topic is not None
    ctx.message.message_thread_id = topic
    ctx.message.reply_to_message = SimpleNamespace(
        message_id=40, chat=ctx.message.chat, caption=anchor_text, text=None, sender_chat=None, from_user=_ANNA,
        to_dict=dict,
    )
    ctx.client.iter_messages.return_value = _items(items)
    status = ctx.message.reply_text.return_value
    status.edit_text = AsyncMock()
    query = AsyncMock(return_value="• Тема разговора")
    monkeypatch.setattr(summarize, "make_text_query", query)
    return ctx, status, query


@pytest.mark.parametrize("topic", [None, 17])
async def test_reply_range_keeps_only_current_topic(monkeypatch, topic):
    direct = SimpleNamespace(forum_topic=True, reply_to_top_id=None, reply_to_msg_id=17)
    nested = SimpleNamespace(forum_topic=True, reply_to_top_id=17, reply_to_msg_id=41)
    ctx, status, query = _command(monkeypatch, [
        None, _item("   "), _item("Общая тема"), _item("Соседний чат", chat_id=12),
        _item("Тема   форума", direct), _item("Тема форума", direct), _item("Итог", nested),
    ], topic=topic)
    assert await summarize.SummarizeFeature().chat(ctx)
    ctx.client.iter_messages.assert_called_once_with(CHAT_ID, ids=range(41, 50))
    text = "Анна Котова: Начало\n" + (
        "@boris: Общая тема" if topic is None else "@boris: Тема форума\n@boris: Итог"
    )
    query.assert_awaited_once_with(
        ctx.update.effective_user.id, summarize.Model.SMART, [("user", text)],
        summarize._PROMPT, max_tokens=1024,
    )
    assert ctx.message.reply_text.await_args.kwargs["parse_mode"] == "HTML"
    assert "• Тема разговора" in status.edit_text.await_args.args[0]


async def test_keeps_matching_replies_from_different_authors(monkeypatch):
    channel = SimpleNamespace(id=-15, title="Организаторы")
    ctx, _, query = _command(monkeypatch, [
        _item("В пятницу", sender=_ANNA), _item("В пятницу"),
        _item("В пятницу", sender=SimpleNamespace(id=3, first_name="Анна", last_name="Котова")),
        _item("Забронировали", sender=None, sender_id=channel.id),
    ], anchor_text="Когда встречаемся?")
    ctx.message.reply_to_message.sender_chat = channel
    assert await summarize.SummarizeFeature().chat(ctx)
    assert query.await_args.args[2][0][1].splitlines() == [
        "Организаторы: Когда встречаемся?", "Анна Котова: В пятницу",
        "@boris: В пятницу", "Анна Котова (участник 4): В пятницу", "Организаторы: Забронировали",
    ]


async def test_reply_to_album_uses_all_captions_once(monkeypatch):
    sibling = _item("Место", sender=_ANNA)
    sibling.id = 41
    next_message = _item("Приеду")
    next_message.id = 42
    ctx, _, query = _command(monkeypatch, [sibling, next_message], anchor_text="Время")
    ctx.message.reply_to_message.media_group_id = "10"
    ctx.client.get_messages.return_value = [
        SimpleNamespace(id=i, raw_text=text, grouped_id=10)
        for i, text in [(39, "План"), (40, "Время"), (41, "Место")]
    ]
    assert await summarize.SummarizeFeature().chat(ctx)
    assert query.await_args.args[2][0][1] == "Анна Котова: План Время Место\n@boris: Приеду"


async def test_long_summary_is_delivered_in_full(monkeypatch):
    ctx, status, query = _command(monkeypatch)
    query.return_value = "Подробности разговора. " * 240
    assert await summarize.SummarizeFeature().chat(ctx)
    parts = [status.edit_text.await_args.args[0]]
    parts.extend(call.kwargs["text"] for call in ctx.message.reply_text.await_args_list[1:])
    assert all(len(part) <= 4096 for part in parts)
    assert "".join(parts) == f"Сообщения 1–1\n{query.return_value.strip()}"


async def test_without_reply_or_text(monkeypatch):
    ctx, status, query = _command(monkeypatch, anchor_text=None)
    assert await summarize.SummarizeFeature().chat(ctx)
    assert "нет текста" in status.edit_text.await_args.args[0]
    ctx.message.reply_to_message = None
    ctx.client.iter_messages.reset_mock()
    assert await summarize.SummarizeFeature().chat(ctx)
    assert "/summarize" in ctx.message.reply_text.await_args.kwargs["text"]
    ctx.client.iter_messages.assert_not_called()
    query.assert_not_awaited()


@pytest.mark.parametrize("second_fails", [False, True])
async def test_thousand_message_pages_arrive_in_order(monkeypatch, second_fails):
    ctx, status, query = _command(monkeypatch)
    ctx.message.message_id = 1042

    async def history():
        for i in range(41, 1040):
            yield _item(str(i))
        assert "Сообщения 1–1000" in status.edit_text.await_args.args[0]
        yield _item("Продолжение")
        yield _item("Финал")

    ctx.client.iter_messages.return_value = history()
    query.side_effect = ["Первая тема", ValueError("unavailable") if second_fails else "Вторая тема"]
    assert await summarize.SummarizeFeature().chat(ctx)
    calls = query.await_args_list
    assert len(calls) == 2
    assert calls[0].args[2][0][1].splitlines() == [
        "Анна Котова: Начало", *(f"@boris: {i}" for i in range(41, 1040)),
    ]
    assert calls[1].args[2] == [
        ("user", "Предыдущая сводка:\nПервая тема\n\nПродолжение переписки:\n@boris: Продолжение\n@boris: Финал"),
    ]
    status.edit_text.assert_awaited_once()
    last = ctx.message.reply_text.await_args.kwargs["text"]
    assert ("Не удалось" if second_fails else "Сообщения 1001–1002\nВторая тема") in last


async def test_long_messages_split_without_truncation():
    texts = [str(i) * 4096 for i in range(7)]
    batches = [batch async for batch in summarize._batches(_items(texts))]
    assert len(batches) == 2
    assert all(len(text) <= summarize._MAX_CHARS for _, text in batches)
    assert "\n".join(text for _, text in batches).splitlines() == texts


async def test_command_can_start_on_a_bot_statistics_report_during_session(monkeypatch):
    ctx, status, query = _command(monkeypatch, anchor_text="Статистика Дворецкого\nОтчёт за неделю")
    ctx.message.reply_to_message.from_user = ctx.bot
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("ai")
    lookup = MagicMock()
    monkeypatch.setattr("steward.features.routing.try_get_session_handler", lookup)
    bot = Bot([AdminStatsFeature(), summarize.SummarizeFeature()], ctx.repository, MagicMock())

    await bot._dispatch_action(ctx, "chat", None)

    lookup.assert_not_called()
    query.assert_awaited_once()
    assert "• Тема разговора" in status.edit_text.await_args.args[0]
