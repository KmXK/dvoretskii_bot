import math
import time
from dataclasses import dataclass

import aiohttp
from async_lru import alru_cache


COINS = {
    "BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "GRAM": "Gram",
    "BNB": "BNB", "XRP": "XRP", "DOGE": "Dogecoin",
}
# Window in hours and distance between chart samples in hours.
WINDOWS = {"1d": (24, 1), "7d": (168, 6), "30d": (720, 24)}
LABELS = {"1d": "24 часа", "7d": "7 дней", "30d": "30 дней"}


class MarketUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Series:
    start: int
    step: int
    prices: list[float]
    low: float
    high: float


@dataclass(frozen=True)
class Snapshot:
    symbol: str
    at: int
    series: dict[str, Series]


def parse_klines(symbol: str, rows: list, at: int) -> Snapshot:
    # Each window includes the open hourly candle. Its last price belongs to
    # the observation time, not the candle's scheduled close in the future.
    try:
        if not isinstance(rows, list) or len(rows) != WINDOWS["30d"][0]:
            raise ValueError("incomplete history")
        candles = []
        last_hour = at // 3600 * 3600
        for index, row in enumerate(rows):
            start = last_hour - (len(rows) - index - 1) * 3600
            if row[0] != start * 1000:
                raise ValueError("stale or discontinuous history")
            opening, high, low, close = map(float, row[1:5])
            ordered = 0 < low <= min(opening, close) <= max(opening, close) <= high
            if not ordered or not all(map(math.isfinite, (opening, high, low, close))):
                raise ValueError("invalid candle")
            candles.append((start, opening, high, low, close))
    except (TypeError, ValueError, IndexError, KeyError) as error:
        raise MarketUnavailable("Некорректная история Binance") from error

    series = {}
    for period, (hours, stride) in WINDOWS.items():
        window = candles[-hours:]
        prices = [window[0][1], *(row[4] for row in window[stride - 1:-1:stride])]
        prices.append(window[-1][4])
        series[period] = Series(window[0][0], stride * 3600, prices,
                                min(row[3] for row in window), max(row[2] for row in window))
    return Snapshot(symbol, at, series)


@alru_cache(maxsize=len(COINS), ttl=30)
async def fetch_snapshot(symbol: str) -> Snapshot:
    at_ms = time.time_ns() // 1_000_000
    params = {"symbol": symbol + "USDT", "interval": "1h",
              "limit": WINDOWS["30d"][0], "endTime": at_ms}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as session:
            async with session.get("https://data-api.binance.vision/api/v3/klines", params=params) as response:
                response.raise_for_status()
                rows = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as error:
        raise MarketUnavailable("Binance недоступна") from error
    return parse_klines(symbol, rows, at_ms // 1000)
