"""Tradable spot markets and their human-readable asset names."""
import asyncio

import aiohttp
from async_lru import alru_cache

from .market import COINS, MarketUnavailable


def build_catalog(markets, assets):
    names = {row["assetCode"]: row["assetName"] for row in assets if row.get("assetName")}
    pairs = {}
    for market in markets:
        base, quote = market["baseAsset"], market["quoteAsset"]
        if (market["status"] == "TRADING" and market["isSpotTradingAllowed"]
                and base.isalnum() and quote.isalnum() and market["symbol"] == base + quote):
            pairs.setdefault(base, []).append(quote)
    used = set(pairs).union(*pairs.values())
    return {"pairs": pairs, "names": {s: names.get(s) or COINS.get(s, s) for s in used}}


@alru_cache(maxsize=1, ttl=900)
async def catalog():
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
        async def read(url):
            async with session.get(url) as response:
                response.raise_for_status()
                return await response.json(content_type=None)
        try:
            markets, assets = await asyncio.gather(
                read("https://data-api.binance.vision/api/v3/exchangeInfo?showPermissionSets=false"),
                read("https://www.binance.com/bapi/asset/v2/public/asset/asset/get-all-asset"),
            )
            result = build_catalog(markets["symbols"], assets["data"])
            if not result["pairs"]:
                raise ValueError
            return result
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as error:
            raise MarketUnavailable("Не удалось загрузить каталог Binance. Попробуйте ещё раз.") from error
