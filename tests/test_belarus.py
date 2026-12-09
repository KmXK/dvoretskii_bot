import asyncio
import random
from datetime import date, timedelta
from unittest.mock import AsyncMock, Mock, call

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.belarus.http import register_routes
from steward.belarus.service import BelarusGame
from steward.belarus import duel, game
from steward.data.models.belarus import BelarusHistory
from steward.data.models.user import User
from steward.data.repository import Repository
from steward.data.split_storage import SplitJsonStorage


def test_daily_selection():
    pools = game.location_pools()
    assert sum(len(items) for regions in pools.values() for items in regions.values()) == 5000
    history, replay = BelarusHistory(), BelarusHistory()
    seen = set()
    for offset in range(90):
        stamp = date(2026, 12, 1) + timedelta(days=offset)
        day = game.make_day(stamp, history)
        assert game.make_day(stamp, replay) == day
        places = {p.panorama_url for p in day.rounds}
        assert seen.isdisjoint(places)
        seen.update(places)
        chosen = [(category, region) for category, regions in pools.items()
                  for region, locations in regions.items() if any(p in locations for p in day.rounds)]
        assert len(set(c for c, _ in chosen)) == len(set(r for _, r in chosen)) == 3


def test_independent_solo_cycles(monkeypatch):
    # Different category sizes force independent rollovers. The remaining
    # fresh locations sometimes share a region.
    sizes = dict(city=2, town=3, country=4)
    pools, ids = game.location_catalog()
    small = {kind: {region: group[:1] for region, group in list(pools[kind].items())[:size]}
             for kind, size in sizes.items()}
    monkeypatch.setattr(game, "location_catalog", lambda: (small, ids))
    categories = {group[0].panorama_url: kind for kind, regions in small.items() for group in regions.values()}
    history = BelarusHistory()
    reference = BelarusHistory()
    played = {kind: [] for kind in sizes}
    for seed in range(24):
        board = game.draw_unseen_board(random.Random(seed), history, "1")
        for place in board.rounds:
            played[categories[place.panorama_url]].append(place.panorama_url)
        # Another player can see the same locations, with an independent cycle.
        other = game.draw_unseen_board(random.Random(seed + 100), history, "2")
        assert other == game.draw_unseen_board(random.Random(seed + 100), reference, "2")
    for kind, places in played.items():
        size = sizes[kind]
        assert all(len(set(places[i:i + size])) == size for i in range(0, len(places), size))
        assert all(a != b for a, b in zip(places, places[1:]))


