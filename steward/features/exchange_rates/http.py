"""HTTP endpoints for exchange_rates."""
from aiohttp import web

from steward.features.exchange_rates.service import RateUnavailable, convert_amount


async def handle_exchange(request: web.Request):
    try:
        amount = float(request.query.get("amount", "1"))
    except ValueError:
        return web.json_response({"error": "invalid amount"}, status=400)

    if not request.query.get("to"):
        return web.json_response({"error": "to currency required"}, status=400)
    try:
        data = await convert_amount(request.query.get("from", "BYN"), request.query["to"], amount)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=404 if isinstance(exc, RateUnavailable) else 400)
    data["result"] = round(data["result"], 6)
    data["rate"] = round(data["rate"], 6)
    return web.json_response(data)


def register_routes(app):
    app.router.add_get("/api/exchange", handle_exchange)
