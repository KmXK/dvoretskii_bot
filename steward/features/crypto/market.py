import asyncio
import math
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from steward.data.models.chat_settings import CryptoPreferences

import aiohttp
from async_lru import alru_cache


COINS = {
    "BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "GRAM": "Gram",
    "BNB": "BNB", "XRP": "XRP", "DOGE": "Dogecoin",
}
# Window in hours and distance between chart samples in hours.
WINDOWS = {"1d": (24, 1), "7d": (168, 6), "30d": (720, 24)}
STYLES = {"line": "Линия", "candles": "Свечи"}
LABELS = {"1d": "24 часа", "7d": "7 дней", "30d": "30 дней", "1y": "365 дней"}


class MarketUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Series:
    start: int
    step: int
    # Each tuple is (open, high, low, close), in chronological order.
    bars: list[tuple[float, float, float, float]]

    @property
    def prices(self) -> list[float]:
        return [self.bars[0][0], *(bar[3] for bar in self.bars)]

    @property
    def low(self) -> float:
        return min(bar[2] for bar in self.bars)

    @property
    def high(self) -> float:
        return max(bar[1] for bar in self.bars)


@dataclass(frozen=True)
class Snapshot:
    symbol: str
    at: int
    series: dict[str, Series]
    comparisons: dict[str, Series] = field(default_factory=dict)
    quote: str = "USDT"
    name: str = ""

    @property
    def display_name(self) -> str:
        return self.name or COINS.get(self.symbol, self.symbol)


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
        # Align the bars to exchange boundaries in UTC. Only the last is open.
        step = stride * 3600
        start = at // step * step - (hours // stride - 1) * step
        window = candles[(start - candles[0][0]) // 3600:]
        bars = []
        for offset in range(0, len(window), stride):
            chunk = window[offset:offset + stride]
            bars.append((chunk[0][1], max(c[2] for c in chunk),
                         min(c[3] for c in chunk), chunk[-1][4]))
        series[period] = Series(start, step, bars)
    return Snapshot(symbol, at, series)


@alru_cache(maxsize=len(COINS), ttl=30)
async def fetch_snapshot(symbol: str) -> Snapshot:
    at_ms = time.time_ns() // 1_000_000
    params = {"symbol": symbol + "USDT", "interval": "1h",
              "limit": WINDOWS["30d"][0], "endTime": at_ms}
    rows = await _request_klines(params)
    return parse_klines(symbol, rows, at_ms // 1000)


async def _request_klines(params):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as session:
            async with session.get("https://data-api.binance.vision/api/v3/klines", params=params) as response:
                response.raise_for_status()
                return await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as error:
        raise MarketUnavailable("Binance недоступна") from error


def date_range(first: str, last: str) -> dict[str, str]:
    def parse(value):
        for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
        raise ValueError("Введите даты в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.")

    start, end = parse(first), parse(last)
    if start > end:
        raise ValueError("Конец периода должен быть в день начала или позже.")
    if end > datetime.now(timezone.utc).date():
        raise ValueError("Конец периода не может быть в будущем (UTC).")
    return {"period": "custom", "date_from": start.isoformat(), "date_to": end.isoformat()}


def _midnight(value: str) -> int:
    return int(datetime.combine(date.fromisoformat(value), datetime.min.time(), timezone.utc).timestamp())


@alru_cache(maxsize=128, ttl=300)
async def fetch_window(symbol: str, start: int, end: int, interval: str, unit: int, quote: str = "USDT") -> Series:
    """Fetch [start, end) using uniform exchange candles, including long histories."""
    count = (end - start + unit - 1) // unit
    stride = max(1, (count + 29) // 30)
    bars = []
    offset = 0
    while offset < count:
        limit = min(1000, count - offset)
        rows = await _request_klines({
            "symbol": symbol + quote, "interval": interval, "limit": limit,
            "startTime": (start + offset * unit) * 1000, "endTime": end * 1000 - 1,
        })
        if not isinstance(rows, list) or len(rows) != limit:
            raise MarketUnavailable(f"У Binance нет полной истории {symbol}/{quote} за этот период.")
        for row in rows:
            try:
                if row[0] != (start + offset * unit) * 1000:
                    raise ValueError
                op, hi, lo, cl = map(float, row[1:5])
                if not (all(map(math.isfinite, (op, hi, lo, cl))) and
                        0 < lo <= min(op, cl) <= max(op, cl) <= hi):
                    raise ValueError
            except (TypeError, ValueError, IndexError, KeyError) as error:
                raise MarketUnavailable(f"В истории {symbol}/{quote} есть пропуски.") from error
            if offset % stride == 0:
                bars.append((op, hi, lo, cl))
            else:
                first, high, low, _ = bars[-1]
                bars[-1] = (first, max(high, hi), min(low, lo), cl)
            offset += 1
    return Series(start, stride * unit, bars)


async def fetch_selected(choice: CryptoPreferences) -> Snapshot:
    now = int(time.time())
    # One boundary for all lines and for the cache across independent requests.
    at = now - now % 30
    if choice.period == "custom":
        start = _midnight(choice.date_from)
        until = _midnight(choice.date_to) + 86400
        end = min(until, max(at, start + 1))
        interval, unit = ("1h", 3600) if until - start <= 32 * 86400 else ("1d", 86400)
    elif choice.period == "1y":
        unit, interval = 86400, "1d"
        start = at // unit * unit - 364 * unit
        end = at + 1
    else:
        hours, stride = WINDOWS[choice.period]
        unit = stride * 3600
        start = at // unit * unit - (hours // stride - 1) * unit
        end = at + 1
        interval = {1: "1h", 6: "6h", 24: "1d"}[stride]
    symbols = [choice.symbol, *choice.comparisons]
    series = await asyncio.gather(*(fetch_window(s, start, end, interval, unit, choice.quote) for s in symbols))
    return Snapshot(choice.symbol, max(start, end - 1), {choice.period: series[0]},
                    dict(zip(symbols[1:], series[1:])), choice.quote)


def period_label(snapshot: Snapshot, period: str) -> str:
    if period in LABELS:
        return LABELS[period]
    def day(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%d.%m.%Y")
    return f"{day(snapshot.series[period].start)} – {day(snapshot.at)}"


LINE_COLORS = ("#968dff", "#ecab45", "#32b5c5", "#db77b5", "#6db471", "#d57851", "#629fe2")


def comparison_scale(snapshot: Snapshot, period: str):
    """Express overlays in base-asset units, giving every series the same origin."""
    main = snapshot.series[period]
    origin = main.bars[0][0]
    lines = {symbol: [origin * (v / series.bars[0][0]) for v in series.prices]
             for symbol, series in snapshot.comparisons.items()}
    low = min([main.low, *(min(values) for values in lines.values())])
    high = max([main.high, *(max(values) for values in lines.values())])
    return low, high, lines
