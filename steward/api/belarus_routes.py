import asyncio
import math
import os
import secrets
from collections import defaultdict
from dataclasses import asdict
from datetime import date, timedelta

from aiohttp import web

from steward.api.auth import require_user
from steward.belarus import game
from steward.data.models.belarus import BelarusAttempt
from steward.data.models.user import User


def result(round_, guess):
    return {"target": [round_.lat, round_.lon], "settlement": round_.settlement,
            "region": round_.region, **asdict(guess)}


def state(date_key, day, uid):
    attempt = day.attempts.get(str(uid), BelarusAttempt())
    answers = [result(place, guess) for place, guess in zip(day.rounds, attempt.guesses)]
    current = None
    if len(answers) < len(day.rounds):
        place = day.rounds[len(answers)]
        current = {"number": len(answers) + 1, "panorama": place.panorama_url,
                   "point": [place.lat, place.lon]}
    return {"date": date_key, "current": current, "answers": answers,
            "score": sum(g.points for g in attempt.guesses), "reward": attempt.reward,
            "share_code": attempt.share_code, "maps_key": os.getenv("YANDEX_MAPS_API_KEY", "")}


class BelarusGame:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.dirty = False

    async def flush(self, repo):
        # If disk I/O fails, keep the answer and balance together, and retry
        # persistence before serving any subsequent game request.
        if self.dirty:
            await repo.save()
            self.dirty = False

    async def open_day(self, repo):
        date = game.today()
        key = date.isoformat()
        days = repo.db.belarus_days
        if key not in days:
            days[key] = game.make_day(date)
            cutoff = (date - timedelta(days=7)).isoformat()
            for old in list(days):
                if old < cutoff:
                    del days[old]
            self.dirty = True
        await self.flush(repo)
        return key, days[key]

    async def today(self, request):
        uid = require_user(request)
        async with self.lock:
            key, day = await self.open_day(request.app["repository"])
            return web.json_response(state(key, day, uid))

    async def guess(self, request):
        uid = require_user(request)
        repo = request.app["repository"]
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="Некорректный ответ")
        number, lat, lon = (body.get(k) for k in ("round", "lat", "lon"))
        if type(number) is not int or not 1 <= number <= 3:
            raise web.HTTPBadRequest(text="Некорректный раунд")
        for value, limit in ((lat, 90), (lon, 180)):
            if type(value) not in (int, float) or not -limit <= value <= limit or not math.isfinite(value):
                raise web.HTTPBadRequest(text="Некорректные координаты")
        async with self.lock:
            key, day = await self.open_day(repo)
            if body.get("date") != key:
                raise web.HTTPConflict(text="Началось новое задание дня")
            attempt = day.attempts.get(str(uid), BelarusAttempt())
            if number <= len(attempt.guesses):
                return web.json_response(state(key, day, uid))
            if number != len(attempt.guesses) + 1:
                raise web.HTTPConflict(text="Сначала заверши предыдущий раунд")
            guess = game.score_guess(day.rounds[number - 1], lat, lon)
            day.attempts[str(uid)] = attempt
            attempt.guesses.append(guess)
            if number == 3:
                score = sum(g.points for g in attempt.guesses)
                attempt.reward = 5 + round(score / 300)
                attempt.share_code = secrets.token_urlsafe(16)
                user = next((u for u in repo.db.users if u.id == uid), None)
                if user is None:
                    user = User(uid)
                    repo.db.users.append(user)
                user.monkeys += attempt.reward
            self.dirty = True
            await self.flush(repo)
            metrics = request.app["metrics"]
            labels = {"user_id": str(uid)}
            metrics.inc("belarus_rounds_total", labels)
            if number == 3:
                metrics.inc("belarus_games_total", labels)
                metrics.inc("belarus_monkeys_total", labels, attempt.reward)
            return web.json_response(state(key, day, uid))

    async def ranking(self, request):
        uid = require_user(request)
        repo = request.app["repository"]
        try:
            chat_id = int(request.match_info["chat_id"])
        except ValueError:
            raise web.HTTPBadRequest(text="Некорректный чат")
        if not repo.user_is_in_chat(uid, chat_id):
            raise web.HTTPForbidden(text="Это рейтинг участников чата")
        period = request.query.get("period", "day")
        if period not in {"day", "week"}:
            raise web.HTTPBadRequest(text="Некорректный период")
        async with self.lock:
            key, _ = await self.open_day(repo)
            day_date = date.fromisoformat(key)
            start = (day_date - timedelta(days=day_date.weekday())).isoformat() if period == "week" else key
            members = {str(u.id): u for u in repo.users_in_chat(chat_id)}
            totals = defaultdict(lambda: [0, 0, 0])
            for stamp, day in repo.db.belarus_days.items():
                if start <= stamp <= key:
                    for player, attempt in day.attempts.items():
                        if player in members and attempt.reward:
                            row = totals[player]
                            row[0] += sum(g.points for g in attempt.guesses)
                            row[1] += sum(g.distance_m for g in attempt.guesses)
                            row[2] += 1
            rows = []
            for player in sorted(totals, key=lambda p: (-totals[p][0], totals[p][1], p)):
                u = members[player]
                score, distance, games = totals[player]
                rows.append({"name": u.first_name or u.username or f"Игрок {u.id}",
                             "me": u.id == uid, "score": score, "distance_m": distance, "games": games})
            return web.json_response({"rows": rows})

    async def challenge(self, request):
        uid = require_user(request)
        repo = request.app["repository"]
        async with self.lock:
            _, day = await self.open_day(repo)
            code = request.match_info["code"]
            other = next((a for a in day.attempts.values() if a.share_code == code), None)
            if other is None:
                raise web.HTTPNotFound(text="Срок вызова истёк")
            mine = day.attempts.get(str(uid))
            answers = []
            if mine and mine.reward:
                answers = [asdict(g) for g in other.guesses]
            return web.json_response({"answers": answers, "own": mine is other})


def register_routes(app):
    handlers = BelarusGame()
    app.router.add_get("/api/belarus/today", handlers.today)
    app.router.add_post("/api/belarus/guess", handlers.guess)
    app.router.add_get("/api/belarus/ranking/{chat_id}", handlers.ranking)
    app.router.add_get("/api/belarus/challenge/{code}", handlers.challenge)
