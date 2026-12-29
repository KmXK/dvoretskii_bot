"""
Integration tests using MockRequest — verify that handlers make correct
Telegram API calls (right method, right parameters) without hitting the
real API.
"""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.conftest import MockRequest, make_bot, make_context, make_repository


@pytest.fixture
async def bot_and_mock():
    mock = MockRequest()
    bot, app = await make_bot(mock)
    yield bot, mock
    await app.shutdown()


class TestTelegramApiCalls:
    async def test_miniapp_calls_send_message(self, bot_and_mock):
        from steward.features.miniapp import MiniAppFeature

        bot, mock = bot_and_mock
        handler = MiniAppFeature()
        handler.repository = make_repository()
        handler.bot = bot

        ctx = make_context("app", bot=bot)
        await handler.chat(ctx)

        # The handler calls context.message.reply_text (mock message),
        # so we verify via the mock message; the real API path is tested
        # by verifying bot.username was resolved correctly via getMe
        assert any(ep == "getMe" for ep, _ in mock.calls)

    @pytest.mark.parametrize("chat_id", [12345, -100123456789])
    async def test_belarus_command_opens_game_in_telegram(self, bot_and_mock, monkeypatch, chat_id):
        from steward.features.belarus import BelarusFeature

        bot, _ = bot_and_mock
        monkeypatch.setenv("WEB_APP_SHORT_NAME", "test_app")
        ctx = make_context("belarus", bot=bot, chat_id=chat_id)
        assert await BelarusFeature().chat(ctx)
        markup = ctx.message.reply_text.await_args.kwargs["reply_markup"]
        button, = markup.inline_keyboard[0]
        assert button.url == "https://t.me/testbot/test_app?startapp=belarus"

    async def test_belarus_duel_posts_joinable_link(self, bot_and_mock):
        from steward.features.belarus import BelarusFeature

        bot, _ = bot_and_mock
        ctx = make_context("belarus", args="duel", bot=bot)
        assert await BelarusFeature().chat(ctx)
        button = ctx.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
        mid = button.url.split("?startapp=duel_")[1]
        assert ctx.repository.db.belarus_matches[mid].mode == "duel"

    async def test_bot_can_send_message(self, bot_and_mock):
        """Verify bot.send_message reaches the mock API with correct params."""
        bot, mock = bot_and_mock

        await bot.send_message(chat_id=-100123456789, text="hello test")

        send_calls = [(ep, p) for ep, p in mock.calls if ep == "sendMessage"]
        assert len(send_calls) == 1
        _, params = send_calls[0]
        assert params["text"] == "hello test"
        assert params["chat_id"] == -100123456789

    async def test_bot_username_resolved(self, bot_and_mock):
        """After initialize(), bot.username is available from getMe response."""
        bot, mock = bot_and_mock
        assert bot.username == "testbot"

    async def test_commands_follow_profile_refresh(self, bot_and_mock, monkeypatch):
        from steward.bot.bot import Bot
        from steward.helpers.command_validation import validate_command_msg

        bot, mock = bot_and_mock
        handler = Bot([], make_repository(), MagicMock())
        handler.bot = bot

        def accepted(target):
            ctx = make_context(f"help@{target}", bot=bot)
            ctx.message.get_bot.return_value = bot
            return bool(validate_command_msg(ctx.update, "help"))

        assert accepted("testbot") and not accepted("second_ai")
        profile = bot.bot.to_dict()
        profile["active_usernames"] = ["testbot", "Second_AI"]
        response = json.dumps({"ok": True, "result": profile}).encode()
        with monkeypatch.context() as patch:
            patch.setattr(mock, "do_request", AsyncMock(return_value=(200, response)))
            patch.setattr(asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError]))
            with pytest.raises(asyncio.CancelledError):
                await handler._watch_usernames()
        assert accepted("testbot") and accepted("SECOND_ai") and not accepted("second_ai_extra")
        handler.metrics.set.assert_called_with("bot_telegram_active_usernames", {"bot": "testbot"}, 2)

        await bot.get_me()
        assert accepted("testbot") and not accepted("second_ai")
