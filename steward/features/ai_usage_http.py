import asyncio
import sqlite3

from aiohttp import web

from steward.api.auth import require_admin
from steward.data.split_storage import database_directory
from steward.metrics.ai_usage import DIMENSIONS, report


async def usage(request):
    require_admin(request)
    days = request.query.get("days", "7")
    if days not in {"1", "7", "30", "90", "180"}:
        raise web.HTTPBadRequest(reason="invalid period")
    filters = {k: request.query[k] for k in DIMENSIONS if request.query.get(k)}
    try:
        data = await asyncio.to_thread(report, database_directory() / "ai-usage.sqlite3", int(days), filters)
    except (OSError, sqlite3.Error):
        raise web.HTTPServiceUnavailable(reason="usage unavailable") from None
    require_admin(request)
    db = request.app["repository"].db
    users = {str(u.id): ("@" + u.username if u.username else u.first_name) for u in db.users}
    chats = {str(c.id): c.name for c in db.chats}
    for key, names in (("actor", users), ("chat", {**users, **chats})):
        for row in data["groups"].get(key, []):
            row["title"] = names.get(row["name"])
    return web.json_response(data, headers={"Cache-Control": "no-store"})


def register_routes(app):
    app.router.add_get("/api/admin/ai-usage", usage)
