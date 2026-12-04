import json
from base64 import b64encode
from struct import pack
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .market import COINS, LABELS, STYLES, Series, Snapshot


@lru_cache(maxsize=1)
def widget_html() -> str:
    return Path(__file__).with_name("widget.html").read_text(encoding="utf-8")


def widget_state(snapshot: Snapshot, period: str, style: str) -> dict[str, str]:
    series = snapshot.series[period]
    # Two double-precision prices per candle in each field leave room for the
    # metadata within Telegram's two 1024-byte limits, even for 30 daily bars.
    def column_pair(left, right):
        return b64encode(b"".join(pack(">dd", bar[left], bar[right])
                                  for bar in series.bars)).decode("ascii")

    public = {"symbol": snapshot.symbol, "name": COINS[snapshot.symbol],
              "coins": list(COINS), "period": period, "style": style,
              "at": snapshot.at, "start": series.start, "step": series.step,
              "openClose": column_pair(0, 3)}
    return {"public_data": json.dumps(public, separators=(",", ":")),
            "chat_data": column_pair(1, 2)}


def legacy_widget_state(snapshot: Snapshot, period: str) -> dict[str, str]:
    # Telegram fixes the HTML when it sends a widget. Its old refresh button
    # must keep delivering the schema understood by that message.
    def window(series: Series):
        return {"start": series.start, "step": series.step, "prices": series.prices,
                "low": series.low, "high": series.high}

    public = {"symbol": snapshot.symbol, "name": COINS[snapshot.symbol],
              "at": snapshot.at, "initial": period,
              "1d": window(snapshot.series["1d"]), "7d": window(snapshot.series["7d"])}
    return {"public_data": json.dumps(public, separators=(",", ":")),
            "chat_data": json.dumps(window(snapshot.series["30d"]), separators=(",", ":"))}


def price(value: float) -> str:
    whole, fraction = f"{value:,.8f}".split(".")
    return whole.replace(",", " ") + "," + fraction.rstrip("0").ljust(2, "0")


def clock(timestamp: int, fmt: str = "%d.%m %H:%M") -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime(fmt)


def caption(snapshot: Snapshot, period: str, style: str = "line") -> str:
    prices = snapshot.series[period].prices
    change = (prices[-1] / prices[0] - 1) * 100
    return (f"{COINS[snapshot.symbol]} · {snapshot.symbol}/USDT · {LABELS[period]} · {STYLES[style]}\n"
            f"{price(prices[-1])} USDT ({change:+.2f}%) · Binance · {clock(snapshot.at)} UTC")


def render_photo(snapshot: Snapshot, period: str, style: str = "line") -> bytes:
    series = snapshot.series[period]
    prices = series.prices
    # Ink, card, border, muted, gold and indigo from web/src/index.css.
    image = Image.new("RGB", (880, 480), "#0C0D11")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 867, 467), radius=32, fill="#1C1F28", outline="#2A2E39", width=2)
    muted, gold, indigo = "#A4ACBB", "#F2B85A", "#897FFF"
    regular = "DejaVuSans.ttf"
    bold = str(Path(__file__).resolve().parents[3] / "assets/news/fonts/DejaVuSans-Bold.ttf")

    def label(x, y, text, size, color, *, strong=False, anchor="lt"):
        draw.text((x, y), text, font=ImageFont.truetype(bold if strong else regular, size),
                  fill=color, anchor=anchor)

    label(44, 42, f"{snapshot.symbol} / USDT", 25, gold, strong=True)
    label(836, 43, f"{STYLES[style]} · {LABELS[period]}", 22, muted, anchor="rt")
    label(44, 86, price(prices[-1]), 54, "white", strong=True)
    change = (prices[-1] / prices[0] - 1) * 100
    label(836, 104, f"{change:+.2f}%", 32, "#1DB954" if change >= 0 else "#FB7185", strong=True, anchor="rt")

    left, top, right, bottom = 46, 176, 832, 322
    low, high = series.low, series.high
    def ordinate(value):
        fraction = (value - low) / (high - low) if high > low else 0.5
        return bottom - (bottom - top) * fraction

    for y in (top, (top + bottom) // 2, bottom):
        draw.line((left, y, right, y), fill="#383C4A")
    if style == "candles":
        width = (right - left) / len(series.bars)
        for index, (opening, highest, lowest, close) in enumerate(series.bars):
            x = left + (index + 0.5) * width
            color = "#65D88D" if close >= opening else "#FB91A4"
            draw.line((x, ordinate(highest), x, ordinate(lowest)), fill=color, width=2)
            y1, y2 = sorted((ordinate(opening), ordinate(close)))
            draw.rectangle((x - width * .31, y1, x + width * .31, max(y1 + 2, y2)), fill=color)
    else:
        points = []
        for index, value in enumerate(prices):
            stamp = min(snapshot.at, series.start + index * series.step)
            x = left + (right - left) * (stamp - series.start) / (snapshot.at - series.start)
            points.append((x, ordinate(value)))
        draw.polygon([*points, (right, bottom + 8), (left, bottom + 8)], fill="#29283E")
        draw.line(points, fill=indigo, width=5, joint="curve")
        x, y = points[-1]
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=gold)
    label(left, 346, clock(series.start), 20, muted)
    label(right, 346, clock(snapshot.at) + " UTC", 20, muted, anchor="rt")
    draw.line((left, 388, right, 388), fill="#383C4A")
    label(left, 411, "Мин.  " + price(series.low), 23, "white")
    label(right, 411, "Макс.  " + price(series.high), 23, "white", anchor="rt")
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
