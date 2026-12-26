"""Authenticated, per-viewer snapshots. One in-memory lobby per bot process."""
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.party.themes import clean_cards, generate
from steward.party.rooms import expire_seated_rooms, new_code
from steward.party.http import read_action, register_room_routes, room_response
from steward.spy.game import GameError, LIMIT, PLACES, Room, check


def settings(body):
    count, private = body.get("count"), body.get("private")
    check(type(count) is int and 0 <= count <= LIMIT, "Выберите число шпионов или случайный режим.")
    check(type(private) is bool, "Проверьте параметры.")
    return count, private


class Lobby:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.members: dict[int, tuple[str, int]] = {}

    def leave(self, uid):
        code, seat = self.members.pop(uid)
        room = self.rooms[code]
        room.leave_seats(room.seats_for(seat))
        if not room.host:
            del self.rooms[code]

    def poll(self, uid, now):
        expire_seated_rooms(self.rooms, self.members, now)
        if uid not in self.members:
            return None, None
        code, seat = self.members[uid]
        room = self.rooms[code]
        for owned in room.seats_for(seat):
            room.players[owned].seen = now
        return room, seat

    def request(self, uid, name, body, now):
        room, seat = self.poll(uid, now)
        if body is not None:
            action = body.get("action")
            if action in ("create", "join"):
                check(room is None, "Вы уже в комнате.")
                if action == "create":
                    count, private = settings(body)
                    code = new_code(self.rooms)
                    room = self.rooms[code] = Room(code, 1, private, count)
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
                    self.leave(uid)
                    room = None
                elif action == "claim":
                    check(room.absent(room.host, now), "Ведущий снова на связи.")
                    room.host = seat
                elif action == "dismiss":
                    target = body.get("target")
                    check(room.host == seat and type(target) is int and room.absent(target, now),
                          "Игрок снова на связи или уже вышел.")
                    other = next(u for u, member in self.members.items() if member == (room.code, target))
                    self.leave(other)
                elif action == "places":
                    check(room.host == seat and room.phase == "lobby")
                    cards = clean_cards(body.get("cards"))
                    check(body.get("cards") == [] or len(cards) >= 5, "Нужно хотя бы пять мест.")
                    room.places = tuple(cards) or PLACES
                elif action == "settings":
                    check(room.host == seat and room.phase == "lobby")
                    room.count, _ = settings({**body, "private": room.private})
                else:
                    room.device_action(seat, action, body, now)
        if room:
            room.touched = now
            return {"room": room.view(seat, now), "places": room.places}
        return {"room": None, "rooms": [
            r.info() for r in reversed(self.rooms.values())
            if not r.private and r.phase == "lobby" and len(r.players) < LIMIT
        ]}


LOBBY = web.AppKey("spy_lobby", Lobby)


async def handle_spy(request):
    uid = require_user(request)
    body, name = await read_action(request, uid)
    try:
        # Keep transitions synchronous, including the personalized snapshot.
        data = request.app[LOBBY].request(uid, name, body, time.monotonic())
    except GameError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    room = data.get("room")
    return await room_response(request, uid, "spy", data, body,
                               waiting=room and room["phase"] == "lobby")


def register_routes(app):
    app.router.add_post("/api/spy/theme", generate)
    app[LOBBY] = Lobby()
    register_room_routes(app, "spy", handle_spy)