async def test_history_backfills_old_boards_and_survives_cleanup(tmp_path, monkeypatch):
    stamp = date(2026, 12, 1)
    monkeypatch.setattr(game, "today", lambda: stamp)
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    handler = BelarusGame()
    mid, solo = await handler.open_match(repo, "solo", 17)
    key, daily = await handler.open_day(repo)
    # Simulate the old on-disk schema, then open the same game after upgrade.
    storage = SplitJsonStorage(tmp_path)
    data = await storage.read_dict()
    del data["belarus_history"]
    await storage.write_dict(data)
    reopened = Repository(SplitJsonStorage(tmp_path))
    await reopened.migrate()
    handler = BelarusGame()
    assert await handler.open_match(reopened, "solo", 17) == (mid, solo)
    assert await handler.open_day(reopened) == (key, daily)
    history = reopened.db.belarus_history
    assert {k: int(v.seen, 16).bit_count() for k, v in history.rotations.items()} == {"17": 3, "daily": 3}
    stamp += timedelta(days=10)
    games = await asyncio.gather(*(handler.open_match(reopened, "solo", 17) for _ in range(2)))
    assert games[0] == games[1]
    assert mid not in reopened.db.belarus_matches and key not in reopened.db.belarus_days
    for old, new in [(solo.board, games[0][1].board), (daily, reopened.db.belarus_days[stamp.isoformat()])]:
        assert {p.panorama_url for p in old.rounds}.isdisjoint(p.panorama_url for p in new.rounds)
    saved = Repository(SplitJsonStorage(tmp_path))
    await saved.migrate()
    assert saved.db.belarus_history == history
    assert all(int(v.seen, 16).bit_count() == 6 for v in history.rotations.values())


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
    monkeypatch.setenv("WEB_APP_SHORT_NAME", "test_app")
    bot = app["bot"] = AsyncMock(username="testbot")
    bot.send_photo.return_value = Mock(message_id=7, photo=[Mock(file_id="daily-photo")])
    bot.save_prepared_inline_message.return_value = Mock(id="prepared")
    register_routes(app)
    prefix = "/api/belarus"
    async with TestClient(TestServer(app)) as client:
        share_path = f"{prefix}/daily/{stamp}/share-image"
        assert (await client.get(prefix + "/today")).status == 401
        assert (await client.post(share_path)).status == 401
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
        played = []
        for n in range(1, 4):
            played.append(day["current"])
            assert (await client.post(share_path)).status == 409
            replies = await asyncio.gather(*(submit(n, *day["current"]["point"]) for _ in range(2)))
            day = await replies[0].json()
            assert day == await replies[1].json()
        assert day["current"] is None and day["reward"] == 75 and day["score"] == 3000
        assert repo.db.users[0].monkeys == 175
        assert metrics.inc.call_args_list.count(call("belarus_rounds_total", {"user_id": "1"})) == 3
        assert call("belarus_monkeys_total", {"user_id": "1"}, 75) in metrics.inc.call_args_list
        reopened = await (await client.get(prefix + "/today")).json()
        assert [(a["target"], a["panorama"]) for a in reopened["answers"]] == [
            (r["point"], r["panorama"]) for r in played
        ]
        image = await client.get(share_path)
        assert image.content_type == "image/png"
        png = await image.read()
        assert png.startswith(b"\x89PNG")
        for query, start in [("", "belarus"), ("?compare=1", "challenge_" + day["share_code"])]:
            assert await (await client.post(share_path + query)).json() == {"prepared_message_id": "prepared"}
            assert bot.send_photo.await_args.kwargs["photo"] == png
            assert bot.delete_message.await_args == call(chat_id=1, message_id=7)
            uid, result = bot.save_prepared_inline_message.await_args.args
            button, = result.reply_markup.inline_keyboard[0]
            assert uid == 1 and result.photo_file_id == "daily-photo"
            assert (button.text, button.url) == ("Открыть", f"https://t.me/testbot/test_app?startapp={start}")
        saved = Repository(SplitJsonStorage(tmp_path))
        await saved.migrate()
        assert saved.db.belarus_days == repo.db.belarus_days
        assert saved.db.users[0].monkeys == 175
        link = prefix + "/challenge/" + day["share_code"]
        login(2)
        assert (await client.get(share_path)).status == 409
        assert await (await client.get(prefix + "/today")).json() == initial
        assert await (await client.get(link)).json() == {"answers": [], "own": False}
        for n in range(1, 4):
            reply = await (await submit(n, 54, 28)).json()
        assert 25 <= reply["reward"] < 75
        comparison = await (await client.get(link)).json()
        assert [g["distance_m"] for g in comparison["answers"]] == [0, 0, 0]
        rows = (await (await client.get(prefix + "/ranking/-5?period=week")).json())["rows"]
        assert [row["me"] for row in rows] == [False, True]
        login(3)
        assert (await client.get(prefix + "/ranking/-5")).status == 403
        monkeypatch.setattr(game, "today", lambda: stamp + timedelta(days=1))
        assert (await client.post(share_path)).status == 409
        assert (await client.get(link)).status == 404
        assert (await (await client.get(prefix + "/today")).json())["current"]["number"] == 1


