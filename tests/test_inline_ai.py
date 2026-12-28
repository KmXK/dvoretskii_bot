import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import InlineQueryResultArticle, InlineQueryResultCachedPhoto
from telegram.error import BadRequest

import steward.bot.inline_ai as inline_ai
import steward.bot.inline_download as inline_download
from steward.bot.bot import Bot
from steward.features._special import ai_router
from steward.features.download.video_cache import CachedMedia
from steward.helpers.ai import Model


@pytest.fixture(autouse=True)
def isolate_inline_questions(monkeypatch):
    monkeypatch.setattr(inline_ai, "_pending", {})
    monkeypatch.setattr(ai_router, "check_limit", MagicMock(return_value=True))


def _query(value: str, user_id: int = 42):
    query = MagicMock()
    query.query = value
    query.offset = ""
    query.from_user.id = user_id
    query.from_user.username = "asker"
    query.from_user.first_name = "Asker"
    query.answer = AsyncMock(return_value=True)
    return query


def _chosen(result, user_id: int = 42, inline_message_id: str = "inline-message-42"):
    chosen = MagicMock()
    chosen.result_id = result.id
    chosen.from_user.id = user_id
    chosen.inline_message_id = inline_message_id
    return chosen


def _callback(result, user_id: int = 42, inline_message_id: str = "inline-message-42"):
    callback = MagicMock()
    callback.data = result.reply_markup.inline_keyboard[0][0].callback_data
    callback.inline_message_id = inline_message_id
    callback.from_user.id = user_id
    callback.answer = AsyncMock()
    return callback


def _bot():
    bot = Bot.__new__(Bot)
    bot.bot = MagicMock()
    bot.bot.edit_message_text = AsyncMock(return_value=True)
    bot.repository = MagicMock()
    bot.metrics = MagicMock()
    return bot


async def test_inline_question_waits_for_selection_and_edits_published_message(monkeypatch):
    ask = AsyncMock(return_value="A useful answer")
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    query = _query("What is a black hole?")

    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())

    query.answer.assert_awaited_once()
    results = query.answer.await_args.args[0]
    assert len(results) == 1
    result = results[0]
    assert isinstance(result, InlineQueryResultArticle)
    assert result.input_message_content.message_text.startswith("💬 What is a black hole?")
    assert result.reply_markup.inline_keyboard[0][0].callback_data == result.id
    assert query.answer.await_args.kwargs == {"cache_time": 0, "is_personal": True}
    ask.assert_not_awaited()

    chosen = _chosen(result)
    await bot._chosen_inline_result(SimpleNamespace(chosen_inline_result=chosen), MagicMock())

    ask.assert_awaited_once()
    assert ask.await_args.args[:3] == (
        42,
        Model.SMART,
        [("user", "What is a black hole?")],
    )
    assert ask.await_args.kwargs["prefer_gpt"] is True
    bot.bot.edit_message_text.assert_awaited_once()
    edit = bot.bot.edit_message_text.await_args.kwargs
    assert edit["inline_message_id"] == "inline-message-42"
    assert "What is a black hole?" in edit["text"]
    assert "A useful answer" in edit["text"]


async def test_inline_table_keeps_the_question_literal_and_full_answer(monkeypatch):
    answer = "| A | B |\n|---|---|\n| 1 | 2 |\n\n" + "слово " * 800 + "конец"
    monkeypatch.setattr(inline_ai, "make_text_query", AsyncMock(return_value=answer))
    bot = _bot()
    bot.bot.do_api_request = AsyncMock(return_value=True)
    query = _query("A < B?")
    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())
    result = query.answer.await_args.args[0][0]
    await bot._chosen_inline_result(SimpleNamespace(chosen_inline_result=_chosen(result)), MagicMock())
    bot.bot.do_api_request.assert_awaited_once_with("editMessageText", api_kwargs={
        "inline_message_id": "inline-message-42",
        "rich_message": {"markdown": "<p><b>A &lt; B?</b></p>\n\n" + answer},
    })
    bot.bot.edit_message_text.assert_not_awaited()


