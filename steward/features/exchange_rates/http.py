"""HTTP endpoints for exchange_rates."""
from aiohttp import web

from steward.features.exchange_rates.service import exchange_rate


async def handle_exchange(request: web.Request):
    from_currency = request.query.get("from", "BYN").upper()
    to_currency = request.query.get("to", "").upper()
    try:
        amount = float(request.query.get("amount", "1"))
    except ValueError:
        return web.json_response({"error": "invalid amount"}, status=400)

    if not to_currency:
        return web.json_response({"error": "to currency required"}, status=400)

    if from_currency == to_currency:
        return web.json_response({"result": amount, "from": from_currency, "to": to_currency})

    rate = await exchange_rate(from_currency, to_currency)
    if rate is not None:
        return web.json_response({
            "result": round(rate * amount, 6), "rate": round(rate, 6),
            "from": from_currency, "to": to_currency, "amount": amount,
        })

    return web.json_response({"error": f"Конвертация {from_currency} → {to_currency} невозможна"}, status=404)


def register_routes(app):
    app.router.add_get("/api/exchange", handle_exchange)
