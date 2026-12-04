from dataclasses import asdict

from aiohttp import web
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.features.crypto import CryptoFeature
from steward.features.crypto.catalog import catalog
from steward.features.crypto.market import MarketUnavailable


async def chart_search(request):
    user = require_user(request)
    chat_id = int(request.match_info["chat"])
    token = request.match_info["card"]
    repo, bot = request.app["repository"], request.app["bot"]
    if chat_id > 0 and chat_id != user:
        raise web.HTTPForbidden()
    settings = next((s for s in repo.db.chat_settings if s.chat_id == chat_id), None)
    if not settings or not repo.is_capability_enabled(chat_id, CryptoFeature):
        raise web.HTTPNotFound()
    message_id = next((int(mid) for mid, ref in settings.crypto_cards.items() if ref == token), None)
    if not message_id:
        raise web.HTTPNotFound()
    if chat_id < 0:
        try:
            member = await bot.get_chat_member(chat_id, user)
        except TelegramError:
            raise web.HTTPForbidden()
        if member.status not in {"creator", "administrator", "member"} and not getattr(member, "is_member", False):
            raise web.HTTPForbidden()
    try:
        markets = await catalog()
        if request.method == "GET":
            return web.json_response({**markets, "choice": asdict(settings.crypto)})
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(reason="Expected JSON")
        if not isinstance(data, dict) or not isinstance(data.get("value"), str):
            raise web.HTTPBadRequest(reason="Invalid selection")
        field, value = data.get("field"), data["value"]
        if field == "pair":
            base, _, quote = value.partition("/")
            if quote not in markets["pairs"].get(base, ()):
                raise web.HTTPBadRequest(reason="Unknown market")
            changes = {"symbol": base, "quote": quote}
        elif field in ("symbol", "quote", "add", "remove") and (
                value in markets["names"] or (field == "remove" and value in settings.crypto.comparisons)):
            changes = {field: value}
        else:
            raise web.HTTPBadRequest(reason="Unknown asset")
        feature = next(h for h in request.app["handlers"] if isinstance(h, CryptoFeature))
        choice = await feature.apply_search(bot, chat_id, message_id, token, changes)
        return web.json_response({"choice": asdict(choice)})
    except MarketUnavailable as error:
        return web.json_response({"error": str(error)}, status=422 if request.method == "POST" else 503)
    except TelegramError:
        return web.json_response({"error": "Telegram не смог обновить сообщение. Откройте свежий график через /crypto."}, status=502)


def register_routes(app):
    path = r"/api/crypto/{chat:-?\d+}/{card:[wp][a-f0-9]{24}}"
    app.router.add_get(path, chart_search)
    app.router.add_post(path, chart_search)
