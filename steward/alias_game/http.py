import asyncio
from collections import OrderedDict
import secrets
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.party.themes import generate
from steward.party.rooms import expire_seated_rooms, new_code
from steward.party.http import read_action, register_room_routes, room_response
from .game import GameError, Room, check, pack_from
from .packs import PACKS


class Lobby:
    room_type = Room

    def __init__(self):
        self.rooms = {}
        self.members = {}
        self.histories = OrderedDict()
        self.pack_lock = asyncio.Lock()

    def request(self, uid, name, body, library, now):
        expire_seated_rooms(self.rooms, self.members, now)
        code, seat = self.members.get(uid, (None, None))
        room = self.rooms.get(code)
        if room:
            room.seen[seat] = now
            room.tick(now)
        if body is not None:
            action = body.get("action")
            if action in ("create", "join"):
                check(not room, "Вы уже в комнате.")
                if action == "create":
                    selected = body.get("selected", ["warmup"])
                    code = new_code(self.rooms)
                    room = self.room_type(code, selected)
                else:
                    code = str(body.get("code", "")).strip().upper()
                    room = self.rooms.get(code)
                    check(room, "Комната не найдена. Проверьте код.")
                history = self.histories.get(uid, {})
                seat = room.add(name, now, history=history)
                self.histories[uid] = history
                self.histories.move_to_end(uid)
                if len(self.histories) > 128:
                    self.histories.popitem(last=False)
                room.stage += 1
                self.rooms[code] = room
                self.members[uid] = (code, seat)
            else:
                check(room and body.get("code") == code, "Вы уже вышли из комнаты.")
                if action == "dismiss":
                    target = body.get("id")
                    check(room.phase == "lobby" and seat == room.host and room.stage == body.get("stage"))
                    check(type(target) is int and target in room.seen and now - room.seen[target] > 12)
                    room.leave(target)
                    self.members = {u: m for u, m in self.members.items() if m != (code, target)}
                elif action == "leave":
                    room.leave(seat)
                    del self.members[uid]
                    if not room.seen:
                        del self.rooms[code]
                    room = None
                else:
                    room.play(seat, body, library, now)
        if room:
            room.touched = now
            return room.view(seat, now)
        return None


LOBBY = web.AppKey("alias_game", Lobby)


async def update_library(repo, owner, body):
    books = repo.db.alias_packs
    library = books.get(owner, {})
    updated = library.copy()
    key = body.get("id")
    if body.get("action") == "delete":
        check(isinstance(key, str) and key in library)
        del updated[key]
    else:
        check(body.get("action") == "save")
        if key is None:
            check(len(library) < 20, "Можно хранить до 20 паков.")
            key = secrets.token_hex(8)
        else:
            check(isinstance(key, str) and key in library)
        updated[key] = pack_from(body)
    books[owner] = updated
    try:
        await repo.save()
    except Exception:
        books[owner] = library
        raise
    return updated


async def handle(request):
    uid = require_user(request)
    repo = request.app["repository"]
    body, name = await read_action(request, uid)
    try:
        lobby = request.app[LOBBY]
        library = repo.db.alias_packs.get(str(uid), {})
        if request.path.endswith("/packs"):
            if body is not None:
                async with lobby.pack_lock:
                    library = await update_library(repo, str(uid), body)
            return web.json_response(dict(builtins=PACKS, library=library), headers={"Cache-Control": "no-store"})
        room = lobby.request(uid, name, body, library, time.monotonic())
    except GameError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    return await room_response(request, uid, "alias", {"room": room}, body,
                               waiting=room and room["phase"] == "lobby")


def register_routes(app):
    app.router.add_post("/api/alias/theme", generate)
    app[LOBBY] = Lobby()
    app.router.add_get("/api/alias/packs", handle)
    app.router.add_post("/api/alias/packs", handle)
    register_room_routes(app, "alias", handle)
