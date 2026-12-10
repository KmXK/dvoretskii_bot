import asyncio

from aiohttp import web

from steward.api.auth import require_admin
from steward.logging.container_logs import SERVICES, read_events
from steward.logging.web_log import MAX_LINES, read_tail


def _limit(request: web.Request, default: str = "100") -> int:
    try:
        limit = int(request.query.get("limit", default))
        if not 1 <= limit <= MAX_LINES:
            raise ValueError
    except ValueError:
        raise web.HTTPBadRequest(reason=f"limit must be between 1 and {MAX_LINES}")
    return limit


async def handle_logs(request: web.Request):
    require_admin(request)
    output = request.query.get("format", "text")
    if output not in ("text", "json"):
        raise web.HTTPBadRequest(reason="unknown log format")
    service = request.query.get("container")
    if service is not None and service != "all" and service not in SERVICES:
        raise web.HTTPBadRequest(reason="unknown container")
    limit = _limit(request, "500" if output == "json" else "100")
    try:
        if output == "text" and service is None:
            tail = await asyncio.to_thread(read_tail, limit)
        else:
            events = await asyncio.to_thread(read_events, service or "all", limit)
            if output == "text":
                tail = "".join(f"{event['timestamp']} [{event['container']}] {event['message']}\n" for event in events)
    except OSError:
        raise web.HTTPServiceUnavailable(reason="bot log unavailable")
    require_admin(request)
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if output == "json":
        return web.json_response({"containers": SERVICES, "events": events}, headers=headers)
    return web.Response(text=tail, headers=headers)


def register_routes(app: web.Application) -> None:
    app.router.add_get("/api/admin/logs", handle_logs)
