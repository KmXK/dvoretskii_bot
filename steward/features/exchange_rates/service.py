"""Provider fallback shared by /exchange and the Mini App converter."""
import re
from math import isfinite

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


class RateUnavailable(ValueError):
    pass


async def convert_amount(source: str, target: str, amount: float) -> dict:
    source, target = source.strip().upper(), target.strip().upper()
    if not all(re.fullmatch(r"[A-Z]{1,16}", code) for code in (source, target)):
        raise ValueError("Укажи коды валют латиницей")
    if not isfinite(amount) or amount < 0:
        raise ValueError("Некорректная сумма")
    rate = 1.0 if source == target else await exchange_rate(source, target)
    if rate is None or rate <= 0 or not isfinite(rate * amount):
        raise RateUnavailable(f"Конвертация {source} в {target} невозможна")
    return {"from": source, "to": target, "amount": amount, "rate": rate, "result": rate * amount}
