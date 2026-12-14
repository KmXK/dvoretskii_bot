import asyncio
import time

from aiohttp import web

from steward.api.auth import require_user
from steward.helpers.webapp import get_webapp_deep_link
from .portraits import Collections, portrait
from .roles import catalog
from .room import RoomError, Rooms

ROOMS = web.AppKey("mafia", Rooms)
COLLECTIONS = web.AppKey("mafia_collections", Collections)
PRIVATE = {"Cache-Control": "no-store"}


async def handle_mafia(request):
    uid = require_user(request)
    body = None
    name = ""
    collections = request.app[COLLECTIONS]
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
        if request.path == "/api/mafia/deck":
            images = (await collections.update(uid, body) if body is not None
                      else await asyncio.to_thread(collections.read, uid))
            return web.json_response(images, headers=PRIVATE)
        action = body.get("action") if body else None
        collection = await asyncio.to_thread(collections.read, uid) if action == "offer" else None
        image = None
        if action == "add" and body.get("image") is not None:
            image = await asyncio.to_thread(portrait, body["image"])
        room = request.app[ROOMS].request(uid, name[:32], body, time.monotonic(),
                                          collection=collection, image=image)
    except RoomError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    if (room and body is None and "rules" not in request.query
            and request.query.get("since") == f'{room["code"]}-{room["version"]}'):
        return web.json_response({"unchanged": True}, headers=PRIVATE)
    data = {"room": room}
    if "rules" in request.query:
        data["rules"] = catalog()
    bot = request.app.get("bot")
    if bot and room and not room["dealt"]:
        data["invite"] = get_webapp_deep_link(bot, "mafia_" + room["code"])
    return web.json_response(data, headers=PRIVATE)


def register_routes(app):
    app[ROOMS] = Rooms()
    app[COLLECTIONS] = Collections()
    app.router.add_get("/api/mafia/deck", handle_mafia)
    app.router.add_post("/api/mafia/deck", handle_mafia)
    app.router.add_get("/api/mafia", handle_mafia)
    app.router.add_post("/api/mafia", handle_mafia)
