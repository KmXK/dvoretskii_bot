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
    assert len(PACKS) == 14
    words = [w.lower().replace("ё", "е") for p in PACKS.values() for w in p["words"]]
    assert len(set(words)) == len(words) == 3800
    for p in PACKS.values():
        assert len(pack_from(p)["words"]) >= 200


def play(room, seat, action, now=0, **extra):
    room.tick(now)
    room.play(seat, dict(action=action, stage=room.stage, **extra), {}, now)


def table(n=4):
    r = Room("ABCDEF", ["warmup"])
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
    assert r.phase == "end" and r.scores == [0, 1]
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
    assert lobby.request(0, "", None, {}, 4000)["code"] == code
    assert lobby.request(11, "", None, {}, 4000 + 43200) is None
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
        await send(2, body=dict(action="pick", selected=["offer-2"], code=code, stage=host["stage"]))
        await send(1, body=dict(action="leave", code=code))
        assert (await send(2))["room"]["selected"] == ["warmup"]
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


def test_team_names_rights_uniqueness_and_rematch():
    room = table()
    for team, name in [(0, "Чужая"), (1, "  "), (1, "а" * 25), (1, "иСКРЫ"), (2, "Ой"), (True, "Нет")]:
        with pytest.raises(GameError):
            play(room, 2, "team_name", team=team, name=name)
    play(room, 2, "team_name", team=1, name="  Кофе   с собой ")
    assert room.view(1, 0)["names"] == ["Искры", "Кофе с собой"]
    play(room, 1, "team_name", team=1, name="Молнии")
    play(room, 1, "teams", count=3)
    assert room.view(2, 0)["names"] == ["Искры", "Молнии", "Кофе с собой"]
    play(room, 1, "teams", count=2)
    play(room, 1, "start")
    with pytest.raises(GameError):
        play(room, 1, "team_name", team=0, name="Опоздали")
    play(room, 1, "reset")
    assert room.view(2, 0)["names"] == ["Искры", "Молнии"]


def test_mixed_categories_no_repeats_between_rematches_and_lobby():
    r = table()
    for bad in [None, "warmup", ["bad"], ["party", "party"], [{}]]:
        with pytest.raises(GameError):
            play(r, 1, "pick", selected=bad)
    play(r, 1, "pick", selected=[])
    with pytest.raises(GameError):
        play(r, 1, "start")
    r.offers[1] = dict(title="Дача", author="А", words=["ёж", "Дом", "ива", "Крот", "кот"])
    r.offers[2] = dict(title="Лес", author="Б", words=["ЕЖ", "дом", "дуб", "пень", "лист"])
    play(r, 1, "pick", selected=["offer-1", "offer-2"])
    play(r, 1, "start")
    assert len({*r.selected}) == 2
    words = []
    for i in range(3):
        if i:
            with pytest.raises(GameError):
                play(r, 2, "rematch")
            play(r, 1, "rematch")
            assert r.scores == [0, 0] and r.phase == "ready" and r.turn == 0
            assert r.round == i + 1 and r.players[r.queue[0]].team == i % 2
        for j in range(4):
            t = (4 * i + j) * 70
            play(r, r.device, "begin", t)
            words.append(r.word.lower().replace("ё", "е"))
            assert r.source in r.selected
            assert "source" not in r.view(r.device % 4 + 1, t)
            play(r, r.device, "award", t + 60, team=1)
            if j < 3:
                play(r, 1, "next", t + 61)
        assert r.phase == "end" and r.scores == [0, 4]
    assert len(set(words[:8])) == 8
    assert not set(words[4:8]) & set(words[8:12])
    play(r, 1, "reset", 900)
    assert r.selected == ["offer-1", "offer-2"]
    play(r, 1, "withdraw", 901)
    assert r.selected == ["offer-2"]


def test_history_survives_new_room_and_never_appears_in_snapshot():
    lobby = Lobby()
    for _ in range(2):
        view = lobby.request(1, "А", dict(action="create", selected=["trip", "net"]), {}, 1)
        room = lobby.rooms[view["code"]]
        for seat in range(2, 5):
            room.add(str(seat), 1, device=1)
        room.start()
        for i in range(100):
            room.draw()
        assert "histories" not in room.view(1, 1)
        lobby.request(1, "", dict(action="leave", code=room.code), {}, 3)
    assert len(lobby.histories[1]) == 200


@pytest.mark.parametrize("size,count", [(4, 2), (5, 2), (10, 3), (19, 4)])
def test_random_teams_are_balanced_and_change_teammates(size, count):
    r = table(size)
    play(r, 1, "teams", count=count)
    with pytest.raises(GameError):
        play(r, 2, "shuffle")

    def groups():
        return {frozenset(i for i, p in r.players.items() if p.team == t) for t in range(count)}

    for _ in range(20):
        before = groups()
        play(r, 1, "shuffle")
        assert groups() != before
        assert max(map(len, groups())) - min(map(len, groups())) <= 1
        assert all(i == p.device for i, p in r.players.items())


