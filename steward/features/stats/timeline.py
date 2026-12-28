"""Telegram-sized timelines for independently selected activity series."""
from datetime import datetime, time
from math import ceil, floor, log10

from steward.features.stats.chart import _dates, _SCOPES, metric_title
from steward.helpers.analytics_chart import ChartReport, _ticks
from steward.helpers.chart_paper import BLUE, INK, MUTED, PAD, PAPER, RIGHT, RULE, WEEKDAYS, Paper, number

_TEAL = "#00766F"
_PEAK = "#DD552E"
_HEAT = ("#E4E5DF", "#DFE7FF", "#B6CAFF", "#7498F4", "#4468D6", "#1D3DAF")


def _peak(values, stamps, hourly):
    high = max(v for v in values if v is not None)
    if values.count(high) > 1:
        return f"Максимум  {number(high)}"
    stamp = stamps[values.index(high)]
    when = stamp.strftime("%d.%m %H:%M" if hourly else "%d.%m")
    return f"Пик  {number(high)}  ·  {when}"


def _comparison(first, second, hourly, partial):
    indices = []
    for values in (first, second):
        if None in values or values.count(max(values)) != 1 or len(values) < 3:
            return None
        index = values.index(max(values))
        if index in partial:
            return None
        indices.append(index)
    distance = abs(indices[0] - indices[1])
    if not distance:
        return "Пики в один час" if hourly else "Пики в один день"
    unit = "ч" if hourly else "дн."
    return f"Между пиками — {distance} {unit}"


def _bars(page, top, values, stamps, hourly, partial, color):
    high = max(v for v in values if v is not None)
    highlight = values.count(high) == 1
    step = 10 ** max(0, floor(log10(max(1, high))) - 1)
    ceiling = max(2, 2 * step * ceil(high / (2 * step)))
    left = PAD + 110
    width = (RIGHT - left) / len(values)
    baseline = top + 270
    for i in range(3):
        y = baseline - 126 * i
        page.draw.line((left, y, RIGHT, y), RULE if i else INK, 2)
        page.text(left - 20, y, number(ceiling * i // 2), 29, 500, MUTED, "rm", 94)
    ticks = _ticks(len(stamps), 6 if hourly or 9 <= len(stamps) < 15 else 8)
    for i, (stamp, value) in enumerate(zip(stamps, values)):
        x = round(left + (i + .5) * width)
        half = max(2, min(55, round(width * .36)))
        if value is None:
            page.draw.line((x - min(half, 10), baseline - 7, x + min(half, 10), baseline - 7), MUTED, 4)
        elif not value:
            page.draw.ellipse((x - 4, baseline - 6, x + 4, baseline + 2), color)
        else:
            y = baseline - max(4, round(252 * value / ceiling))
            fill = _PEAK if value == high and highlight else color
            page.draw.rectangle((x - half, y, x + half, baseline - 2), fill)
            if i in partial:
                for line in range(y + 5, baseline - 1, 10):
                    page.draw.line((x - half, line, x + half, line), PAPER, 3)
        if i in ticks:
            page.text(x, baseline + 37, stamp.strftime("%H:%M" if hourly else "%d.%m"), 28, 550, anchor="mm")
            if not hourly:
                page.text(x, baseline + 75, WEEKDAYS[stamp.weekday()], 26, 450, MUTED, "mm")


def _calendar(page, top, values, stamps, partial):
    step = (RIGHT - PAD + 10) / 7
    peak = max(v for v in values if v is not None)
    for weekday, label in enumerate(WEEKDAYS):
        page.text(PAD + (weekday + .5) * step - 5, top + 14, label, 31, 600, MUTED, "mm")
    for i, (stamp, value) in enumerate(zip(stamps, values)):
        week, day = divmod(i + stamps[0].weekday(), 7)
        x, y = round(PAD + day * step), top + 52 + week * 128
        level = min(5, ceil(5 * value / peak)) if value else 0
        ink = PAPER if level >= 4 else INK
        fill = _HEAT[level] if value is not None else PAPER
        page.draw.rounded_rectangle((x, y, x + 144, y + 116), 12, fill, RULE if value is None else None, 2)
        label = stamp.strftime("%d.%m") if stamp.day == 1 or i == 0 else str(stamp.day)
        page.text(x + 13, y + 24, label, 25, 480, ink)
        if i in partial:
            page.text(x + 129, y + 24, "*", 30, 600, ink, "rm")
        page.text(x + 72, y + 73, number(value), 40, 650, ink, "mm", 132)


def timeline_report(data, other=None, style="trend"):
    hourly = "hours" in data
    key = "hours" if hourly else "days"
    start, end = (datetime.fromisoformat(data[k]) for k in ("start", "end"))
    stamps = [datetime.fromisoformat(label) for label in data[key]]
    dates = _dates(start, end)
    scope = _SCOPES[data["scope"]]
    series = [data, other] if other else [data]
    if any(row.get("history") for row in series):
        scope += " · Сообщения по переписке"
    partial = set()
    for i, boundary in ((0, start), (len(stamps) - 1, end)):
        if boundary.minute or boundary.second or (not hourly and boundary.time() != time.min):
            partial.add(i)

    calendar = style == "calendar"
    unit = "по часам" if hourly else "по дням"
    heading = metric_title(data)
    if other:
        heading = _comparison(list(data[key].values()), [other[key].get(k) for k in data[key]], hourly, partial)
        heading = heading or "Активность " + unit
    if calendar:
        bottom = 480 + 128 * ceil((len(stamps) + stamps[0].weekday()) / 7)
    else:
        bottom = 325 + 472 * len(series)
    page = Paper(bottom + 115)
    total = data.get(data["metric"]) if not other else None
    page.header(heading, scope, dates, number(total) if total is not None else "")
    caption = [f"{heading} · {dates}", scope]
    rows = []
    missing = False
    for i, row in enumerate(series):
        color = (BLUE, _TEAL)[i]
        values = [row[key].get(k) for k in data[key]]
        missing |= None in values
        top = 324 + i * 472
        title = metric_title(row)
        label = title if other else "Календарь" if calendar else unit.capitalize()
        peak = _peak(values, stamps, hourly)
        page.draw.line((PAD, top, RIGHT, top), RULE, 2)
        page.draw.rounded_rectangle((PAD, top + 35, PAD + 18, top + 62), 4, color)
        page.text(PAD + 36, top + 47, label, 41, 630, width=590)
        page.text(RIGHT, top + 47, peak, 34, 570, INK, "rm", 426)
        if calendar:
            _calendar(page, top + 99, values, stamps, partial)
        else:
            _bars(page, top + 92, values, stamps, hourly, partial, color)
        caption.append(f"{title} · {peak}" if other else peak)
        rows.append(title + "\n" + "\n".join(f"{k}   {number(v)}" for k, v in row[key].items()))

    notes = []
    if partial:
        marker = "*" if calendar else "Штриховка —"
        notes.append(marker + (" неполный час" if hourly else " неполный день"))
    if missing:
        notes.append("Прочерк — нет данных")
    if other:
        notes.append("Шкалы разные")
    page.draw.line((PAD, bottom, RIGHT, bottom), RULE, 2)
    page.text(PAD, bottom + 53, " · ".join(notes), 29, 450, MUTED, width=812)
    page.text(RIGHT, bottom + 53, "Время Минска", 29, 500, MUTED, "rm")
    if partial or hourly:
        caption.append(f"{start:%d.%m %H:%M} — {end:%d.%m %H:%M} по Минску")
    text = "\n".join(caption)
    return ChartReport(text, page.png(), "\n\n".join([text, *rows]))
