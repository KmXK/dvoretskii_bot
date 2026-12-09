"""Provider fallback shared by /exchange and the Mini App converter."""
from aiohttp import ClientError, ClientSession


async def exchange_rate(source: str, target: str) -> float | None:
    symbol = ("USDT" if source == "USD" else source) + ("USDT" if target == "USD" else target)
    providers = (
        ("https://api.coinbase.com/v2/exchange-rates", {"currency": source}, lambda data: data["data"]["rates"][target]),
        ("https://data-api.binance.vision/api/v3/avgPrice", {"symbol": symbol}, lambda data: data["price"]),
    )
    async with ClientSession() as session:
        for url, params, extract in providers:
            try:
                async with session.get(url, params=params) as response:
                    return float(extract(await response.json()))
            except (ArithmeticError, KeyError, TypeError, ValueError, OSError, ClientError, TimeoutError):
                continue
    return None
