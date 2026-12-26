import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.data.models.user import User
from steward.spy import game
from steward.spy.game import GameError, Room
from steward.spy.http import Lobby, register_routes


def start(size=5, count=1):
    room = Room("ABCDEF", 1, False, count)
    for i in range(size):
        room.add(f"Игрок {i+1}", 0)
    room.play(1, "start", {}, 1)
    return room


def confirm_roles(room):
    assert room.phase == "deal"
    for seat in sorted(room.active):
        room.play(seat, "ready", {}, 2)
    assert room.phase == "talk"


def request_vote(room):
    assert room.phase == "talk"
    for seat in sorted(room.active)[:len(room.active) // 2 + 1]:
        room.play(seat, "ready", {}, 3)


def ballot(room, votes):
    request_vote(room)
    assert room.phase == "vote"
    for voter, target in votes.items():
        room.play(voter, "vote", {"target": target}, 2)


@pytest.mark.parametrize("size", [3, 5, 12])
@pytest.mark.parametrize("random", [True, False])
def test_everyone_can_be_a_spy_until_last_survivor(size, random, monkeypatch):
    monkeypatch.setattr(game.rng, "randint", lambda lo, hi: hi)
    room = start(size, 0 if random else size)
    assert len(room.spies) == size
    assert room.view(1, 1)["count"] == (0 if random else size)
    for seat in range(1, size + 1):
        assert room.view(seat, 1)["spy"] is True
        assert room.view(seat, 1)["location"] is None
        room.play(seat, "ready", {}, 2)
    for n in range(size, 2, -1):
        assert len(room.active) == n and room.phase == "talk"
        assert all(p["spy"] is None for p in room.view(1, 2)["roster"])
        ballot(room, {s: n if s != n else 1 for s in room.voters})
    assert room.phase == "talk" and room.active == {1, 2}
    assert room.voters == set(range(3, size + 1))
    request_vote(room)
    with pytest.raises(GameError):
        room.play(1, "vote", {"target": 2}, 3)
    for s in range(3, size + 1):
        room.play(s, "vote", {"target": 2}, 3)
    assert room.winner == "spies" and room.active == {1}
    assert len(room.events) == size - 1
    assert all(p["spy"] for p in room.view(3, 4)["roster"])
    assert room.view(3, 4)["location"] == room.location


def test_locals_win_when_last_spy_leaves_and_host_can_reset():
    room = start(count=2)
    room.spies = {4, 5}
    confirm_roles(room)
    room.play(1, "chat", {"text": "Вопрос?"}, 48)
    ballot(room, {1: 5, 2: 5, 3: 5, 4: 5, 5: 1})
    assert room.phase == "talk"
    with pytest.raises(GameError):
        room.play(5, "chat", {"text": "Подсказка"}, 49)
    room.leave(4)
    assert room.winner == "locals" and room.active == {1, 2, 3}
    with pytest.raises(GameError):
        room.play(2, "reset", {}, 51)
    room.play(1, "reset", {}, 52)
    assert room.phase == "lobby" and 4 not in room.players
    assert not (room.messages or room.events or room.spies or room.location)


def test_tie_runoff_and_secret_votes():
    room = start(4, 2)
    confirm_roles(room)
    request_vote(room)
    room.play(1, "vote", {"target": 2}, 48)
    assert room.view(2, 49)["vote"] is None
    for voter, target in [(1, 3), (2, 2), (3, 77), (4, True)]:
        with pytest.raises(GameError):
            room.play(voter, "vote", {"target": target}, 49)
    for voter, target in [(2, 1), (3, 1), (4, 2)]:
        room.play(voter, "vote", {"target": target}, 50)
    assert room.runoff == {1, 2} and not room.votes
    with pytest.raises(GameError):
        room.play(1, "vote", {"target": 3}, 51)
    for voter, target in [(1, 2), (2, 1), (3, 1), (4, 2)]:
        room.play(voter, "vote", {"target": target}, 51)
    assert len(room.active) == 3 and {3, 4} <= room.active
    assert "Жребий" in room.events[-1]


def test_final_without_jury_still_waits_for_both_players():
    room = start(3, 3)
    confirm_roles(room)
    ballot(room, {1: 3, 2: 3, 3: 1})
    room.leave(3)
    assert not room.voters
    room.play(1, "ready", {}, 50)
    assert room.phase == "talk"
    room.play(2, "ready", {}, 100)
    assert room.phase == "end" and len(room.active) == 1


def test_manual_vote_waits_for_majority_and_all_ballots():
    room = start(4, 4)
    for seat in (1, 2, 3):
        room.play(seat, "ready", {}, 10000)
    assert room.phase == "deal"
    room.play(4, "ready", {}, 20000)
    assert room.phase == "talk"
    for seat in (2, 3):
        room.play(seat, "ready", {}, 30000)
    room.play(2, "unready", {}, 40000)
    room.play(4, "ready", {}, 50000)
    assert room.phase == "talk" and room.ready == {3, 4}
    room.play(2, "ready", {}, 60000)
    assert room.phase == "vote"
    for seat in (1, 2, 3):
        room.play(seat, "vote", {"target": 4}, 70000)
    assert room.phase == "vote" and len(room.active) == 4
    room.play(4, "vote", {"target": 1}, 80000)
    assert room.phase == "talk" and room.active == {1, 2, 3}
    assert not room.ready and not room.votes


def test_disconnect_rejoin_host_transfer_and_expiry():
    games = Lobby()
    r = games.request(41, "А", dict(action="create", private=True, count=0), 1)["room"]
    games.request(42, "Б", dict(action="join", code=r["code"]), 20)
    assert games.request(41, "", None, 45)["room"]["me"] == r["me"]
    assert games.request(42, "", None, 100)["room"]["host"] == 1
    assert games.request(42, "", None, 140)["room"]["claim"]
    cmd = dict(code=r["code"], stage=r["stage"])
    assert games.request(42, "", dict(**cmd, action="claim"), 141)["room"]["host"] == 2
    assert games.request(41, "", None, 142)["room"]["me"] == 1
    with pytest.raises(GameError):
        games.request(42, "", dict(**cmd, action="dismiss", target=1), 143)
    games.request(43, "", None, 143 + 43200)
    assert not games.rooms and not games.members


async def test_http_room_privacy_permissions_and_hidden_count(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "spy-tests")
    monkeypatch.setenv("DOMAIN", "localhost")
    monkeypatch.setattr(game.rng, "randint", lambda lo, hi: 1)
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = SimpleNamespace(db=SimpleNamespace(users=[User(1001, first_name="Аня")]))
    app["bot"] = SimpleNamespace(username="test_bot")
    register_routes(app)
    async with TestClient(TestServer(app)) as client:
        async def send(n, body=None, status=200):
            headers = {"Cookie": f"{SESSION_COOKIE}={make_session_token(1000 + n)}"} if n else {}
            resp = await client.request("GET" if body is None else "POST", "/api/spy", headers=headers, json=body)
            assert resp.status == status
            return await resp.json()

        await send(0, status=401)
        create = dict(action="create", count=0, private=True)
        for count in [-1, 13, True, 2.5]:
            await send(1, {**create, "count": count}, 409)
        created = await send(1, create)
        assert {"minutes", "remaining", "deadline"}.isdisjoint(created["room"])
        code = created["room"]["code"]
        assert created["room"]["owner"] == "Аня" and created["invite"].endswith("spy_" + code)
        assert code not in json.dumps(await send(2))
        await send(2, dict(action="join", code="ZZ"), 409)
        start_cmd = dict(action="start", code=code, stage=0)
        await send(1, start_cmd, 409)
        for n in [2, 3]:
            await send(n, dict(action="join", code=code.lower()))
        await send(2, start_cmd, 409)
        await send(2, {**start_cmd, "action": "settings", "count": 2}, 409)
        await send(1, start_cmd)
        await send(1, {**start_cmd, "action": "ready"}, 409)
        await send(4, dict(action="join", code=code), 409)
        views = [(await send(n))["room"] for n in (1, 2, 3)]
        assert all(v["count"] == 0 and "spies" not in v and "allies" not in v for v in views)
        assert sum(v["spy"] for v in views) == 1
        assert all(v["spy"] == (v["location"] is None) for v in views)
        assert len({v["location"] for v in views if not v["spy"]}) == 1
        public = await send(4, {**create, "private": False})
        assert (await send(5))["rooms"][0]["code"] == public["room"]["code"]


def test_mixed_devices_reveal_one_card_and_one_secret_ballot_at_a_time():
    lobby = Lobby()
    code = lobby.request(100, "А", dict(action="create", private=True, count=3), 0)["room"]["code"]

    def send(uid, action=None, **fields):
        body = None if not action else dict(action=action, stage=room.stage, code=code, **fields)
        return lobby.request(uid, "", body, 1)["room"]

    room = lobby.rooms[code]
    assert send(100, "add_guest", name="Б")["seats"] == [1, 2]
    send(200, "join")
    with pytest.raises(GameError):
        send(200, "remove_guest", seat=2)
    with pytest.raises(GameError):
        send(200, "chat", seat=2, text="Чужой")
    send(100, "start")
    room.spies = {1, 3}
    first = send(100)
    assert first["turn"] == 1 and first["spy"] and first["location"] is None
    with pytest.raises(GameError):
        send(100, "add_guest", name="В")
    with pytest.raises(GameError):
        send(100, "ready", seat=2)
    with pytest.raises(GameError):
        send(200, "ready", seat=1)
    second = send(100, "ready", seat=1)
    assert second["turn"] == 2 and not second["spy"] and second["location"] == room.location
    with pytest.raises(GameError):
        send(100, "ready", seat=1)
    hidden = send(100, "ready", seat=2)
    assert hidden["turn"] is hidden["spy"] is hidden["location"] is None
    send(200, "ready")
    assert send(100, "chat", seat=2, text="Привет")["messages"][-1]["name"] == "Б"
    send(100, "ready", seat=1)
    assert send(100, "ready", seat=2)["phase"] == "vote"
    with pytest.raises(GameError):
        send(200, "vote", seat=2, target=1)
    with pytest.raises(GameError):
        send(100, "vote", seat=2, target=1)
    ballot = send(100, "vote", seat=1, target=3)
    assert ballot["vote"] is None and ballot["turn"] == 2
    assert ballot["location"] is ballot["spy"] is None
    send(100, "vote", seat=2, target=3)
    assert send(200, "vote", target=1)["phase"] == "talk"
    send(100, "ready", seat=1)
    assert send(100, "ready", seat=2)["turn"] is None
    assert send(200, "vote", target=1)["winner"] == "locals"
    assert send(100, "reset")["seats"] == [1, 2]
    assert send(100, "remove_guest", seat=2)["seats"] == [1]


def test_guest_limit_and_disconnect_as_one_device():
    lobby = Lobby()
    code = lobby.request(10, "host", dict(action="create", private=False, count=0), 0)["room"]["code"]
    cmd = dict(code=code, stage=0)
    for i in range(10):
        lobby.request(10, "", dict(**cmd, action="add_guest", name=str(i)), 10)
    room = lobby.request(20, "next", dict(**cmd, action="join"), 20)["room"]
    assert room["size"] == 12
    with pytest.raises(GameError):
        lobby.request(20, "", dict(**cmd, action="add_guest", name="full"), 25)
    lobby.request(10, "", None, 60)
    assert all(p["online"] for p in lobby.request(20, "", None, 64)["room"]["roster"])
    lobby.request(10, "", dict(**cmd, action="start"), 70)
    lobby.rooms[code].spies = {1, 4, 9}
    lobby.request(20, "", None, 115)
    cmd["stage"] = lobby.rooms[code].stage
    with pytest.raises(GameError):
        lobby.request(20, "", dict(**cmd, action="claim"), 120)
    assert lobby.request(20, "", None, 165)["room"]["host"] == 1
    lobby.request(20, "", dict(**cmd, action="claim"), 166)
    with pytest.raises(GameError):
        lobby.request(20, "", dict(**cmd, action="dismiss", target=2), 167)
    result = lobby.request(20, "", dict(**cmd, action="dismiss", target=1), 168)["room"]
    assert lobby.request(10, "", None, 169)["room"] is None
    assert result["host"] == 12 and result["winner"] == "locals"
    assert [p["seat"] for p in result["roster"] if p["active"]] == [12]
    assert all(p["left"] for p in result["roster"][:-1])


def test_three_spies_final_requires_both_survivors_then_eliminated_voters():
    room = start(4, 3)
    room.spies = {1, 2, 3}
    confirm_roles(room)
    ballot(room, {1: 4, 2: 4, 3: 4, 4: 1})
    ballot(room, {1: 3, 2: 3, 3: 1})
    room.play(1, "ready", {}, 4)
    assert room.phase == "talk"
    room.play(2, "ready", {}, 4)
    assert room.voters == {3, 4}
    for _ in range(2):
        room.play(3, "vote", {"target": 1}, 5)
        room.play(4, "vote", {"target": 2}, 5)
    assert room.phase == "end" and room.winner == "spies"


async def test_theme_generation(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "spy-tests")
    monkeypatch.setenv("DOMAIN", "localhost")
    cards = ["Поле", "Лес", "Кафе", "Банк", "Музей"]
    query = AsyncMock(return_value=json.dumps(cards + ["лес"]))
    monkeypatch.setattr("steward.helpers.ai.make_text_query", query)
    app = web.Application(middlewares=[auth_middleware])
    register_routes(app)
    async with TestClient(TestServer(app)) as client:
        headers = {"Cookie": f"{SESSION_COOKIE}={make_session_token(1001)}"}
        response = await client.post("/api/spy/theme", headers=headers, json={"topic": "Город", "count": 5})
        assert await response.json() == {"cards": cards}
        assert query.await_args.kwargs["prefer_gpt"] is True
