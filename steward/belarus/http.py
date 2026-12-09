import asyncio
import logging
import math
import os
import re
import secrets
from collections import defaultdict
from contextlib import suppress
from dataclasses import asdict
from datetime import date, timedelta

from aiohttp import web
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultCachedPhoto,
)
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.belarus import duel
from steward.belarus.service import (
    BelarusGame,
    InvalidRound,
    PinUnavailable,
    RoundUnavailable,
    duel_finished,
    game_for,
    total,
)
from steward.belarus.share_image import render_daily_result
from steward.data.models.belarus import BelarusAttempt
from steward.framework.share import prepare_share, upload_share_image
from steward.helpers.webapp import get_webapp_deep_link


def maps_keys():
    prefix = "YANDEX_MAPS_API_KEY"
    numbered = sorted((int(name[len(prefix):]), value.strip()) for name, value in os.environ.items()
                      if re.fullmatch(prefix + r"[1-9][0-9]*", name))
    values = [os.getenv(prefix, "").strip(), *(v for _, v in numbered)]
    return list(dict.fromkeys(v for v in values if v))


def result(round_, guess):
    return {"target": [round_.lat, round_.lon], "panorama": round_.panorama_url, "settlement": round_.settlement,
            "region": round_.region, **asdict(guess)}


def state(date_key, day, uid):
    attempt = day.attempts.get(str(uid), BelarusAttempt())
    answers = [result(place, guess) for place, guess in zip(day.rounds, attempt.guesses)]
    current = None
    if len(answers) < len(day.rounds):
        place = day.rounds[len(answers)]
        current = {"number": len(answers) + 1, "panorama": place.panorama_url,
                   "point": [place.lat, place.lon]}
    keys = maps_keys()
    return {"date": date_key, "current": current, "answers": answers,
            "score": total(attempt), "reward": attempt.reward,
            "share_code": attempt.share_code, "maps_key": keys[0] if keys else "",
            "maps_key_count": len(keys)}


