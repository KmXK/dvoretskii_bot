"""Mini App time lookup."""
from dataclasses import asdict

from aiohttp import web

from steward.features.timezone.service import (
    CITY_TIMEZONES,
    OFFSET_RE,
    time_by_city,
    time_by_offset,
    utc_now,
)


async def handle_timezone(request: web.Request):
    query = request.query.get("query", "").strip()
    if not query:
        return web.json_response(asdict(utc_now()))

    if OFFSET_RE.fullmatch(query):
        result = time_by_offset(query)
        if result is None:
            return web.json_response({"error": "Некорректное смещение (от -12 до +14)"}, status=400)
        return web.json_response(asdict(result))

    result = time_by_city(query)
    if result is None:
        return web.json_response({"error": f"Город «{query}» не найден"}, status=404)
    return web.json_response(asdict(result))


TIMEZONE_CITIES = list(CITY_TIMEZONES.keys())


async def handle_timezone_cities(request: web.Request):
    return web.json_response(TIMEZONE_CITIES)


def register_routes(app):
    app.router.add_get("/api/timezone", handle_timezone)
    app.router.add_get("/api/timezone/cities", handle_timezone_cities)
