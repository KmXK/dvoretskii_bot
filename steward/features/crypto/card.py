import json
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .market import COINS, LABELS, Snapshot


@lru_cache(maxsize=1)
def widget_html() -> str:
    return Path(__file__).with_name("widget.html").read_text(encoding="utf-8")


def widget_state(snapshot: Snapshot, period: str) -> dict[str, str]:
    # Telegram allows 1024 UTF-8 bytes per field. The short windows travel
    # together, the month separately. Both are edited in one Bot API call.
    public = {"symbol": snapshot.symbol, "name": COINS[snapshot.symbol],
              "at": snapshot.at, "initial": period,
              "1d": asdict(snapshot.series["1d"]), "7d": asdict(snapshot.series["7d"])}
    return {key: json.dumps(value, separators=(",", ":"), allow_nan=False)
            for key, value in (("public_data", public), ("chat_data", asdict(snapshot.series["30d"])))}


def price(value: float) -> str:
    whole, fraction = f"{value:,.8f}".split(".")
    return whole.replace(",", " ") + "," + fraction.rstrip("0").ljust(2, "0")


def clock(timestamp: int, fmt: str = "%d.%m %H:%M") -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime(fmt)


def caption(snapshot: Snapshot, period: str) -> str:
    prices = snapshot.series[period].prices
    change = (prices[-1] / prices[0] - 1) * 100
    return (f"{COINS[snapshot.symbol]} · {snapshot.symbol}/USDT · {LABELS[period]}\n"
            f"{price(prices[-1])} USDT ({change:+.2f}%) · Binance · {clock(snapshot.at)} UTC")


def render_photo(snapshot: Snapshot, period: str) -> bytes:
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
    label(836, 43, LABELS[period], 22, muted, anchor="rt")
    label(44, 86, price(prices[-1]), 54, "white", strong=True)
    change = (prices[-1] / prices[0] - 1) * 100
    label(836, 104, f"{change:+.2f}%", 32, "#1DB954" if change >= 0 else "#FB7185", strong=True, anchor="rt")

    left, top, right, bottom = 46, 176, 832, 322
    low, high = series.low, series.high
    points = []
    for index, value in enumerate(prices):
        stamp = snapshot.at if index == len(prices) - 1 else series.start + index * series.step
        x = left + (right - left) * (stamp - series.start) / (snapshot.at - series.start)
        fraction = (value - low) / (high - low) if high > low else 0.5
        y = bottom - (bottom - top) * fraction
        points.append((x, y))
    draw.polygon([*points, (right, bottom + 8), (left, bottom + 8)], fill="#29283E")
    for y in (top, (top + bottom) // 2, bottom):
        draw.line((left, y, right, y), fill="#383C4A")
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
