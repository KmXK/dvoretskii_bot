import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.alias_game.game import GameError, Room, pack_from
from steward.alias_game.http import Lobby, register_routes
from steward.alias_game.packs import PACKS
from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.data.models.db import Database, parse_from_dict, serialize_to_dict
from steward.data.models.user import User


def test_decks_are_distinct():
    assert len(PACKS) == 6
    words = [w.lower().replace("ё", "е") for p in PACKS.values() for w in p["words"]]
    assert len(set(words)) == len(words) == 600
    for p in PACKS.values():
        assert len(pack_from(p)["words"]) == 100


def play(room, seat, action, now=0, **extra):
    room.tick(now)
    room.play(seat, dict(action=action, stage=room.stage, **extra), {}, now)


def table(n=4):
    r = Room("ABCDEF", "warmup")
    for i in range(n):
        r.add(str(i), 0)
    return r


def test_timed_play_last_word_race_and_equal_turns():
    r = table(5)
    play(r, 1, "start")
    assert r.queue == [1, 2, 3, 4, 5, 2]
    for i, seat in enumerate(r.queue):
        t = i * 70
        assert r.phase == "ready" and "word" not in r.view(seat, t)
        play(r, seat, "begin", t)
        view = r.view(seat, t)
        assert view["remaining"] == 60 and view["word"]
        other = seat % 5 + 1
        assert "word" not in r.view(other, t)
        with pytest.raises(GameError):
            play(r, other, "hit", t + 1)
        play(r, seat, "hit", t + 2)
        with pytest.raises(GameError):
            r.play(seat, dict(action="hit", stage=view["stage"]), {}, t + 2)
        play(r, seat, "skip", t + 59.9)
        word = r.word
        with pytest.raises(GameError):
            play(r, seat, "hit", t + 60)
        assert r.phase == "last" and r.view(seat, t + 61)["word"] == word
        assert "word" not in r.view(other, t + 61)
        with pytest.raises(GameError):
            play(r, other, "award", t + 62, team=1)
        play(r, seat, "award", t + 63, team=1 if i == 0 else -1)
        assert r.result["word"] == word and r.result["hits"] == r.result["skips"] == 1
        with pytest.raises(GameError):
            play(r, seat, "award", t + 64, team=1)
        if i < 5:
            play(r, 1, "next", t + 65)
    assert r.phase == "end" and r.scores == [3, 4]
    play(r, 1, "reset", 500)
    assert r.phase == "lobby" and len(r.players) == 5


def test_rights_guests_and_teams():
    r = table(2)
    for action in ("start", "teams", "pick", "rename"):
        with pytest.raises(GameError):
            play(r, 2, action, count=3, id=1, name="А")
    play(r, 1, "teams", count=3)
    for guest in ("а", "б", "в", "г"):
        play(r, 2, "add", name=guest)
    play(r, 2, "move", id=3, team=0)
    with pytest.raises(GameError):
        play(r, 1, "start")
    play(r, 2, "move", id=3, team=2)
    play(r, 1, "start")
    assert r.queue == [1, 2, 3, 4, 5, 6]
    r.leave(1)
    assert r.host == 2 and r.device == 2
    play(r, 2, "begin")
    play(r, 2, "award", 60, team=2)
    assert r.scores == [0, 0, 1]


def test_disconnect_recovery_and_expiry():
    lobby = Lobby()
    r = lobby.request(11, "А", dict(action="create"), {}, 0)
    code = r["code"]
    for i in range(3):
        lobby.request(i, str(i), dict(action="join", code=code), {}, 0)
    room = lobby.rooms[code]
    play(room, 1, "start")
    play(room, 1, "begin")
    with pytest.raises(GameError):
        play(room, 2, "claim", 3)
    assert lobby.request(0, "", None, {}, 21)["claim"]
    play(room, 2, "claim", 21)
    play(room, 2, "take", 21)
    assert "word" not in lobby.request(11, "", None, {}, 22)
    assert lobby.request(0, "", None, {}, 22)["remaining"] == 38
    assert lobby.request(0, "", None, {}, 4000) is None
    assert not lobby.members and not lobby.rooms


async def test_private_packs_persistence_and_invitation(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-alias")
    monkeypatch.setenv("DOMAIN", "localhost")
    app = web.Application(middlewares=[auth_middleware])
    repo = SimpleNamespace(db=Database(users=[User(1, first_name="Аня")]), save=AsyncMock())
    app["repository"] = repo
    app["bot"] = SimpleNamespace(username="test_bot")
    register_routes(app)
    async with TestClient(TestServer(app)) as client:
        async def send(n, path="", body=None, status=200):
            headers = {"Cookie": f"{SESSION_COOKIE}={make_session_token(n)}"} if n else {}
            resp = await client.request("GET" if body is None else "POST", "/api/alias" + path,
                                        headers=headers, json=body)
            assert resp.status == status
            return await resp.json()

        await send(0, "/packs", status=401)
        payload = dict(action="save", title="Мои", words=["первое", "второе", "третье", "четвёртое", "пятое"])
        for bad in ([], 2, [None] * 5, ["ёж", "ЕЖ", "три", "четыре", "пять"]):
            await send(1, "/packs", {**payload, "words": bad}, 409)
        saved = await send(1, "/packs", payload)
        key = next(iter(saved["library"]))
        repo.save.assert_awaited_once()
        repo.db = parse_from_dict(json.loads(json.dumps(serialize_to_dict(repo.db), default=list)))
        assert (await send(1, "/packs"))["library"] == saved["library"]
        assert not (await send(2, "/packs"))["library"]
        await send(2, "/packs", dict(action="delete", id=key), 409)
        data = await send(2, body=dict(action="create"))
        code = data["room"]["code"]
        assert data["invite"].endswith("alias_" + code)
        joined = await send(1, body=dict(action="join", code=code))
        offer = dict(action="offer", code=code, stage=joined["room"]["stage"], id=key)
        await send(2, body=offer, status=409)
        await send(1, body=offer)
        host = (await send(2))["room"]
        assert "первое" not in str(host) and host["offers"]["offer-2"]["author"] == "Аня"
        await send(2, body=dict(action="pick", id="offer-2", code=code, stage=host["stage"]))
        await send(1, body=dict(action="leave", code=code))
        assert (await send(2))["room"]["pack"] == "warmup"
        await send(1, "/packs", dict(action="delete", id=key))
        assert not (await send(1, "/packs"))["library"]


def test_host_can_free_offline_device_and_guest_seats_in_lobby():
    lobby = Lobby()
    code = lobby.request(11, "А", dict(action="create"), {}, 0)["code"]
    view = lobby.request(22, "Б", dict(action="join", code=code), {}, 1)
    view = lobby.request(22, "", dict(action="add", name="Гость", code=code, stage=view["stage"]), {}, 1)
    dismiss = dict(action="dismiss", code=code, stage=view["stage"], id=2)
    with pytest.raises(GameError):
        lobby.request(11, "", dismiss, {}, 5)
    assert len(lobby.request(11, "", dismiss, {}, 15)["players"]) == 1
    assert lobby.request(22, "", None, {}, 16) is None
