from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from telegram import Message

from steward.features.screenshot import ScreenshotFeature
from steward.helpers.screenshot import ScreenshotContent
from tests.conftest import CHAT_ID, make_context


def message(**fields):
    return Message.de_json({
        "message_id": 42, "date": 1,
        "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Чат"},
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
    ctx.message.reply_media_group = AsyncMock()
    assert await ScreenshotFeature().chat(ctx)
    ctx.message.reply_photo.assert_not_awaited()
    ctx.message.reply_media_group.assert_awaited_once()
    call = ctx.message.reply_media_group.await_args
    assert call.kwargs["reply_parameters"].message_id == 42
    assert len(call.args[0]) > 1
    for photo in call.args[0]:
        with Image.open(BytesIO(photo.media.input_file_content)) as page:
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


async def test_screenshot_of_current_photo_strips_command_and_escapes_caption(monkeypatch):
    ctx = make_context("screenshot")
    photo = message(
        caption="/screenshot Карта <зала>", has_protected_content=True,
        photo=[dict(file_id="photo", file_unique_id="id", width=300, height=200)],
    )
    photo.set_bot(ctx.bot)
    ctx.update.message = ctx.update.effective_message = ctx.message = photo
    fetch = AsyncMock(return_value=b"preview")
    monkeypatch.setattr("steward.features.screenshot.fetch_tg_file_bytes", fetch)

    def render(body, previews):
        assert "/screenshot" not in body and "Карта &lt;зала&gt;" in body
        assert previews == {"preview:0": b"preview"}
        return [b"rendered"]

    monkeypatch.setattr("steward.features.screenshot.render_screenshot", render)
    ctx.bot.send_photo = AsyncMock()
    assert await ScreenshotFeature().chat(ctx)
    assert ctx.bot.send_photo.await_args.kwargs["photo"] == b"rendered"
    assert ctx.bot.send_photo.await_args.kwargs["protect_content"] is True


@pytest.mark.parametrize(("count", "group_sizes"), [(1, []), (2, [2]), (11, [9, 2])])
async def test_slideshow_replies_with_original_photos(count, group_sizes):
    slides = [
        {"type": "photo", "has_spoiler": i == 0, "photo": [
            {"file_id": f"full-{i}", "width": 900, "height": 600},
            {"file_id": f"thumb-{i}", "width": 90, "height": 60},
        ]}
        for i in range(count)
    ]
    source = message(has_protected_content=True, rich_message={"blocks": [
        {"type": "slideshow", "blocks": slides},
        {"type": "paragraph", "text": "Подпись"},
        {"type": "audio", "audio": {"file_id": "music"}},
    ]})
    ctx = make_context("screenshot")
    ctx.message.reply_to_message = source
    ctx.message.reply_media_group = AsyncMock()
    assert await ScreenshotFeature().chat(ctx)
    calls = ctx.message.reply_media_group.await_args_list
    assert [len(call.args[0]) for call in calls] == group_sizes
    if group_sizes:
        photos = [photo for call in calls for photo in call.args[0]]
        assert [photo.media for photo in photos] == [f"full-{i}" for i in range(count)]
        assert photos[0].has_spoiler
        ctx.message.reply_photo.assert_not_awaited()
    else:
        ctx.message.reply_photo.assert_awaited_once()
        calls = ctx.message.reply_photo.await_args_list
        assert calls[0].args == ("full-0",)
        assert calls[0].kwargs["has_spoiler"]
    for call in calls:
        assert call.kwargs["reply_parameters"].message_id == source.message_id
        assert call.kwargs["protect_content"] is True
    ctx.bot.get_file.assert_not_called()


async def test_long_screenshot_keeps_page_order_across_albums(monkeypatch):
    pages = [str(i).encode() for i in range(11)]
    monkeypatch.setattr("steward.features.screenshot.render_screenshot", lambda *_: pages)
    ctx = make_context("screenshot")
    ctx.message.reply_to_message = message(text="Текст", has_protected_content=True)
    ctx.message.reply_media_group = AsyncMock()

    assert await ScreenshotFeature().chat(ctx)
    ctx.message.reply_photo.assert_not_awaited()
    calls = ctx.message.reply_media_group.await_args_list
    assert [len(call.args[0]) for call in calls] == [9, 2]
    assert [photo.media.input_file_content for call in calls for photo in call.args[0]] == pages
    for call in calls:
        assert call.kwargs["protect_content"] is True
        assert call.kwargs["reply_parameters"].message_id == 42
