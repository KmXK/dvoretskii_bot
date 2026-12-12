"""Mini App time lookup."""
from dataclasses import asdict

from aiohttp import web

from steward.features.timezone.service import CITY_TIMEZONES, UnknownCity, lookup_time


async def handle_timezone(request: web.Request):
    try:
        return web.json_response(asdict(lookup_time(request.query.get("query", ""))))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=404 if isinstance(exc, UnknownCity) else 400)


TIMEZONE_CITIES = list(CITY_TIMEZONES.keys())


async def handle_timezone_cities(request: web.Request):
    return web.json_response(TIMEZONE_CITIES)


def register_routes(app):
    app.router.add_get("/api/timezone", handle_timezone)
    app.router.add_get("/api/timezone/cities", handle_timezone_cities)
