"""HTTP endpoints for link."""
import logging
from os import environ

from aiohttp import web

from steward.api.auth import session_user_id

logger = logging.getLogger(__name__)


async def handle_shorten(request: web.Request):
    """Короткая ссылка для шаринга. Сокращаем только ссылки на свой домен."""
    viewer_id = session_user_id(request)
    if viewer_id is None:
        return web.json_response({"error": "unauthorized"}, status=401)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid json"}, status=400)
    url = str(body.get("url", ""))
    web_app_url = environ.get("WEB_APP_URL", "").rstrip("/")
    if not web_app_url or not (url == web_app_url or url.startswith(web_app_url + "/")):
        return web.json_response({"error": "only own links"}, status=400)

    from steward.helpers.limiter import Duration, check_limit
    from steward.helpers.shortener import ShortenerNotConfigured, shorten_url

    try:
        check_limit("shorten_api_per_user", 3, 30 * Duration.SECOND, name=str(viewer_id))
    except Exception:
        return web.json_response({"error": "rate limited"}, status=429)
    try:
        short = await shorten_url(url)
    except ShortenerNotConfigured:
        return web.json_response({"error": "shortener is not configured"}, status=503)
    except Exception:
        logger.exception("shorten failed")
        return web.json_response({"error": "shortener failed"}, status=502)
    return web.json_response({"short": short})


def register_routes(app):
    app.router.add_post("/api/shorten", handle_shorten)
