from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
from telegram.error import TelegramError

from steward.alias_game import http as alias
from steward.crocodile import http as crocodile
from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.mafia import http as mafia
from steward.party.rooms import IDLE
from steward.spy import http as spy


@pytest.mark.parametrize("game", ["spy", "mafia", "alias"])
def test_idle_is_measured_for_the_whole_room(game):
    lobby = {"spy": spy.Lobby, "mafia": mafia.Rooms, "alias": alias.Lobby}[game]()

    def request(uid, now, body=None):
        if game == "alias":
            return lobby.request(uid, "A", body, {}, now)
        result = lobby.request(uid, "A", body, now)
        return result["room"] if game == "spy" else result

    assert IDLE == 43200
    code = request(1, 0, dict(action="create", private=True, count=1))["code"]
    request(2, 1, dict(action="join", code=code))
    assert request(2, IDLE - 1)["code"] == code
    assert request(1, IDLE * 2 - 2)["code"] == code
    assert request(2, IDLE * 3 - 2) is None
    assert request(1, IDLE * 3) is None
    assert not lobby.rooms


@pytest.mark.parametrize("game,register", [("spy", spy.register_routes), ("mafia", mafia.register_routes),
                                          ("alias", alias.register_routes), ("crocodile", crocodile.register_routes)])
async def test_invite_is_a_private_lobby_snapshot(game, register, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot")
    monkeypatch.setenv("DOMAIN", "localhost")
    monkeypatch.setenv("WEB_APP_SHORT_NAME", "test_app")
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = SimpleNamespace(db=SimpleNamespace(users=[], alias_packs={}))
    metrics = app["metrics"] = Mock()
    photo = SimpleNamespace(message_id=7, photo=[SimpleNamespace(file_id="file")])
    prepared = SimpleNamespace(id="prepared")
    bot = app["bot"] = SimpleNamespace(
        username="test_bot", send_photo=AsyncMock(return_value=photo), delete_message=AsyncMock(),
        save_prepared_inline_message=AsyncMock(return_value=prepared),
    )
    register(app)
    path = "/api/" + game

    def headers(uid, code=""):
        return {"Cookie": f"{SESSION_COOKIE}={make_session_token(uid)}", "X-Room-Code": code}

    async with TestClient(TestServer(app)) as client:
        invite = path + "/invite"
        assert (await client.post(invite)).status == 401
        result = await client.post(path, headers=headers(1), json=dict(action="create", private=True, count=1))
        data = await result.json()
        code = data["room"]["code"]
        link = f"https://t.me/test_bot/test_app?startapp={game}_{code}"
        assert data["invite"] == link
        assert (await client.get(path, headers=headers(1))).status == 200
        assert (await client.post(invite, headers=headers(2, code))).status == 409
        assert (await client.post(invite, headers=headers(1, "stale"))).status == 409
        bot.send_photo.assert_not_awaited()
        metrics.inc.assert_called_once_with("party_events_total", {"game": game, "event": "create"})

        join = await client.post(path, headers=headers(2), json=dict(action="join", code=code))
        assert join.status == 200
        picture = await client.get(invite, headers=headers(2, code))
        assert picture.headers["Cache-Control"] == "no-store"
        assert picture.content_type == "image/png"
        png = await picture.read()
        with Image.open(BytesIO(png)) as image:
            assert image.size == (1200, 600)
            image.verify()
        bot.send_photo.assert_not_awaited()

        result = await client.post(invite, headers=headers(2, code), json={"action": "leave", "url": "invalid"})
        assert await result.json() == {"prepared_message_id": "prepared"}
        bot.send_photo.assert_awaited_once_with(chat_id=2, photo=png, disable_notification=True)
        bot.delete_message.assert_awaited_once_with(chat_id=2, message_id=7)
        uid, message = bot.save_prepared_inline_message.await_args.args
        assert uid == 2 and message.photo_file_id == "file" and code in message.caption
        button = message.reply_markup.inline_keyboard[0][0]
        assert button.text == "Войти в комнату" and button.url == link
        metrics.inc.assert_called_with("party_events_total", {"game": game, "event": "invite_ready"})
        bot.send_photo.side_effect = TelegramError("unavailable")
        assert (await client.post(invite, headers=headers(2, code))).status == 502
        metrics.inc.assert_called_with("party_events_total", {"game": game, "event": "invite_error"})

        # A previous lobby invitation cannot be regenerated after the deal.
        if game == "spy":
            await client.post(path, headers=headers(3), json=dict(action="join", code=code))
            cmd = dict(code=code, stage=data["room"]["stage"], action="start")
            assert (await client.post(path, headers=headers(1), json=cmd)).status == 200
            assert (await client.post(invite, headers=headers(2, code))).status == 409
            metrics.inc.assert_called_with("party_events_total", {"game": game, "event": "start"})