class BelarusRoutes:
    def __init__(self, service: BelarusGame):
        self.game = service

    async def ticker(self, app):
        repo = app["repository"]

        async def run():
            while True:
                await asyncio.sleep(1)
                try:
                    async with self.game.lock:
                        now = duel.clock()
                        for match in repo.db.belarus_matches.values():
                            if match.duel and match.duel.phase in ("round", "review"):
                                self.game.advance_duel(repo, app["metrics"], match, now)
                        await self.game.flush(repo)
                except Exception:
                    logging.getLogger(__name__).exception("Belarus duel timer failed")

        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def today(self, request):
        uid = require_user(request)
        async with self.game.lock:
            repo = request.app["repository"]
            key, day = await self.game.open_day(repo)
            data = state(key, day, uid)
            data["duels"] = [
                {"id": mid, "finished": duel_finished(m), "opponent": self.opponent_name(repo, m, uid)}
                for mid, m in reversed(repo.db.belarus_matches.items())
                if m.mode == "duel" and uid in (m.host, m.guest)
            ]
            return web.json_response(data)

    @staticmethod
    def opponent_name(repo, match, uid):
        other = match.guest if match.host == uid else match.host
        if other is None:
            return None
        user = next((u for u in repo.db.users if u.id == other), None)
        return (user.first_name or user.username or "Соперник") if user else "Соперник"

    def match_state(self, request, match_id, match, uid):
        repo = request.app["repository"]
        participant = uid in (match.host, match.guest)
        if not participant:
            if match.mode == "solo":
                raise web.HTTPNotFound(text="Партия недоступна")
            if match.guest is not None:
                raise web.HTTPConflict(text="В этой дуэли уже два игрока")
            return {"id": match_id, "mode": "duel", "can_join": True,
                    **({"phase": "invite"} if match.duel else {}),
                    "opponent": self.opponent_name(repo, match, uid)}
        if match.duel:
            keys = maps_keys()
            bot = request.app.get("bot")
            invite = get_webapp_deep_link(bot, "duel_" + match_id) if bot and match.guest is None else None
            return dict(id=match_id, mode="duel", opponent=self.opponent_name(repo, match, uid),
                        invite_url=invite, maps_key=keys[0] if keys else "", maps_key_count=len(keys),
                        **duel.snapshot(match, uid))
        data = state(match.created, match.board, uid)
        data.update(id=match_id, mode=match.mode)
        if match.mode == "duel":
            finished = duel_finished(match)
            other = match.guest if match.host == uid else match.host
            bot = request.app.get("bot")
            invite = get_webapp_deep_link(bot, "duel_" + match_id) if bot and other is None else None
            data.update(opponent=self.opponent_name(repo, match, uid), duel_finished=finished,
                        invite_url=invite, waiting_for_guest=other is None)
            if finished:
                rival = match.board.attempts[str(other)]
                data.update(opponent_score=total(rival), opponent_answers=[asdict(g) for g in rival.guesses])
        return data

    async def create_match(self, request):
        uid = require_user(request)
        mid, match = await self.game.open_match(request.app["repository"], request.match_info["mode"], uid)
        return web.json_response(self.match_state(request, mid, match, uid))

    def find_match(self, request):
        mid = request.match_info["mid"]
        match = request.app["repository"].db.belarus_matches.get(mid)
        if match is None:
            raise web.HTTPNotFound(text="Партия истекла или ссылка неверна")
        return mid, match

    async def match(self, request):
        uid = require_user(request)
        repo = request.app["repository"]
        async with self.game.lock:
            await self.game.open_day(repo)
            mid, match = self.find_match(request)
            self.game.visit_match(repo, request.app["metrics"], match, mid, uid,
                                        join=request.method == "POST")
            await self.game.flush(repo)
            return web.json_response(self.match_state(request, mid, match, uid),
                                     headers={"Cache-Control": "private, no-store"})

    async def maps_key(self, request):
        require_user(request)
        keys = maps_keys()
        idx = int(request.match_info["index"])
        if idx >= len(keys):
            raise web.HTTPNotFound()
        return web.json_response({"key": keys[idx]}, headers={"Cache-Control": "private, no-store"})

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
        if type(number) is not int or number < 1:
            raise web.HTTPBadRequest(text="Некорректный раунд")
        pin_request = request.match_info.route.name == "belarus_duel_pin"
        revision = body.get("revision")
        if pin_request and (type(revision) is not int or not 1 <= revision <= 2**53 - 1):
            raise web.HTTPBadRequest(text="Некорректная версия метки")
        for value, limit in ((lat, 90), (lon, 180)):
            if type(value) not in (int, float) or not -limit <= value <= limit or not math.isfinite(value):
                raise web.HTTPBadRequest(text="Некорректные координаты")
        async with self.game.lock:
            key, day = await self.game.open_day(repo)
            match = None
            if "mid" in request.match_info:
                mid, match = self.find_match(request)
                if uid not in (match.host, match.guest):
                    raise web.HTTPForbidden(text="Сначала вступи в партию")
                day = match.board
            elif body.get("date") != key:
                raise web.HTTPConflict(text="Началось новое задание дня")

            try:
                await self.game.record_guess(repo, request.app["metrics"], match, day, uid, number,
                                             lat, lon, pin=pin_request, revision=revision)
            except RoundUnavailable as exc:
                raise web.HTTPConflict(text=str(exc)) from exc
            except InvalidRound as exc:
                raise web.HTTPBadRequest(text=str(exc)) from exc
            except PinUnavailable as exc:
                raise web.HTTPNotFound() from exc
            data = self.match_state(request, mid, match, uid) if match else state(key, day, uid)
            return web.json_response(data)

    async def share_image(self, request):
        uid = require_user(request)
        async with self.game.lock:
            key, day = await self.game.open_day(request.app["repository"])
            if request.match_info["date"] != key:
                raise web.HTTPConflict(text="Началось новое задание дня")
            attempt = day.attempts.get(str(uid))
            if not attempt or len(attempt.guesses) != len(day.rounds):
                raise web.HTTPConflict(text="Сначала заверши игру дня")
            score = total(attempt)
            distances = tuple(guess.distance_m for guess in attempt.guesses)
            code = attempt.share_code

        png = await asyncio.to_thread(render_daily_result, date.fromisoformat(key), score, distances)
        if request.method == "GET":
            return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, no-store"})

        bot = request.app.get("bot")
        compare = request.query.get("compare") == "1"
        link = get_webapp_deep_link(bot, f"challenge_{code}" if compare else "belarus") if bot else None
        if not link:
            raise web.HTTPServiceUnavailable(text="Не удалось получить ссылку на игру")
        caption = "Сыграй в «Беларусь дня» и сравни наши метки." if compare else "Мой результат в «Беларусь дня»"
        try:
            file_id = await upload_share_image(bot, uid, png)
            result = InlineQueryResultCachedPhoto(
                id=secrets.token_urlsafe(16), photo_file_id=file_id, caption=caption,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть", url=link)]]),
            )
            prepared = await prepare_share(bot, uid, result)
        except TelegramError:
            logging.getLogger(__name__).exception("Belarus daily share preparation failed")
            raise web.HTTPBadGateway(text="Не удалось подготовить картинку для Telegram")
        return web.json_response({"prepared_message_id": prepared.id})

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
        async with self.game.lock:
            key, _ = await self.game.open_day(repo)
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
        async with self.game.lock:
            _, day = await self.game.open_day(repo)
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
    handlers = BelarusRoutes(game_for(app["repository"]))
    app.cleanup_ctx.append(handlers.ticker)
    app.router.add_get("/api/belarus/today", handlers.today)
    app.router.add_get("/api/belarus/daily/{date}/share-image", handlers.share_image, allow_head=False)
    app.router.add_post("/api/belarus/daily/{date}/share-image", handlers.share_image)
    app.router.add_post("/api/belarus/guess", handlers.guess)
    app.router.add_get("/api/belarus/ranking/{chat_id}", handlers.ranking)
    app.router.add_get("/api/belarus/challenge/{code}", handlers.challenge)
    app.router.add_get(r"/api/belarus/maps-key/{index:[0-9]{1,6}}", handlers.maps_key)
    app.router.add_post("/api/belarus/new/{mode:solo|duel}", handlers.create_match)
    app.router.add_get("/api/belarus/matches/{mid}", handlers.match)
    app.router.add_post("/api/belarus/matches/{mid}/join", handlers.match)
    app.router.add_post("/api/belarus/matches/{mid}/guess", handlers.guess)
    app.router.add_post("/api/belarus/matches/{mid}/pin", handlers.guess, name="belarus_duel_pin")
