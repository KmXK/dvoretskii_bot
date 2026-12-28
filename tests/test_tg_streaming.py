"""Offline checks for the one-message progress lifecycle."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message
from telegram.error import BadRequest, RetryAfter

from steward.helpers import tg_streaming as tg
from tests.conftest import CHAT_ID, MockRequest, make_bot


@pytest.fixture
def target(monkeypatch):
    monkeypatch.setenv("PTB_TIMEDELTA", "1")
    monkeypatch.setattr(tg, "_STATUS_DELAY", 0.02)
    monkeypatch.setattr(tg, "_FIRST_TEXT_DELAY", 0.005)
    monkeypatch.setattr(tg, "_DEFAULT_MIN_INTERVAL", 0.01)
    sent = MagicMock(edit_text=AsyncMock(), delete=AsyncMock())
    message = MagicMock(reply_text=AsyncMock(return_value=sent))
    message.get_bot.return_value.send_chat_action = AsyncMock()
    return message


async def test_fast_answer_has_no_placeholder_or_extra_edit(target):
    async def chunks():
        yield "hello "
        yield "world"
    sent = await tg.stream_reply(target, chunks())
    target.reply_text.assert_awaited_once()
    assert target.reply_text.await_args.args[0] == "hello world"
    sent.edit_text.assert_not_awaited()


async def test_native_markdown_table_is_a_real_reply_in_the_same_topic():
    request = MockRequest()
    bot, app = await make_bot(request)
    target = Message.de_json({
        "message_id": 45, "date": 1, "chat": {"id": CHAT_ID, "type": "supergroup"},
        "message_thread_id": 11, "is_topic_message": True,
    }, bot)

    async def chunks():
        yield "\\## Модели\n\n\\| Производитель | Маркировка |\n\n\\|---|---|\n\n"
        yield "\\| **Debriefs** | [Печать](https://example.org/a_b) |\n\n\\- Найти\n\n1\\. Проверить"

    try:
        sent = await tg.stream_reply(target, chunks())
    finally:
        await app.shutdown()
    assert sent.id == 1
    (params,) = [data for endpoint, data in request.calls if endpoint == "sendRichMessage"]
    assert params["chat_id"] == CHAT_ID and params["message_thread_id"] == 11
    assert params["reply_parameters"]["message_id"] == 45
    assert params["rich_message"]["markdown"] == (
        "## Модели\n\n| Производитель | Маркировка |\n|---|---|\n"
        "| **Debriefs** | [Печать](https://example.org/a_b) |\n\n- Найти\n\n1. Проверить"
    )


async def test_long_final_markdown_replaces_the_preview_without_losing_links_or_tail(target):
    status = target.reply_text.return_value
    status.message_id = 42
    api = target.get_bot.return_value.do_api_request = AsyncMock(return_value=status)
    answer = "а" * 3400 + "[источник](https://example.org/" + "b" * 720 + ")\n\n## Конец"
    async with tg.reply_progress(target) as reply:
        reply.preview(answer)
        async with asyncio.timeout(1):
            while not target.reply_text.await_count:
                await asyncio.sleep(.002)
        assert await reply.finish(answer, markdown=True) is status
    assert len(target.reply_text.await_args.args[0]) == 4096
    assert api.await_args.args == ("editMessageText",)
    payload = api.await_args.kwargs["api_kwargs"]
    assert payload["message_id"] == 42 and payload["rich_message"] == {"markdown": answer}
    assert "text" not in payload and "parse_mode" not in payload
    target.reply_text.assert_awaited_once()


@pytest.mark.parametrize("reject", [True, False])
async def test_oversized_reply_and_legacy_fallback_preserve_every_part(target, reject):
    api = target.get_bot.return_value.do_api_request = AsyncMock()
    if reject:
        api.side_effect = BadRequest("rich messages unavailable")
    answer = ("Текст 🙂 " * 4800) + "\n\nСамый конец."
    async with tg.reply_progress(target) as reply:
        await reply.finish(answer, markdown=True)
    if reject:
        parts = [call.args[0] for call in target.reply_text.await_args_list]
    else:
        parts = [call.kwargs["api_kwargs"]["rich_message"]["markdown"] for call in api.await_args_list]
        target.reply_text.assert_not_awaited()
    assert "".join(parts) == answer
    assert len(parts) == len(reply.sent_ids) > 1
    assert max(map(len, parts)) <= (4096 if reject else 32768)


async def test_rich_retry_rechecks_access_before_sending_more(target):
    async with tg.reply_progress(target) as reply:
        def revoke(*args, **kwargs):
            reply.publish_error = lambda: "Доступ изменился"
            raise RetryAfter(0)

        api = target.get_bot.return_value.do_api_request = AsyncMock(side_effect=revoke)
        await reply.finish("## Данные\n" + "я" * 40000, markdown=True)
    api.assert_awaited_once()
    target.reply_text.assert_awaited_once()
    assert target.reply_text.await_args.args == ("Доступ изменился",)


async def test_slow_stream_shares_one_message_with_status_and_final_text(target):
    sent = target.reply_text.return_value
    updated = asyncio.Event()
    sent.edit_text.side_effect = lambda *a, **kw: updated.set()
    async def chunks():
        async with asyncio.timeout(1):
            while not target.reply_text.await_count:
                await asyncio.sleep(.002)
            yield "начало"
            await updated.wait()
            yield " и конец"

    assert await tg.stream_reply(target, chunks()) is sent
    target.get_bot.return_value.send_chat_action.assert_awaited()
    target.reply_text.assert_awaited_once()
    assert target.reply_text.await_args.args[0].startswith("<i>")
    assert [c.args[0] for c in sent.edit_text.await_args_list] == ["начало", "начало и конец"]


async def test_final_edit_waits_for_inflight_status_and_does_not_repeat_it(target):
    sent = target.reply_text.return_value
    started, release = asyncio.Event(), asyncio.Event()

    async def edit(text, **kwargs):
        if text != "готово":
            started.set()
            await release.wait()

    sent.edit_text.side_effect = edit
    async with asyncio.timeout(1), tg.reply_progress(target) as reply:
        reply.status = "Смотрю задачи…"
        while not target.reply_text.await_count:
            await asyncio.sleep(.002)
        await asyncio.sleep(.025)
        sent.edit_text.assert_not_awaited()
        reply.status = "Сверяю расчёты…"
        await started.wait()
        finish = asyncio.create_task(reply.finish("готово"))
        await asyncio.sleep(.005)
        assert not finish.done()
        release.set()
        await finish
    assert [c.args[0] for c in sent.edit_text.await_args_list] == ["<i>Сверяю расчёты…</i>", "готово"]


async def test_stream_error_keeps_partial_answer(target):
    async def chunks():
        yield "часть"
        raise RuntimeError("offline")

    with pytest.raises(RuntimeError):
        await tg.stream_reply(target, chunks())
    assert target.reply_text.await_args.args[0] == "часть"


async def test_deleted_status_replaced_by_final_answer(target):
    async with tg.reply_progress(target) as reply:
        reply.status = "Считаю…"
        await asyncio.sleep(.05)
        target.reply_text.return_value.edit_text.side_effect = BadRequest("message to edit not found")
        await reply.finish("ответ")
    assert target.reply_text.await_count == 2 and target.reply_text.await_args.args[0] == "ответ"


async def test_cancelled_request_cleans_up_status(target):
    with pytest.raises(asyncio.CancelledError):
        async with tg.reply_progress(target):
            await asyncio.sleep(.05)
            raise asyncio.CancelledError()
    target.reply_text.return_value.delete.assert_awaited_once()


async def test_rate_limit_on_status_carries_over_to_final_send(target, monkeypatch):
    limited = asyncio.Event()
    sent = target.reply_text.return_value
    now = 100
    monkeypatch.setattr(tg, "monotonic", lambda: now)

    async def send(text, **kwargs):
        if not limited.is_set():
            limited.set()
            raise RetryAfter(2)
        return sent

    target.reply_text.side_effect = send
    async with tg.reply_progress(target) as reply:
        await asyncio.wait_for(limited.wait(), timeout=1)
        now += 1
        await reply.stop()
        wait = AsyncMock()
        monkeypatch.setattr(tg.asyncio, "sleep", wait)
        assert await reply.finish("готово") is sent
        wait.assert_awaited_once_with(1)
    assert target.reply_text.await_args.args[0] == "готово"


async def test_final_edit_retries_and_falls_back_to_plain_text(target):
    async with tg.reply_progress(target) as reply:
        sent = target.reply_text.return_value
        sent.edit_text.side_effect = [RetryAfter(0), BadRequest("can't parse entities"), None]
        async with asyncio.timeout(1):
            while not target.reply_text.await_count:
                await asyncio.sleep(.002)
        assert await reply.finish("готово", markdown=True) is sent
        assert sent.edit_text.await_count == 3
        assert sent.edit_text.await_args.kwargs["parse_mode"] is None
        target.reply_text.assert_awaited_once()


@pytest.mark.parametrize("mode", ["edit", "revoked", "rejected"])
async def test_photo_reuses_status_and_rechecks_before_retry(target, mode):
    from steward.helpers.analytics_chart import ChartReport

    report = ChartReport("Итоги", b"png", "Запасной ответ")
    sent = target.reply_text.return_value
    sent.edit_media = AsyncMock()
    target.reply_photo = AsyncMock()
    async with tg.reply_progress(target) as reply:
        async with asyncio.timeout(1):
            while not target.reply_text.await_count:
                await asyncio.sleep(.002)
        if mode == "revoked":
            def revoke(**kwargs):
                reply.publish_error = lambda: "Доступ изменился"
                raise RetryAfter(0)
            sent.edit_media.side_effect = revoke
        if mode == "rejected":
            sent.edit_media.side_effect = BadRequest("can't edit")
            target.reply_photo.side_effect = BadRequest("can't send")
        result = await reply.finish_photo(report)
    sent.edit_media.assert_awaited_once()
    assert sent.edit_media.await_args.kwargs["media"].caption == "Итоги"
    if mode == "edit":
        assert result is sent
        sent.edit_text.assert_not_awaited()
        target.reply_photo.assert_not_awaited()
    elif mode == "revoked":
        target.reply_photo.assert_not_awaited()
        assert sent.edit_text.await_args.args[0] == "Доступ изменился"
    else:
        sent.delete.assert_awaited_once()
        assert target.reply_text.await_args.args[0] == "Запасной ответ"
