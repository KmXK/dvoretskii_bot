import asyncio
import logging
import math
import os
import random
import re
import secrets
from collections import defaultdict
from contextlib import suppress
from dataclasses import asdict
from datetime import date, timedelta
from weakref import WeakKeyDictionary

from aiohttp import web
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InlineQueryResultCachedPhoto
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.belarus import duel, game
from steward.belarus.share_image import render_daily_result
from steward.data.models.belarus import BelarusAttempt, BelarusDuel, BelarusHistory, BelarusMatch, DuelPin
from steward.data.models.user import User
from steward.helpers.webapp import get_webapp_deep_link


DUEL_REWARD = 50


def maps_keys():
    prefix = "YANDEX_MAPS_API_KEY"
    numbered = sorted((int(name[len(prefix):]), value.strip()) for name, value in os.environ.items()
                      if re.fullmatch(prefix + r"[1-9][0-9]*", name))
    values = [os.getenv(prefix, "").strip(), *(v for _, v in numbered)]
    return list(dict.fromkeys(v for v in values if v))


def total(attempt):
    return sum(g.points for g in attempt.guesses)


def pay(repo, uid, attempt, amount):
    user = next((u for u in repo.db.users if u.id == uid), None)
    if user is None:
        user = User(uid)
        repo.db.users.append(user)
    user.monkeys += amount
    attempt.reward = amount


def duel_finished(match):
    if match.duel:
        return match.duel.phase == "finished"
    return match.guest is not None and all(
        len(match.board.attempts[str(uid)].guesses) == len(match.board.rounds)
        for uid in (match.host, match.guest)
    )


def settle_duel(repo, match):
    if not duel_finished(match):
        return
    host, guest = (match.board.attempts[str(uid)] for uid in (match.host, match.guest))
    margin = total(host) - total(guest)
    if margin > 0:
        pay(repo, match.host, host, DUEL_REWARD)
    elif margin < 0:
        pay(repo, match.guest, guest, DUEL_REWARD)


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


