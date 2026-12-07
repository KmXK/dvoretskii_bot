import asyncio
from datetime import date, timedelta
from unittest.mock import Mock, call

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.api.belarus_routes import register_routes
from steward.belarus import game
from steward.data.models.user import User
from steward.data.repository import Repository
from steward.data.split_storage import SplitJsonStorage


def test_daily_selection():
    pools = game.location_pools()
    assert sum(len(items) for regions in pools.values() for items in regions.values()) == 1000
    for offset in range(90):
        stamp = date(2026, 12, 1) + timedelta(days=offset)
        day = game.make_day(stamp)
        assert game.make_day(stamp) == day
        chosen = [(category, region) for category, regions in pools.items()
                  for region, locations in regions.items() if any(p in locations for p in day.rounds)]
        assert len(set(c for c, _ in chosen)) == len(set(r for _, r in chosen)) == 3


async def test_game_reward_replay_and_challenge(tmp_path, monkeypatch):
    stamp = date(2026, 12, 7)
    monkeypatch.setattr(game, "today", lambda: stamp)
    monkeypatch.setenv("DOMAIN", "localhost")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    repo.db.users = [User(1, chat_ids=[-5]), User(2, chat_ids=[-5])]
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = repo
    metrics = app["metrics"] = Mock()
    register_routes(app)
    prefix = "/api/belarus"
    async with TestClient(TestServer(app)) as client:
        assert (await client.get(prefix + "/today")).status == 401
        def login(uid):
            client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(uid)})
        async def submit(number, lat, lon, day=stamp):
            return await client.post(prefix + "/guess", json={
                "round": number, "date": day.isoformat(), "lat": lat, "lon": lon,
            })
        login(1)
        initial = await (await client.get(prefix + "/today")).json()
        assert initial["answers"] == [] and initial["current"]["number"] == 1
        assert (await submit(3, 0, 0)).status == 409
        assert (await submit(1, 100, 0)).status == 400
        assert (await submit(1, 0, 0, stamp - timedelta(days=1))).status == 409
        day = initial
        for n in range(1, 4):
            replies = await asyncio.gather(*(submit(n, *day["current"]["point"]) for _ in range(2)))
            day = await replies[0].json()
            assert day == await replies[1].json()
        assert day["current"] is None and day["reward"] == 15 and day["score"] == 3000
        assert repo.db.users[0].monkeys == 115
        assert metrics.inc.call_args_list.count(call("belarus_rounds_total", {"user_id": "1"})) == 3
        assert call("belarus_monkeys_total", {"user_id": "1"}, 15) in metrics.inc.call_args_list
        saved = Repository(SplitJsonStorage(tmp_path))
        await saved.migrate()
        assert saved.db.belarus_days == repo.db.belarus_days
        assert saved.db.users[0].monkeys == 115
        link = prefix + "/challenge/" + day["share_code"]
        login(2)
        assert await (await client.get(prefix + "/today")).json() == initial
        assert await (await client.get(link)).json() == {"answers": [], "own": False}
        for n in range(1, 4):
            reply = await (await submit(n, 54, 28)).json()
        assert 5 <= reply["reward"] < 15
        comparison = await (await client.get(link)).json()
        assert [g["distance_m"] for g in comparison["answers"]] == [0, 0, 0]
        rows = (await (await client.get(prefix + "/ranking/-5?period=week")).json())["rows"]
        assert [row["me"] for row in rows] == [False, True]
        login(3)
        assert (await client.get(prefix + "/ranking/-5")).status == 403
        monkeypatch.setattr(game, "today", lambda: stamp + timedelta(days=1))
        assert (await client.get(link)).status == 404
        assert (await (await client.get(prefix + "/today")).json())["current"]["number"] == 1
