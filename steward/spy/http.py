"""Authenticated, per-viewer snapshots. One in-memory lobby per bot process."""
import secrets
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.helpers.webapp import get_webapp_deep_link
from steward.spy.game import GameError, LIMIT, MINUTES, PLACES, Room, check

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
GRACE = 90


def settings(body):
    count, minutes, private = body.get("count"), body.get("minutes"), body.get("private")
    check(type(count) is int and 0 <= count <= LIMIT, "Выберите число шпионов или случайный режим.")
    check(type(minutes) is int and minutes in MINUTES and type(private) is bool, "Проверьте параметры.")
    return count, minutes, private


class Lobby:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.members: dict[int, tuple[str, int]] = {}

    def leave(self, uid, now):
        code, seat = self.members.pop(uid)
        room = self.rooms[code]
        room.leave(seat, now)
        if not room.host:
            del self.rooms[code]

    def poll(self, uid, now):
        for other, (code, seat) in list(self.members.items()):
            if now - self.rooms[code].players[seat].seen > GRACE:
                self.leave(other, now)
        if uid not in self.members:
            return None, None
        code, seat = self.members[uid]
        room = self.rooms[code]
        room.players[seat].seen = now
        room.advance(now)
        return room, seat

    def request(self, uid, name, body, now):
        room, seat = self.poll(uid, now)
        if body is not None:
            action = body.get("action")
            if action in ("create", "join"):
                check(room is None, "Вы уже в комнате.")
                if action == "create":
                    count, minutes, private = settings(body)
                    while True:
                        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
                        if code not in self.rooms:
                            break
                    room = self.rooms[code] = Room(code, 1, private, count, minutes)
                else:
                    code = str(body.get("code", "")).strip().upper()
                    room = self.rooms.get(code)
                    check(room is not None, "Комната не найдена. Проверьте код.")
                seat = room.add(name, now)
                self.members[uid] = (code, seat)
            else:
                check(room and room.code == body.get("code"), "Вы уже вышли из комнаты.")
                check(body.get("stage") == room.stage, "Этап игры уже сменился.")
                if action == "leave":
                    self.leave(uid, now)
                    room = None
                elif action == "settings":
                    check(room.host == seat and room.phase == "lobby")
                    room.count, room.minutes, _ = settings({**body, "private": room.private})
                else:
                    room.play(seat, action, body, now)
        if room:
            return {"room": room.view(seat, now), "places": PLACES}
        return {"room": None, "rooms": [
            r.info() for r in reversed(self.rooms.values())
            if not r.private and r.phase == "lobby" and len(r.players) < LIMIT
        ]}


LOBBY = web.AppKey("spy_lobby", Lobby)


async def handle_spy(request):
    uid = require_user(request)
    body = None
    name = ""
    if request.method == "POST":
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return web.json_response({"error": "Проверьте запрос."}, status=400)
        if body.get("action") in ("create", "join"):
            user = next((u for u in request.app["repository"].db.users if u.id == uid), None)
            name = ((user.first_name or user.username) if user else None) or "Игрок"
    try:
        # Keep transitions synchronous, including the personalized snapshot.
        data = request.app[LOBBY].request(uid, name[:28], body, time.monotonic())
    except GameError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    bot = request.app.get("bot")
    room = data.get("room")
    if bot and room and room["phase"] == "lobby":
        data["invite"] = get_webapp_deep_link(bot, "spy_" + room["code"])
    return web.json_response(data, headers={"Cache-Control": "no-store"})


def register_routes(app):
    app[LOBBY] = Lobby()
    app.router.add_get("/api/spy", handle_spy)
    app.router.add_post("/api/spy", handle_spy)