class BelarusGame:
    def __init__(self):
        self.lobby_presence = {}
        self.lock = asyncio.Lock()
        self.dirty = False

    async def flush(self, repo):
        # If disk I/O fails, keep the answer and balance together, and retry
        # persistence before serving any subsequent game request.
        if self.dirty:
            await repo.save()
            self.dirty = False

    def advance_duel(self, app, match, now):
        live = match.duel
        auto_guesses = tuple(live.pins) if live.phase == "round" and now >= live.deadline else ()
        if not duel.advance(match, now):
            return
        self.dirty = True
        for player in auto_guesses:
            app["metrics"].inc("belarus_duel_rounds_total", {"user_id": player})
        if live.phase != "finished":
            return
        metrics = app["metrics"]
        for uid in (match.host, match.guest):
            metrics.inc("belarus_duel_games_total", {"user_id": str(uid)})
        if min(live.host_hp, live.guest_hp) == 0:
            winner = match.host if live.host_hp else match.guest
            pay(app["repository"], winner, match.board.attempts[str(winner)], DUEL_REWARD)
            metrics.inc("belarus_duel_monkeys_total", {"user_id": str(winner)}, DUEL_REWARD)

    async def ticker(self, app):
        repo = app["repository"]

        async def run():
            while True:
                await asyncio.sleep(1)
                try:
                    async with self.lock:
                        now = duel.clock()
                        for match in repo.db.belarus_matches.values():
                            if match.duel and match.duel.phase in ("round", "review"):
                                self.advance_duel(app, match, now)
                        await self.flush(repo)
                except Exception:
                    logging.getLogger(__name__).exception("Belarus duel timer failed")

        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def open_day(self, repo):
        date = game.today()
        key = date.isoformat()
        days = repo.db.belarus_days
        history = repo.db.belarus_history
        if history is None:
            history = BelarusHistory()
            for stamp in sorted(days):
                game.remember_board(history, "daily", days[stamp])
            for match in repo.db.belarus_matches.values():
                if match.mode == "solo":
                    game.remember_board(history, str(match.host), match.board)
            repo.db.belarus_history = history
            self.dirty = True
        if key not in days:
            days[key] = game.make_day(date, history)
            cutoff = (date - timedelta(days=7)).isoformat()
            for old in list(days):
                if old < cutoff:
                    del days[old]
            matches = repo.db.belarus_matches
            for match_id in list(matches):
                if matches[match_id].created <= cutoff:
                    del matches[match_id]
                    self.lobby_presence.pop(match_id, None)
            self.dirty = True
        await self.flush(repo)
        return key, days[key]

    async def today(self, request):
        uid = require_user(request)
        async with self.lock:
            repo = request.app["repository"]
            key, day = await self.open_day(repo)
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

    async def open_match(self, repo, mode, uid):
        async with self.lock:
            stamp, _ = await self.open_day(repo)
            matches = repo.db.belarus_matches
            for mid, match in list(matches.items()):
                if match.host != uid or match.mode != mode:
                    continue
                if mode == "solo" and len(match.board.attempts[str(uid)].guesses) == 3:
                    del matches[mid]
                elif mode == "solo" or (match.guest is None and match.duel):
                    return mid, match
            mid = secrets.token_urlsafe(16)
            rng = random.SystemRandom()
            if mode == "solo":
                board = game.draw_unseen_board(rng, repo.db.belarus_history, str(uid))
            else:
                board = game.draw_board(rng)
            board.attempts[str(uid)] = BelarusAttempt()
            match = matches[mid] = BelarusMatch(mode, stamp, uid, board,
                                               duel=BelarusDuel() if mode == "duel" else None)
            self.dirty = True
            await self.flush(repo)
            return mid, match

    async def create_match(self, request):
        uid = require_user(request)
        mid, match = await self.open_match(request.app["repository"], request.match_info["mode"], uid)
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
        async with self.lock:
            await self.open_day(repo)
            mid, match = self.find_match(request)
            if request.method == "POST" and match.mode == "duel" and uid != match.host and match.guest is None:
                match.guest = uid
                match.board.attempts[str(uid)] = BelarusAttempt()
                self.dirty = True
            if match.duel and uid in (match.host, match.guest):
                now = duel.clock()
                if match.duel.phase == "lobby":
                    seen = self.lobby_presence.setdefault(mid, {})
                    seen[uid] = now
                    if match.guest and all(now - seen.get(p, -math.inf) <= 8 for p in (match.host, match.guest)):
                        duel.start_round(match, now)
                        self.lobby_presence.pop(mid)
                        self.dirty = True
                self.advance_duel(request.app, match, now)
            await self.flush(repo)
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
        async with self.lock:
            key, day = await self.open_day(repo)
            match = None
            if "mid" in request.match_info:
                mid, match = self.find_match(request)
                if uid not in (match.host, match.guest):
                    raise web.HTTPForbidden(text="Сначала вступи в партию")
                day = match.board
            elif body.get("date") != key:
                raise web.HTTPConflict(text="Началось новое задание дня")

            def response():
                data = self.match_state(request, mid, match, uid) if match else state(key, day, uid)
                return web.json_response(data)

            if match and match.duel:
                now = duel.clock()
                self.advance_duel(request.app, match, now)
                live = match.duel
                if live.phase == "round" and live.number == number and str(uid) not in live.guesses:
                    if pin_request:
                        prior = live.pins.get(str(uid))
                        if prior is None or revision > prior.revision:
                            live.pins[str(uid)] = DuelPin(lat, lon, revision)
                            self.dirty = True
                    else:
                        duel.submit(match, uid, lat, lon, now)
                        request.app["metrics"].inc("belarus_duel_rounds_total", {"user_id": str(uid)})
                        self.dirty = True
                        self.advance_duel(request.app, match, now)
                await self.flush(repo)
                if live.number != number or (str(uid) not in live.guesses and live.phase != "round"):
                    raise web.HTTPConflict(text="Раунд уже недоступен")
                return response()
            if pin_request:
                raise web.HTTPNotFound()
            if number > 3:
                raise web.HTTPBadRequest(text="Некорректный раунд")
            attempt = day.attempts.get(str(uid), BelarusAttempt())
            if number <= len(attempt.guesses):
                return response()
            if number != len(attempt.guesses) + 1:
                raise web.HTTPConflict(text="Сначала заверши предыдущий раунд")
            guess = game.score_guess(day.rounds[number - 1], lat, lon)
            day.attempts[str(uid)] = attempt
            attempt.guesses.append(guess)
            if number == 3:
                if match is None:
                    pay(repo, uid, attempt, 5 * (5 + round(total(attempt) / 300)))
                    attempt.share_code = secrets.token_urlsafe(16)
                elif match.mode == "duel":
                    settle_duel(repo, match)
            self.dirty = True
            await self.flush(repo)
            metrics = request.app["metrics"]
            labels = {"user_id": str(uid)}
            prefix = "belarus" if match is None else "belarus_" + match.mode
            metrics.inc(prefix + "_rounds_total", labels)
            if number == 3:
                metrics.inc(prefix + "_games_total", labels)
                if match is None:
                    metrics.inc("belarus_monkeys_total", labels, attempt.reward)
                elif match.mode == "duel" and duel_finished(match):
                    for player, entry in day.attempts.items():
                        if entry.reward:
                            metrics.inc("belarus_duel_monkeys_total", {"user_id": player}, entry.reward)
            return response()

    async def share_image(self, request):
        uid = require_user(request)
        async with self.lock:
            key, day = await self.open_day(request.app["repository"])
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
            msg = await bot.send_photo(chat_id=uid, photo=png, disable_notification=True)
            with suppress(TelegramError):
                await bot.delete_message(chat_id=uid, message_id=msg.message_id)
            result = InlineQueryResultCachedPhoto(
                id=secrets.token_urlsafe(16), photo_file_id=msg.photo[-1].file_id, caption=caption,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть", url=link)]]),
            )
            prepared = await bot.save_prepared_inline_message(
                uid, result, allow_user_chats=True, allow_group_chats=True,
                allow_channel_chats=True, allow_bot_chats=False,
            )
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


# The bot command and HTTP endpoints share one lock for the same in-process repository.
_games = WeakKeyDictionary()


def game_for(repo):
    if repo not in _games:
        _games[repo] = BelarusGame()
    return _games[repo]


def register_routes(app):
    handlers = game_for(app["repository"])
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
