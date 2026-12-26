import time

from aiohttp import web

from steward.alias_game.game import GameError
from steward.alias_game.http import Lobby
from steward.api.auth import require_user
from steward.party.http import read_action, register_room_routes, room_response
from steward.party.themes import generate
from .game import Crocodile


class Tables(Lobby):
    room_type = Crocodile


LOBBY = web.AppKey("crocodile", Tables)


async def handle(request):
    uid = require_user(request)
    body, name = await read_action(request, uid)
    try:
        room = request.app[LOBBY].request(uid, name, body, {}, time.monotonic())
    except GameError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    return await room_response(request, uid, "crocodile", {"room": room}, body,
                               waiting=room and room["phase"] == "lobby")


def register_routes(app):
    app[LOBBY] = Tables()
    app.router.add_post("/api/crocodile/theme", generate)
    register_room_routes(app, "crocodile", handle)