async def test_inline_rich_rejection_pages_the_complete_answer_without_another_query(monkeypatch):
    answer = "а" * 5000 + "конец"
    ask = AsyncMock(return_value=answer)
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    bot.bot.do_api_request = AsyncMock(side_effect=BadRequest("unsupported"))
    query = _query("Расскажи")
    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())
    result = query.answer.await_args.args[0][0]
    await bot._chosen_inline_result(SimpleNamespace(chosen_inline_result=_chosen(result)), MagicMock())
    first = bot.bot.edit_message_text.await_args.kwargs
    callback = _callback(result)
    callback.data = first["reply_markup"].inline_keyboard[0][0].callback_data
    await bot._callback(SimpleNamespace(callback_query=callback), MagicMock())
    second = bot.bot.edit_message_text.await_args.kwargs
    assert "".join(page["text"].partition("\n\n")[2] for page in [first, second]) == answer
    ask.assert_awaited_once()


async def test_inline_answer_button_checks_owner_and_deduplicates_chosen_race(monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()

    async def answer(*_args, **_kwargs):
        started.set()
        await release.wait()
        return "One answer"

    ask = AsyncMock(side_effect=answer)
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    query = _query("What is a neutron star?")
    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())
    result = query.answer.await_args.args[0][0]

    callback = _callback(result, user_id=99)
    await bot._callback(SimpleNamespace(callback_query=callback), MagicMock())
    callback.answer.assert_awaited_once()
    assert "только автор" in callback.answer.await_args.args[0]
    ask.assert_not_awaited()

    callback = _callback(result)
    callback_task = asyncio.create_task(
        bot._callback(SimpleNamespace(callback_query=callback), MagicMock())
    )
    await asyncio.wait_for(started.wait(), timeout=1)

    chosen_task = asyncio.create_task(
        bot._chosen_inline_result(
            SimpleNamespace(chosen_inline_result=_chosen(result)), MagicMock()
        )
    )
    await chosen_task
    callback.answer.assert_awaited_once()

    release.set()
    await callback_task

    ask.assert_awaited_once()
    bot.bot.edit_message_text.assert_awaited_once()


async def test_empty_inline_query_returns_no_results(monkeypatch):
    ask = AsyncMock()
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    query = _query("   ")

    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())

    query.answer.assert_awaited_once_with([], cache_time=0, is_personal=True)
    ask.assert_not_awaited()


async def test_inline_provider_failure_replaces_waiting_text(monkeypatch):
    ask = AsyncMock(side_effect=RuntimeError("provider unavailable"))
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    query = _query("How does an eclipse work?")
    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())
    result = query.answer.await_args.args[0][0]

    await bot._chosen_inline_result(
        SimpleNamespace(chosen_inline_result=_chosen(result)), MagicMock()
    )

    ask.assert_awaited_once()
    bot.bot.edit_message_text.assert_awaited_once()
    assert "Не удалось получить ответ" in bot.bot.edit_message_text.await_args.kwargs["text"]
    assert result.id not in inline_ai._pending


async def test_supported_inline_media_links_keep_download_handler(monkeypatch):
    get_medias = AsyncMock(return_value=[CachedMedia(file_id="photo-file", kind="photo")])
    monkeypatch.setattr(inline_download, "_get_medias", get_medias)
    ask = AsyncMock()
    monkeypatch.setattr(inline_ai, "make_text_query", ask)
    bot = _bot()
    query = _query("https://www.threads.com/@author/post/Fast123")

    await bot._inline_query(SimpleNamespace(inline_query=query), MagicMock())

    result = query.answer.await_args.args[0][0]
    assert isinstance(result, InlineQueryResultCachedPhoto)
    assert result.photo_file_id == "photo-file"
    ask.assert_not_awaited()