def test_score_goal_equal_turns_tiebreak_and_skip_penalty():
    r = table()
    for goal in [True, -1, 1000, 2.5, "25"]:
        with pytest.raises(GameError):
            play(r, 1, "goal", goal=goal)
    with pytest.raises(GameError):
        play(r, 2, "goal", goal=10)
    play(r, 1, "goal", goal=1)
    play(r, 1, "start")
    for step, seat in enumerate([1, 2, 3, 4, 1, 2]):
        t = step * 70
        assert r.device == seat and r.view(seat, t)["goal"] == 1
        play(r, seat, "begin", t)
        if step == 0:
            play(r, seat, "skip", t + 1)
            assert r.scores == [-1, 0]
            play(r, seat, "hit", t + 2)
        play(r, seat, "award", t + 60, team=[0, 1, -1, -1, 1, -1][step])
        if step < 5:
            assert r.phase == "summary"
            play(r, seat, "next", t + 61)
    assert r.phase == "end" and r.scores == [1, 2]
    play(r, 1, "rematch", 500)
    assert r.scores == [0, 0] and r.goal == 1


def test_review_corrects_only_the_current_turn_and_rechecks_winner():
    r = table()
    play(r, 1, "goal", goal=1)
    play(r, 1, "start")
    play(r, 1, "begin")
    play(r, 1, "award", 60, team=0)
    assert r.result["cards"] == [] and r.result["delta"] == [1, 0]
    play(r, 1, "next", 61)
    assert r.view(3, 61)["result"] is None
    with pytest.raises(GameError):
        play(r, 1, "correct_last", 61, team=1)
    play(r, 2, "begin", 62)
    first = r.word
    play(r, 2, "hit", 63)
    second = r.word
    play(r, 2, "skip", 64)
    last = r.word
    assert first not in json.dumps(r.view(3, 64), ensure_ascii=False)
    r.tick(122)
    assert r.view(3, 122)["result"] is None
    play(r, 2, "award", 122, team=1)
    original = r.view(3, 122)
    assert original["result"]["cards"] == [dict(word=first, hit=True), dict(word=second, hit=False)]
    assert original["result"]["word"] == last
    assert r.phase == "summary" and r.scores == [1, 1]
    deck = r.deck.copy()
    for seat, action, data in [
        (3, "correct", dict(index=1, hit=True)), (3, "correct_last", dict(team=0)),
        (1, "correct_last", dict(team=True)), (1, "correct_last", dict(team=2)),
        (2, "correct", dict(index=0, hit=1)), (2, "correct", dict(index=True, hit=False)),
        (2, "correct", dict(index=-1, hit=False)), (2, "correct", dict(index=2, hit=False)),
    ]:
        with pytest.raises(GameError):
            play(r, seat, action, 123, **data)
    play(r, 2, "correct", 124, index=1, hit=True)
    assert r.phase == "end" and r.scores == [1, 3]
    assert r.result["delta"] == [0, 3] and r.hits == 2 and r.skips == 0
    assert not original["result"]["cards"][1]["hit"]
    with pytest.raises(GameError):
        r.play(1, dict(action="correct_last", stage=original["stage"], team=0), {}, 125)
    play(r, 1, "correct_last", 126, team=0)
    assert r.phase == "summary" and r.scores == [2, 2]
    play(r, 1, "correct_last", 127, team=-1)
    assert r.phase == "end" and r.scores == [1, 2]
    play(r, 1, "correct", 128, index=1, hit=False)
    assert r.scores == [1, 0] and r.deck == deck and r.word == last
    play(r, 1, "rematch", 129)
    assert r.scores == [0, 0] and r.result is None


def test_personal_scores():
    room = table(3)
    play(room, 1, "teams", count=1)
    play(room, 1, "start")
    assert room.queue == [1, 2, 3]
    play(room, 1, "begin")
    play(room, 1, "hit")
    play(room, 1, "skip")
    assert room.scores == [1, 0, 0]
    play(room, 1, "award", 61, team=0)
    play(room, 1, "next", 62)
    play(room, 2, "begin", 63)
    play(room, 2, "award", 124, team=0)
    assert room.scores == [2, 1, 0]
    play(room, 2, "correct_last", 125, team=-1)
    assert room.scores == [2, 0, 0]


async def test_theme_default_size_and_duplicate_refill(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "alias-tests")
    monkeypatch.setenv("DOMAIN", "localhost")
    words = [f"слово {i}" for i in range(300)]
    query = AsyncMock(side_effect=[json.dumps(words[:-1] + ["СЛОВО 1"]), json.dumps(words[-1:])])
    monkeypatch.setattr("steward.helpers.ai.make_text_query", query)
    app = web.Application(middlewares=[auth_middleware])
    register_routes(app)
    async with TestClient(TestServer(app)) as client:
        headers = {"Cookie": f"{SESSION_COOKIE}={make_session_token(1001)}"}
        for count in (4, 501, 6.5, True):
            response = await client.post("/api/alias/theme", headers=headers, json={"topic": "Город", "count": count})
            assert response.status == 400
        response = await client.post("/api/alias/theme", headers=headers, json={"topic": "Город"})
        assert await response.json() == {"cards": words}
        assert query.await_args.kwargs["prefer_gpt"] is True
        assert query.await_count == 2
