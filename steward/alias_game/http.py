import asyncio
from collections import OrderedDict
import secrets
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.helpers.webapp import get_webapp_deep_link
from .game import GameError, Room, check, pack_from
from .packs import PACKS


class Lobby:
    def __init__(self):
        self.rooms = {}
        self.members = {}
        self.histories = OrderedDict()
        self.pack_lock = asyncio.Lock()

    def request(self, uid, name, body, library, now):
        expired = [c for c, r in self.rooms.items() if now - max(r.seen.values()) > 3600]
        if expired:
            for code in expired:
                del self.rooms[code]
            self.members = {u: m for u, m in self.members.items() if m[0] in self.rooms}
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
                    while True:
                        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
                        if code not in self.rooms:
                            break
                    room = Room(code, selected)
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
        return room.view(seat, now) if room else None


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
            user = next((u for u in repo.db.users if u.id == uid), None)
            name = ((user.first_name or user.username) if user else None) or "Игрок"
    try:
        lobby = request.app[LOBBY]
        library = repo.db.alias_packs.get(str(uid), {})
        if request.path.endswith("/packs"):
            if body is not None:
                async with lobby.pack_lock:
                    library = await update_library(repo, str(uid), body)
            data = dict(builtins=PACKS, library=library)
        else:
            room = lobby.request(uid, name[:28], body, library, time.monotonic())
            data = {"room": room}
            if request.app.get("bot") and room and room["phase"] == "lobby":
                data["invite"] = get_webapp_deep_link(request.app["bot"], "alias_" + room["code"])
    except GameError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    return web.json_response(data, headers={"Cache-Control": "no-store"})


def register_routes(app):
    app[LOBBY] = Lobby()
    for path in ("/api/alias", "/api/alias/packs"):
        app.router.add_get(path, handle)
        app.router.add_post(path, handle)
