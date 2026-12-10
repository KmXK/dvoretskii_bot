from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.context import CallbackBotContext
from steward.data.models.chat import Chat
from steward.data.models.user import User
from steward.features.registry import CAPABILITY_LABELS
from steward.features.settings import SettingsFeature
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, make_context, make_repository
from tests.telegram_markup import visible_text


@pytest.mark.parametrize("admin", [False, True])
async def test_functions_button_opens_overview_and_each_category(admin):
    repo = make_repository()
    name = "Чат <QA> & друзья_бота"
    repo.db.chats.append(Chat(CHAT_ID, name))
    repo.db.users.append(User(DEFAULT_USER_ID, chat_ids=[CHAT_ID]))
    if admin:
        repo.chat_settings_for(CHAT_ID).chat_admins.add(DEFAULT_USER_ID)

    feature = SettingsFeature()
    feature.repository = repo
    chat = make_context("settings", repo=repo)
    chat.update.effective_chat.type = "supergroup"
    chat.update.effective_chat.title = name
    assert await feature.chat(chat)
    root = chat.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
    functions = next(button for row in root for button in row if button.text == "📦 Функции")

    query = MagicMock()
    query.message = chat.message
    query.from_user = chat.message.from_user
    query.edit_message_text = AsyncMock()
    chat.update.message = None
    chat.update.callback_query = query
    callback = CallbackBotContext(repo, chat.bot, chat.client, chat.update, chat.tg_context, chat.metrics, query)

    async def click(button):
        query.data = button.callback_data
        query.edit_message_text.reset_mock()
        assert await feature.callback(callback)
        query.edit_message_text.assert_awaited_once()
        edit = query.edit_message_text.await_args.kwargs
        visible = visible_text(edit["text"], edit["parse_mode"])
        assert name in visible
        return visible, edit["reply_markup"].inline_keyboard

    overview, rows = await click(functions)
    assert "/voice_to_video" in overview
    for category, label in CAPABILITY_LABELS.items():
        toggle, details = next(row for row in rows if row[0].text.endswith(" " + label))
        assert (toggle.callback_data == "settings:noop") == (not admin)
        listing, buttons = await click(details)
        assert f"📦 {label}" in listing
        if category == "transcribe":
            assert "/voice_to_video" in listing
        back = next(button for row in buttons for button in row if button.text == "⏎ Назад")
        assert (await click(back))[0] == overview
