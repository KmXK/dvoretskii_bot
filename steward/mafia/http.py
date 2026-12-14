import asyncio
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.party.http import read_action, register_room_routes, room_response
from .portraits import Collections, portrait
from .roles import catalog
from .room import RoomError, Rooms

ROOMS = web.AppKey("mafia", Rooms)
COLLECTIONS = web.AppKey("mafia_collections", Collections)
PRIVATE = {"Cache-Control": "no-store"}


async def handle_mafia(request):
    uid = require_user(request)
    body, name = await read_action(request, uid, 32)
    collections = request.app[COLLECTIONS]
    try:
        if request.path == "/api/mafia/deck":
            images = (await collections.update(uid, body) if body is not None
                      else await asyncio.to_thread(collections.read, uid))
            return web.json_response(images, headers=PRIVATE)
        action = body.get("action") if body else None
        collection = await asyncio.to_thread(collections.read, uid) if action == "offer" else None
        image = None
        if action == "add" and body.get("image") is not None:
            image = await asyncio.to_thread(portrait, body["image"])
        room = request.app[ROOMS].request(uid, name, body, time.monotonic(),
                                          collection=collection, image=image)
    except RoomError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    if (request.path == "/api/mafia" and room and body is None and "rules" not in request.query
            and request.query.get("since") == f'{room["code"]}-{room["version"]}'):
        return web.json_response({"unchanged": True}, headers=PRIVATE)
    data = {"room": room}
    if "rules" in request.query:
        data["rules"] = catalog()
    return await room_response(request, uid, "mafia", data, body,
                               waiting=room and not room["dealt"])


def register_routes(app):
    app[ROOMS] = Rooms()
    app[COLLECTIONS] = Collections()
    app.router.add_get("/api/mafia/deck", handle_mafia)
    app.router.add_post("/api/mafia/deck", handle_mafia)
    register_room_routes(app, "mafia", handle_mafia)
