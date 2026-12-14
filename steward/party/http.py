"""Common HTTP boundary for party rooms. Never use client data to build an invitation."""
import asyncio
import json
import secrets

from aiohttp import web
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InlineQueryResultCachedPhoto
from telegram.error import TelegramError

from steward.framework.share import prepare_share, upload_share_image
from steward.helpers.webapp import get_webapp_deep_link
from . import TITLES
from .poster import render_invite

PRIVATE = {"Cache-Control": "no-store"}
EVENTS = {
    "create": "create", "join": "join", "leave": "leave", "close": "close",
    "start": "start", "deal": "start", "rematch": "rematch", "finish": "reset", "reset": "reset",
}


async def read_action(request, uid, name_limit=28):
    if request.method != "POST" or request.path.endswith("/invite"):
        return None, ""
    try:
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("action", ""), str):
            raise ValueError
    except ValueError:
        raise web.HTTPBadRequest(text=json.dumps({"error": "Проверьте запрос."}), content_type="application/json")
    name = ""
    if body.get("action") in ("create", "join"):
        user = next((u for u in request.app["repository"].db.users if u.id == uid), None)
        name = ((user.first_name or user.username) if user else None) or "Игрок"
    return body, name[:name_limit]


def record(app, game, event):
    metrics = app.get("metrics")
    if metrics and event:
        metrics.inc("party_events_total", {"game": game, "event": event})


async def room_response(request, uid, game, data, body, *, waiting):
    """Call after a successful action or a read of the authenticated user's room."""
    room = data.get("room")
    bot = request.app.get("bot")
    if room and waiting and bot:
        data["invite"] = get_webapp_deep_link(bot, f'{game}_{room["code"]}')
    if not request.path.endswith("/invite"):
        if body:
            record(request.app, game, EVENTS.get(body.get("action")))
        return web.json_response(data, headers=PRIVATE)

    if not room or not waiting or request.headers.get("X-Room-Code") != room["code"]:
        return web.json_response({"error": "Приглашение больше недоступно."}, status=409)
    code = room["code"]
    png = await asyncio.to_thread(render_invite, game, code)
    if request.method == "GET":
        record(request.app, game, "image")
        return web.Response(body=png, content_type="image/png", headers=PRIVATE)

    link = data.get("invite")
    if not link:
        return web.json_response({"error": "Telegram недоступен."}, status=503)
    try:
        file_id = await upload_share_image(bot, uid, png)
        result = InlineQueryResultCachedPhoto(
            id=secrets.token_urlsafe(16), photo_file_id=file_id,
            caption=f"{TITLES[game]} · Код комнаты {code}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Войти в комнату", url=link)]]),
        )
        prepared = await prepare_share(bot, uid, result)
    except TelegramError:
        record(request.app, game, "invite_error")
        return web.json_response({"error": "Не удалось подготовить приглашение."}, status=502)
    record(request.app, game, "invite_ready")
    return web.json_response({"prepared_message_id": prepared.id}, headers=PRIVATE)


def register_room_routes(app, game, handler):
    for suffix in ("", "/invite"):
        path = f"/api/{game}{suffix}"
        app.router.add_get(path, handler, allow_head=False)
        app.router.add_post(path, handler)
