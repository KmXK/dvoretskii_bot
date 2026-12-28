"""Translate an authorized activity result into a finished Telegram report."""
import logging
from datetime import datetime, time, timedelta
from typing import Literal

from steward.helpers.analytics_chart import ChartReport, render_chart
from steward.helpers.analytics_tables import QueryResult
from steward.helpers.chart_paper import number
from steward.metrics.catalog import METRIC_META

logger = logging.getLogger(__name__)
Chart = Literal["none", "auto", "bar", "line", "area", "ranking", "donut", "table", "card", "calendar"]
_MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
_SCOPES = {"me": "По всем твоим чатам", "chat": "В этой группе", "bot": "По всему боту"}
_LABELS = {
    "summary": "Активность", "messages": "Сообщения", "reactions": "Реакции",
    "downloads": "Скачивания", "curses": "Мат", "bot_messages_total": "Действия",
    "active_users": "Активные люди", "known_users": "Известные профили",
    "win": "Победы", "loss": "Поражения", "fold": "Фолд", "chat": "Сообщения",
    "reaction": "Реакции", "callback": "Нажатия кнопок", "message_edited": "Правки", "other": "Другое",
}


def _dates(start, end):
    first, last = start.date(), (end - timedelta(seconds=1)).date()
    if first.year != last.year:
        return f"{first:%d.%m.%Y} — {last:%d.%m.%Y}"
    suffix = f"{_MONTHS[last.month - 1]} {last.year}"
    if first.month != last.month:
        return f"{first.day} {_MONTHS[first.month - 1]} — {last.day} {suffix}"
    days = str(first.day) if first == last else f"{first.day}–{last.day}"
    return f"{days} {suffix}"


def metric_title(data):
    metric = data["metric"]
    title = _LABELS.get(metric) or METRIC_META[metric][0].replace(": ", " · ")
    if isinstance(data.get("source"), str):
        title += " " + data["source"]
    return title


def activity_chart(data, group_by, kind):
    metric = data["metric"]
    title = metric_title(data)
    start, end = (datetime.fromisoformat(data[k]) for k in ("start", "end"))
    dates = _dates(start, end)
    same_day = start.date() == (end - timedelta(seconds=1)).date()
    scope = _SCOPES[data["scope"]]
    total = data.get(metric)
    partial = set()
    if "members" in data:
        if metric == "summary":
            raise ValueError("Для рейтинга выбери одну метрику")
        items = [(r["name"] or "Участник", r[metric]) for r in data["members"] if metric in r]
        kind = "table" if kind == "table" else "barh"
    elif "hours" in data or "days" in data:
        if "hours" in data:
            title += " по часам"
            clock = "%H:%M" if same_day else "%d %H:%M"
            items = [(datetime.fromisoformat(k).strftime(clock), v) for k, v in data["hours"].items()]
            if start.minute or start.second:
                partial.add(items[0][0])
            if end.minute or end.second:
                partial.add(items[-1][0])
            if data.get("history"):
                scope = "По доступной переписке"
            if same_day:
                scope += f" · {start:%H:%M}–{end:%H:%M}"
        else:
            items = list(data["days"].items())
            if start.time() != time.min:
                partial.add(start.date().isoformat())
            if end.time() != time.min:
                partial.add(end.date().isoformat())
        if kind == "auto":
            kind = "bar" if len(items) <= 10 else "line"
        if kind == "bar" and len(items) > 32:
            kind = "line"
        if kind not in ("bar", "line", "area", "table"):
            raise ValueError("Для динамики выбери bar, line, area или table")
    elif group_by != "none":
        items = [(_LABELS.get(k, k), v) for k, v in data[group_by].items()]
        if group_by == "source":
            title = "Скачивания по источникам"
        if kind == "bar" and (len(items) > 10 or any(len(k) > 12 for k, _ in items)):
            kind = "barh"
        if kind not in ("table", "bar", "donut"):
            kind = "barh"
        if kind == "donut" and (len(items) > 12 or not any(v for _, v in items)):
            kind = "barh"
    elif metric == "summary":
        items = [(_LABELS[k], data[k]) for k in
                 ("messages", "reactions", "downloads", "curses", "active_users", "known_users") if k in data]
        kind = "table" if kind == "table" else "summary"
    else:
        items = [(title, total)]
        kind = "card"

    if not any(v is not None for _, v in items):
        return ChartReport(f"{title} · {dates}\n{scope} за этот период нет наблюдений.", b"")
    if kind in ("barh", "donut") or "members" in data:
        items.sort(key=lambda pair: pair[1], reverse=True)
        if len(items) > 12:
            scope += f" · Первые 12 из {len(items)}"
            items = items[:12]
    if "members" in data:
        items = [(f"{i}. {label}", v) for i, (label, v) in enumerate(items, 1)]
    if kind == "table" and len(items) > 24:
        raise ValueError("Для таблицы выбери до 24 строк или линейный график")

    caption = f"{title} · {dates}\n{scope}"
    if total is not None:
        caption += " · " + number(total)
    if "hours" in data and same_day:
        caption += " · Минск"
    elif end.time() != time.min or start.time() != time.min:
        caption += f"\n{start:%d.%m %H:%M} — {end:%d.%m %H:%M} по Минску"
    if any(v is None for _, v in items):
        caption += "\nПропуски означают отсутствие данных."
    fallback = caption + "\n\n" + "\n".join(f"{k}   {number(v)}" for k, v in items)
    fallback = fallback.replace("@", "@\u2060")
    result = QueryResult(title, scope, ["label", "value"], [{"label": k, "value": v} for k, v in items])
    try:
        png = render_chart(result, {"type": kind, "x": "label", "y": "value"},
                           period=dates, total=total, partial=partial)
    except Exception:
        logger.exception("Could not render activity chart")
        png = b""
    return ChartReport(caption, png, fallback)