async def test_solo_duel_and_reserved_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("DOMAIN", "localhost")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("WEB_APP_SHORT_NAME", "test_app")
    monkeypatch.setenv("YANDEX_MAPS_API_KEY", "first")
    monkeypatch.setenv("YANDEX_MAPS_API_KEY10", "last")
    monkeypatch.setenv("YANDEX_MAPS_API_KEY2", "second")
    monkeypatch.setenv("YANDEX_MAPS_API_KEY4", "first")
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = repo
    app["metrics"] = Mock()
    app["bot"] = Mock(username="testbot")
    register_routes(app)
    prefix = "/api/belarus"
    async with TestClient(TestServer(app)) as client:
        def login(uid):
            client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(uid)})

        async def finish(match, exact, repeat=False):
            url = prefix + "/matches/" + match["id"] + "/guess"
            for n in range(1, 4):
                lat, lon = match["current"]["point"] if exact else (0, 0)
                data = {"round": n, "lat": lat, "lon": lon}
                reply = await client.post(url, json=data)
                assert reply.status == 200
                match = await reply.json()
            if repeat:
                assert await (await client.post(url, json=data)).json() == match
            return match

        assert (await client.get(prefix + "/maps-key/1")).status == 401
        login(1)
        today = await (await client.get(prefix + "/today")).json()
        assert today["maps_key"] == "first" and today["maps_key_count"] == 3
        assert (await (await client.get(prefix + "/maps-key/1")).json())["key"] == "second"
        assert (await (await client.get(prefix + "/maps-key/2")).json())["key"] == "last"
        assert (await client.get(prefix + "/maps-key/3")).status == 404

        solo = await (await client.post(prefix + "/new/solo")).json()
        assert await (await client.post(prefix + "/new/solo")).json() == solo
        assert (await finish(solo, True))["reward"] == 0
        again = await (await client.post(prefix + "/new/solo")).json()
        assert again["id"] != solo["id"]
        assert (await (await client.get(prefix + "/today")).json())["answers"] == []
        login(2)
        assert (await client.get(prefix + "/matches/" + again["id"])).status == 404

        now = 1000.
        monkeypatch.setattr(duel, "clock", lambda: now)
        login(1)
        host = await (await client.post(prefix + "/new/duel")).json()
        mid = host["id"]
        url = prefix + "/matches/" + mid
        assert host["invite_url"] == "https://t.me/testbot/test_app?startapp=duel_" + mid
        assert (await (await client.post(prefix + "/new/duel")).json())["id"] == mid

        async def view(uid):
            login(uid)
            return await (await client.get(url)).json()

        async def mark(uid, number, point):
            login(uid)
            return await client.post(url + "/guess", json=dict(round=number, lat=point[0], lon=point[1]))

        assert host["phase"] == "lobby" and not host["current"]
        assert (await mark(1, 1, (0, 0))).status == 409
        assert (await view(2))["can_join"]
        assert (await mark(2, 1, (0, 0))).status == 403
        # The bot can create a room before its author has opened the Mini App.
        guest = await (await client.post(url + "/join")).json()
        assert guest["phase"] == "lobby"
        now += 20
        assert (await view(1))["phase"] == "lobby"
        guest = await view(2)
        host = await view(1)
        assert host["current"] == guest["current"] and guest["deadline"] == now + 60
        login(3)
        assert (await client.post(url + "/join")).status == 409
        # Ties last beyond round three. Each accepted mark is immutable.
        for n in range(1, 5):
            point = host["current"]["point"]
            first = await (await mark(1, n, point)).json()
            assert first["locked"] and first["deadline"] == now + 15 and "result" not in first
            rival = await view(2)
            assert rival["opponent_locked"] and "result" not in rival
            assert (await mark(1, n, (0, 0))).status == 200
            if n == 4:
                # A tentative pin is private, movable and counts at timeout, even after disconnect.
                async def pin(revision, coords):
                    return await client.post(url + "/pin", json=dict(round=n, revision=revision,
                                                                     lat=coords[0], lon=coords[1]))
                login(2)
                await pin(2, point)
                await pin(1, (0, 0))
                assert (await view(2))["pin"]["lat"] == point[0]
                rival = await view(1)
                assert rival["pin"] is None and not rival["opponent_locked"]
                now = rival["deadline"]
                tied = await view(2)
            else:
                tied = await (await mark(2, n, point)).json()
            assert tied["result"]["damage"] == 0 and tied["hp"] == tied["opponent_hp"] == 6000
            assert tied["result"]["opponent"]["points"] == 5000
            now = tied["deadline"]
            host = await view(1)
        assert host["number"] == 5 and host["multiplier"] == 1.5
        now = host["deadline"] - 4
        guest = await (await mark(2, 5, host["current"]["point"])).json()
        assert guest["deadline"] == now + 4
        reopened = Repository(SplitJsonStorage(tmp_path))
        await reopened.migrate()
        assert reopened.db.belarus_matches[mid] == repo.db.belarus_matches[mid]
        now += 4
        assert (await mark(1, 5, host["current"]["point"])).status == 409
        guest = await view(2)
        assert guest["phase"] == "finished" and guest["reward"] == 50 and guest["opponent_hp"] == 0
        assert guest["result"]["opponent"] is None and guest["result"]["damage"] == 7500
        assert (await view(1))["reward"] == 0
        assert (await (await mark(2, 5, (0, 0))).json())["reward"] == 50
        assert app["metrics"].inc.call_args_list.count(call("belarus_duel_monkeys_total", {"user_id": "2"}, 50)) == 1
        assert (await (await client.get(prefix + "/today")).json())["duels"][0]["finished"]
        # A match abandoned by both players finishes on its own with no prize.
        login(1)
        mid = (await (await client.post(prefix + "/new/duel")).json())["id"]
        url = prefix + "/matches/" + mid
        await view(1)
        login(2)
        await client.post(url + "/join")
        now += 180
        await asyncio.sleep(1.05)
        assert repo.db.belarus_matches[mid].duel.phase == "finished"
        assert (await view(2))["hp"] == 6000
        saved = Repository(SplitJsonStorage(tmp_path))
        await saved.migrate()
        assert saved.db.belarus_matches == repo.db.belarus_matches
        assert {u.id: u.monkeys for u in saved.db.users} == {2: 150}
