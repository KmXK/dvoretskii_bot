"""HTTP endpoints for boardgames."""

from aiohttp import web

from steward.framework import text as tg_text
from steward.framework.invitations import RoomInvitations

from steward.boardgames.room_manager import boardgames_ws_handler

INVITATIONS = web.AppKey("boardgames_invitations", RoomInvitations)


async def handle_boardgame_invite(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    chat_ids = body.get("chatIds", [])
    room_name = str(body.get("roomName", "Board Room"))
    room_id = str(body.get("roomId", ""))
    game_type = str(body.get("gameType", "chess"))
    player_count = int(body.get("playerCount", 1))
    spectator_count = int(body.get("spectatorCount", 0))
    creator_name = str(body.get("creatorName", "Someone"))

    if not chat_ids or not room_id:
        return web.json_response({"error": "chatIds and roomId required"}, status=400)

    game_label = "Шахматы" if game_type == "chess" else "Шашки"

    text = tg_text.join(
        "♟️ ", tg_text.bold(f"{game_label} — {room_name}"), "\n\n",
        f"👤 {creator_name} приглашает в матч\n"
        f"👥 Игроков: {player_count} · 👀 Зрителей: {spectator_count}",
    )

    count = await request.app[INVITATIONS].send(room_id, chat_ids, text)
    return web.json_response({"sent": count})


async def handle_boardgame_invite_update(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    room_id = str(body.get("roomId", ""))
    room_name = str(body.get("roomName", "Board Room"))
    game_type = str(body.get("gameType", "chess"))
    player_count = int(body.get("playerCount", 1))
    spectator_count = int(body.get("spectatorCount", 0))

    game_label = "Шахматы" if game_type == "chess" else "Шашки"

    text = tg_text.join(
        "♟️ ", tg_text.bold(f"{game_label} — {room_name}"), "\n\n",
        f"👥 Игроков: {player_count}\n"
        f"👀 Зрителей: {spectator_count}\n"
        f"{'🟢 Есть места' if player_count < 2 else '🔴 Идёт матч'}",
    )

    count = await request.app[INVITATIONS].update(room_id, text)
    return web.json_response({"updated": count})


async def handle_boardgame_invite_delete(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    room_id = str(body.get("roomId", ""))

    count = await request.app[INVITATIONS].delete(room_id)
    return web.json_response({"deleted": count})


def register_routes(app):
    app[INVITATIONS] = RoomInvitations(app.get("bot"), "🎮 Войти в матч")
    app.router.add_post("/api/boardgames/invite", handle_boardgame_invite)
    app.router.add_post("/api/boardgames/invite/update", handle_boardgame_invite_update)
    app.router.add_post("/api/boardgames/invite/delete", handle_boardgame_invite_delete)
    app.router.add_get("/ws/boardgames", boardgames_ws_handler)
