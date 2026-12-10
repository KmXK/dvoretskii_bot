import asyncio

from aiohttp import web

from steward.api.auth import ADMIN_LOGS_PATH, require_admin
from steward.logging.web_log import MAX_LINES, read_tail


async def handle_logs(request: web.Request):
    require_admin(request)
    try:
        limit = int(request.query.get("limit", "100"))
        if not 1 <= limit <= MAX_LINES:
            raise ValueError
    except ValueError:
        raise web.HTTPBadRequest(reason=f"limit must be between 1 and {MAX_LINES}")
    try:
        tail = await asyncio.to_thread(read_tail, limit)
    except OSError:
        raise web.HTTPServiceUnavailable(reason="bot log unavailable")
    return web.Response(text=tail, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


def register_routes(app: web.Application) -> None:
    app.router.add_get(ADMIN_LOGS_PATH, handle_logs)
