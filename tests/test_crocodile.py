import pytest

from steward.alias_game.game import GameError
from steward.crocodile.game import Crocodile


def table(mode="teams", level="risk", count=2, goal=1, penalty=True):
    r = Crocodile("ABCDEF", ["warmup"])
    for i in range(count * 2):
        r.add(str(i), 0)

    def act(action, seat=None, **data):
        r.play(seat or (r.device if r.queue else 1), dict(action=action, stage=r.stage, **data), {}, 0)

    act("format", count=count, mode=mode)
    act("start", options=dict(level=level, seconds=30, goal=goal, last=True, theatre=False, penalty=penalty),
        deck=[["Кот", "Лев"], ["Балет", "Салют"], ["Затмение", "Любовь"]])
    return r, act


def test_private_choices_and_equal_turns():
    r, act = table(count=3)
    act("begin")
    assert len(r.view(1, 0)["choices"]) == 3
    assert "choices" not in r.view(2, 0)
    with pytest.raises(GameError):
        act("choose", seat=2, index=2)
    act("choose", index=2)
    assert "word" not in r.view(2, 0)
    act("mark", target=-1)
    assert r.scores == [-2, 0, 0]
    r.tick(31)
    assert r.phase == "summary"
    act("next")
    act("begin")
    act("choose", index=0)
    act("mark", target=1)
    r.tick(31)
    assert r.phase == "summary"
    act("next")
    act("begin")
    act("choose", index=1)
    r.tick(30)
    assert r.phase == "last"
    act("mark", target=2)
    assert r.scores == [-2, 1, 2] and r.phase == "end"
    act("revise", index=0, target=0)
    assert r.scores == [0, 1, 0]


def test_personal_awards_and_tie():
    r, act = table(mode="solo", count=1, level="easy")
    act("begin")
    with pytest.raises(GameError):
        act("mark", target=0)
    act("mark", target=1)
    assert r.scores == [1, 1]
    r.tick(30)
    act("mark", target=-1)
    act("next")
    act("begin")
    r.tick(30)
    act("mark", target=-1)
    assert r.phase == "summary"
    act("next")
    act("begin")
    act("mark", target=-1)
    assert r.scores == [0, 1]


def test_coop_full_round_and_rematch():
    r, act = table(mode="coop", count=1, level="mixed")
    for _ in range(2):
        act("begin")
        r.tick(30)
        act("mark", target=0)
        if r.phase == "summary":
            act("next")
    assert r.phase == "end" and r.scores == [2]
    act("rematch", seat=1)
    assert r.phase == "ready" and r.scores == [0]


async def test_theme_and_authenticated_room(monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
    from steward.crocodile.http import register_routes

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot")
    monkeypatch.setenv("DOMAIN", "localhost")
    words = [f"карточка {i}" for i in range(45)]
    query = AsyncMock(return_value=json.dumps(words))
    monkeypatch.setattr("steward.helpers.ai.make_text_query", query)
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = SimpleNamespace(db=SimpleNamespace(users=[]))
    register_routes(app)
    path = "/api/crocodile"

    def headers(uid):
        return {"Cookie": f"{SESSION_COOKIE}={make_session_token(uid)}"}

    async with TestClient(TestServer(app)) as client:
        response = await client.post(path + "/theme", headers=headers(1), json={"topic": "Офис", "count": 45})
        assert await response.json() == {"cards": words}
        assert query.await_args.kwargs["prefer_gpt"] is True
        assert "пантомимы" in query.await_args.args[3]

        async def send(uid, action, **data):
            response = await client.post(path, headers=headers(uid), json=dict(action=action, **data))
            assert response.status == 200
            return (await response.json())["room"]

        code = (await send(1, "create"))["code"]
        r = await send(2, "join", code=code)
        r = await send(1, "format", code=code, stage=r["stage"], count=1, mode="solo")
        r = await send(1, "start", code=code, stage=r["stage"], deck=[words[:15], words[15:30], words[30:]],
                       options=dict(level="risk", seconds=45, goal=10, last=True, theatre=True, penalty=True))
        r = await send(1, "begin", code=code, stage=r["stage"])
        assert len(r["choices"]) == 3
        assert r["remaining"] == pytest.approx(45, abs=1e-8)
        r = await send(1, "choose", code=code, stage=r["stage"], index=1)
        other = (await (await client.get(path, headers=headers(2))).json())["room"]
        assert "choices" not in other and "word" not in other
        r = await send(1, "mark", code=code, stage=r["stage"], target=1)
        assert r["scores"] == [3, 3]


def test_all_themes_fit_together_with_custom_pack():
    r, _ = table()
    deck = [[f"Задание {level}-{i}" for i in range(2100)] for level in range(3)]
    r.load(dict(options=r.options, deck=deck))
    assert sum(map(len, r.pools)) == 6300
    with pytest.raises(GameError):
        r.load(dict(options=r.options, deck=deck + [[]]))


def test_solo_skip_always_costs_actor_points():
    r, act = table(mode="solo", count=1, penalty=False)
    act("begin")
    act("choose", index=0)
    act("mark", target=-1)
    assert r.scores == [-2, 0]
