import json
from base64 import b64encode
from struct import pack
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .market import COINS, STYLES, Series, Snapshot, LINE_COLORS, comparison_scale, period_label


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

    public = {"symbol": snapshot.symbol, "name": snapshot.display_name,
              "coins": list(COINS), "period": period, "style": style,
              "at": snapshot.at, "start": series.start, "step": series.step,
              "openClose": column_pair(0, 3)}
    return {"public_data": json.dumps(public, ensure_ascii=False, separators=(",", ":")),
            "chat_data": column_pair(1, 2)}


def chart_widget_state(snapshot: Snapshot, period: str, style: str) -> dict[str, str]:
    series = snapshot.series[period]
    low, high, lines = comparison_scale(snapshot, period)
    binary = bytearray().join(pack(">dddd", *bar) for bar in series.bars)
    legend = []
    for symbol, values in lines.items():
        # Overlays only need plot coordinates (256 levels for a 100px plot).
        # Primary OHLC and the legend's actual returns retain their precision.
        binary.extend(round(255 * (v - low) / (high - low)) if high > low else 128 for v in values)
        legend.append([symbol, round(100 * (values[-1] / values[0] - 1), 2)])
    encoded = b64encode(binary).decode("ascii")
    public = {"symbol": snapshot.symbol, "name": snapshot.display_name,
              "quote": snapshot.quote, "coins": list(COINS), "period": period, "style": style,
              "start": series.start, "at": snapshot.at, "step": series.step, "n": len(series.bars),
              "lo": low, "hi": high, "lines": legend, "tail": encoded[1024:]}
    return {"public_data": json.dumps(public, ensure_ascii=False, separators=(",", ":")), "chat_data": encoded[:1024]}


def legacy_widget_state(snapshot: Snapshot, period: str) -> dict[str, str]:
    # Telegram fixes the HTML when it sends a widget. Its old refresh button
    # must keep delivering the schema understood by that message.
    def window(series: Series):
        return {"start": series.start, "step": series.step, "prices": series.prices,
                "low": series.low, "high": series.high}

    public = {"symbol": snapshot.symbol, "name": snapshot.display_name,
              "at": snapshot.at, "initial": period,
              "1d": window(snapshot.series["1d"]), "7d": window(snapshot.series["7d"])}
    return {"public_data": json.dumps(public, ensure_ascii=False, separators=(",", ":")),
            "chat_data": json.dumps(window(snapshot.series["30d"]), separators=(",", ":"))}


def price(value: float) -> str:
    whole, fraction = f"{value:,.8f}".split(".")
    return whole.replace(",", " ") + "," + fraction.rstrip("0").ljust(2, "0")


def clock(timestamp: int, fmt: str = "%d.%m %H:%M") -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime(fmt)


def caption(snapshot: Snapshot, period: str, style: str = "line") -> str:
    prices = snapshot.series[period].prices
    change = (prices[-1] / prices[0] - 1) * 100
    legend = "".join(f"\n{symbol}  {(s.prices[-1] / s.prices[0] - 1) * 100:+.2f}%"
                     for symbol, s in snapshot.comparisons.items())
    return (f"{snapshot.display_name} · {snapshot.symbol}/{snapshot.quote} · {period_label(snapshot, period)} · {STYLES[style]}\n"
            f"{price(prices[-1])} {snapshot.quote} ({change:+.2f}%) · Binance · {clock(snapshot.at)} UTC{legend}")


def render_photo(snapshot: Snapshot, period: str, style: str = "line") -> bytes:
    series = snapshot.series[period]
    prices = series.prices
    # Ink, card, border, muted, gold and indigo from web/src/index.css.
    extra = ((len(snapshot.comparisons) + 3) // 3) * 40 if snapshot.comparisons else 0
    image = Image.new("RGB", (880, 480 + extra), "#0C0D11")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 867, 467 + extra), radius=32, fill="#1C1F28", outline="#2A2E39", width=2)
    muted, gold, indigo = "#A4ACBB", "#F2B85A", "#897FFF"
    regular = "DejaVuSans.ttf"
    bold = str(Path(__file__).resolve().parents[3] / "assets/news/fonts/DejaVuSans-Bold.ttf")

    def label(x, y, text, size, color, *, strong=False, anchor="lt"):
        draw.text((x, y), text, font=ImageFont.truetype(bold if strong else regular, size),
                  fill=color, anchor=anchor)

    label(44, 42, f"{snapshot.symbol} / {snapshot.quote}", 25, gold, strong=True)
    label(836, 43, f"{STYLES[style]} · {period_label(snapshot, period)}", 22, muted, anchor="rt")
    label(44, 86, price(prices[-1]), 54, "white", strong=True)
    change = (prices[-1] / prices[0] - 1) * 100
    label(836, 104, f"{change:+.2f}%", 32, "#1DB954" if change >= 0 else "#FB7185", strong=True, anchor="rt")

    left, top, right, bottom = 46, 176, 832, 322
    low, high, lines = comparison_scale(snapshot, period)
    def abscissa(index):
        stamp = min(snapshot.at, series.start + index * series.step)
        return left + (right - left) * (stamp - series.start) / max(1, snapshot.at - series.start)

    def ordinate(value):
        fraction = (value - low) / (high - low) if high > low else 0.5
        return bottom - (bottom - top) * fraction

    for y in (top, (top + bottom) // 2, bottom):
        draw.line((left, y, right, y), fill="#383C4A")
    if style == "candles":
        for index, (opening, highest, lowest, close) in enumerate(series.bars):
            x0, x1 = abscissa(index), abscissa(index + 1)
            x, width = (x0 + x1) / 2, max(2, x1 - x0)
            color = "#65D88D" if close >= opening else "#FB91A4"
            draw.line((x, ordinate(highest), x, ordinate(lowest)), fill=color, width=2)
            y1, y2 = sorted((ordinate(opening), ordinate(close)))
            draw.rectangle((x - width * .31, y1, x + width * .31, max(y1 + 2, y2)), fill=color)
    else:
        points = [(abscissa(i), ordinate(value)) for i, value in enumerate(prices)]
        draw.polygon([*points, (right, bottom + 8), (left, bottom + 8)], fill="#29283E")
        draw.line(points, fill=indigo, width=5, joint="curve")
        x, y = points[-1]
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=gold)
    if lines:
        origin = prices[0]
        zero = ordinate(origin)
        draw.line((left, zero, right, zero), fill=muted)
        label(left, zero - 2, "0%", 16, muted, anchor="lb")
        for index, values in enumerate(lines.values(), 1):
            points = [(abscissa(i), ordinate(value)) for i, value in enumerate(values)]
            draw.line(points, fill=LINE_COLORS[index], width=4, joint="curve")
        for i, (symbol, values) in enumerate([(snapshot.symbol, prices), *lines.items()]):
            label(left + i % 3 * 260, 465 + i // 3 * 40,
                  f"{symbol}  {(values[-1] / values[0] - 1) * 100:+.2f}%", 22, LINE_COLORS[i])
    label(left, 346, clock(series.start), 20, muted)
    label(right, 346, clock(snapshot.at) + " UTC", 20, muted, anchor="rt")
    draw.line((left, 388, right, 388), fill="#383C4A")
    label(left, 411, "Мин.  " + price(series.low), 23, "white")
    label(right, 411, "Макс.  " + price(series.high), 23, "white", anchor="rt")
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
