from io import BytesIO
from unittest.mock import AsyncMock

from PIL import Image
from telegram import Message

from steward.features.screenshot import ScreenshotFeature
from steward.helpers.screenshot import ScreenshotContent
from tests.conftest import make_context


def message(**fields):
    return Message.de_json({
        "message_id": 42, "date": 1,
        "chat": {"id": -123, "type": "supergroup", "title": "Чат"},
        "from": {"id": 17, "first_name": "Аня", "is_bot": False},
        **fields,
    }, None)


async def test_rich_reply_renders_table_across_photo_pages():
    rows = [[{"text": "Участник", "is_header": True}, {"text": "Очки", "is_header": True}]]
    rows += [[{"text": f"Игрок {n}"}, {"text": str(n)}] for n in range(30)]
    source = message(
        text="Обновите приложение",
        sender_chat={"id": -321, "type": "channel", "title": "Канал"},
        rich_message={"blocks": [
            {"type": "heading", "size": 1, "text": ["Счёт ", {"type": "bold", "text": "<финал>"}]},
            {"type": "table", "cells": rows},
        ]},
    )
    html = ScreenshotContent().message(source)
    assert "Канал" in html and "<b>&lt;финал&gt;</b>" in html
    assert "<thead>" in html and "Игрок 29" in html
    assert "Обновите приложение" not in html
    ctx = make_context("screenshot")
    ctx.message.reply_to_message = source
    assert await ScreenshotFeature().chat(ctx)
    assert ctx.message.reply_photo.await_count > 1
    for call in ctx.message.reply_photo.await_args_list:
        assert call.kwargs["reply_parameters"].message_id == 42
        with Image.open(BytesIO(call.kwargs["photo"])) as page:
            assert page.format == "PNG"
            assert len(page.getcolors(page.width * page.height)) > 10


async def test_poll_question_options_results_and_media(monkeypatch):
    source = message(poll={
        "id": "p", "type": "quiz", "question": "Где встречаемся?",
        "description": "Выберите место", "total_voter_count": 4,
        "is_closed": False, "is_anonymous": True, "allows_multiple_answers": False,
        "allows_revoting": False, "members_only": False,
        "options": [
            {"persistent_id": "a", "text": "Парк", "voter_count": 3, "media": {"photo": [
                {"file_id": "photo1", "file_unique_id": "u", "width": 100, "height": 100},
            ]}},
            {"persistent_id": "b", "text": "Дом", "voter_count": 1},
        ],
        "correct_option_ids": [0], "explanation": "Секрет",
    })
    buf = BytesIO()
    Image.new("RGB", (100, 100), "magenta").save(buf, "PNG")
    fetch = AsyncMock(return_value=buf.getvalue())
    monkeypatch.setattr("steward.features.screenshot.fetch_tg_file_bytes", fetch)
    ctx = make_context("screenshot")
    ctx.message.reply_to_message = source
    assert await ScreenshotFeature().chat(ctx)
    fetch.assert_awaited_once_with(ctx.bot, "photo1")
    html = ScreenshotContent().message(source)
    for text in ["Где встречаемся?", "Выберите место", "Парк", "Дом", "75%", "Участников: 4"]:
        assert text in html
    assert "Секрет" not in html and "✓" not in html
    page = Image.open(BytesIO(ctx.message.reply_photo.await_args.kwargs["photo"]))
    assert (255, 0, 255) in {color for _, color in page.getcolors(page.width * page.height)}


async def test_screenshot_without_reply():
    ctx = make_context("screenshot")
    assert await ScreenshotFeature().chat(ctx)
    assert "в ответ" in ctx.message.reply_text.await_args.kwargs["text"]
    ctx.message.reply_photo.assert_not_awaited()
