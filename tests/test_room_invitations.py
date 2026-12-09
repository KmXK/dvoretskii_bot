import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiohttp.test_utils import TestClient, TestServer
import pytest

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.api.server import create_app
from steward.framework import text
from steward.framework.invitations import RoomInvitations
from steward.metrics import NoopMetricsEngine
from tests.conftest import make_repository


@pytest.mark.parametrize("game", ["poker", "boardgames"])
async def test_game_invites_escape_names_and_share_the_room_lifecycle(game, monkeypatch):
    from steward.poker.room_manager import _manager

    monkeypatch.setattr(_manager, "_on_room_cleanup", None)
    bot = MagicMock(username="demo_bot")
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=7))
    bot.edit_message_text = AsyncMock()
    bot.delete_message = AsyncMock()
    app = create_app(make_repository(), NoopMetricsEngine(), bot)
    async with TestClient(TestServer(app)) as client:
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(42)})
        payload = {"roomId": "r", "chatIds": [-1], "roomName": "<test>", "creatorName": "A&B"}
        path = f"/api/{game}/invite"
        for sent in (1, 0):
            assert await (await client.post(path, json=payload)).json() == {"sent": sent}
        message = bot.send_message.await_args.kwargs
        assert "&lt;test&gt;</b>" in message["text"] and "A&amp;B" in message["text"]
        assert message["parse_mode"] == "HTML"
        assert await (await client.post(path + "/update", json=payload)).json() == {"updated": 1}
        assert "&lt;test&gt;</b>" in bot.edit_message_text.await_args.kwargs["text"]
        for deleted in (1, 0):
            assert await (await client.post(path + "/delete", json=payload)).json() == {"deleted": deleted}
        bot.delete_message.assert_awaited_once_with(chat_id=-1, message_id=7)


async def test_concurrent_retries_keep_one_invite_and_retry_failed_chats(monkeypatch):
    monkeypatch.setattr("steward.framework.invitations.get_webapp_deep_link", lambda _: None)
    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=[RuntimeError(), SimpleNamespace(message_id=1), SimpleNamespace(message_id=2)])
    invites = RoomInvitations(bot, "Join")
    payload = text.bold("test")
    counts = await asyncio.gather(invites.send("r", [1, 2], payload), invites.send("r", [1, 2], payload))
    assert counts == [1, 1]
    bot.edit_message_text = AsyncMock(side_effect=[RuntimeError(), None])
    assert await invites.update("r", payload) == 1
    bot.delete_message = AsyncMock(side_effect=[RuntimeError(), None, None])
    assert await invites.delete("r") == 1
    assert await invites.delete("r") == 1
    assert await invites.delete("r") == 0
