"""Read-only agent statistics. The model never supplies a selector, ID or label name."""
import re
from collections import defaultdict
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal

from steward.features.catalog import ENTRIES
from steward.features.stats.service import STATS_BY_NAME, _MSK, _display_value, _now_msk
from steward.metrics.activity import active_users_query
from steward.metrics.base import MetricQueryError
from steward.metrics.catalog import DOWNLOAD_SOURCES, METRIC_META
from steward.party import EVENT_LABELS, TITLES
from steward.poker.engine import HAND_NAMES

_SUMMARY = ("messages", "reactions", "curses", "downloads")
Metric = Literal["summary", *_SUMMARY, *METRIC_META]
Source = Literal["all", "tiktok", "reels", "instagram", "youtube", "threads", "pinterest", "music"]

# Only closed, non-identifying dimensions may leave the metrics store.
_DIMENSIONS = {
    "source": ("download_type", {"bot_downloads_total"}, DOWNLOAD_SOURCES),
    "action": ("action_type", {"bot_messages_total"}, {"chat", "reaction", "callback", "message_edited"}),
    "result": ("result", {"casino_games_total", "poker_hands_total"}, {"win", "loss", "fold"}),
    "event": ("event", {"party_events_total"}, EVENT_LABELS),
    "game": ("game", {"casino_games_total", "casino_monkeys_bet_total", "casino_monkeys_won_total", "party_events_total"},
             {"slots", "coinflip", "roulette", "slots5x5", "rocket", "race", "chess", "checkers"}),
    "combination": ("combination", {"poker_combinations_total", "poker_combinations_won_total"},
                    set(HAND_NAMES.values())),
    "handler": ("handler", {"bot_handler_calls_total"}, {e.target.split(".")[-1]: e.key for e in ENTRIES}),
}


def _window(period, now):
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    monday = today - timedelta(days=today.weekday())
    day = timedelta(days=1)
    windows = {
        "day": (today, now), "yesterday": (today - day, today),
        "week": (now - 7 * day, now), "this_week": (monday, now), "last_week": (monday - 7 * day, monday),
        "month": (month, now), "last_month": ((month - day).replace(day=1), month),
        "year": (month.replace(month=1), now), "alltime": (now - 540 * day, now),
    }
    if period in windows:
        return windows[period]
    rolling = re.fullmatch(r"(previous_)?([1-9][0-9]{0,2})d", period)
    if rolling:
        length = int(rolling[2]) * day
        end = now - length if rolling[1] else now
        if end - length >= now - 540 * day:
            return end - length, end
    if re.fullmatch(r"\d{4}-\d\d-\d\d(?:\.\.\d{4}-\d\d-\d\d)?", period):
        dates = [datetime.fromisoformat(d).replace(tzinfo=_MSK) for d in period.split("..")]
        if now - 540 * day <= dates[0] <= dates[-1] <= today:
            return dates[0], min(now, dates[-1] + day)
    raise ValueError("Укажи период в пределах 540 дней, например 7d или YYYY-MM-DD..YYYY-MM-DD")


def _selector(ctx, scope, metric, source, by_member):
    stat = STATS_BY_NAME[metric] if metric in _SUMMARY else None
    name = stat.metric_name if stat else metric
    if name not in METRIC_META:
        raise ValueError("Неизвестный показатель")
    labels = [f'{k}="{v}"' for k, v in stat.filters.items()] if stat else []
    if name == "party_events_total" and scope != "bot":
        raise ValueError("Для игр компании доступны только анонимные итоги бота")
    if scope == "me":
        if name.startswith("tennis_") or name == "bot_handler_calls_total":
            raise ValueError("Этот показатель не привязан к пользователю")
        labels.append(f'user_id="{ctx.user_id}"')
    elif scope == "chat" and ctx.chat_id < 0:
        if name.startswith(("poker_", "belarus_", "casino_", "pets_")) or name == "bot_handler_calls_total":
            raise ValueError("Этот показатель не привязан к чату")
        if by_member and name.startswith("tennis_"):
            raise ValueError("У тенниса нет разбивки по игрокам")
        labels.append(f'chat_id="{ctx.chat_id}"')
    elif scope != "bot":
        raise ValueError("Доступны только свои итоги, текущая группа или анонимные итоги бота")
    if source != "all":
        if name != "bot_downloads_total" or source not in DOWNLOAD_SOURCES:
            raise ValueError("Источник доступен только для скачиваний")
        aliases = [re.escape(k) for k, v in DOWNLOAD_SOURCES.items() if v == DOWNLOAD_SOURCES[source]]
        pattern = "(" + "|".join(aliases) + ")(_inline)?"
        labels.append('download_type=~"' + pattern.replace("\\", "\\\\") + '"')
    return name, name + "{" + ",".join(labels) + "}"


def _span(start, end):
    return f"[{int((end - start).total_seconds())}s] @ {int(end.timestamp())}"


async def _read(metrics, query, label=None):
    rows = await metrics.query(query, strict=True)
    values = {}
    for row in rows:
        key = row.labels.get(label)
        if (row.labels.keys() != ({label} if label else set()) or (label and not isinstance(key, str))
                or key in values
                or not isfinite(row.value) or row.value < 0):
            raise MetricQueryError("Unexpected metric result")
        values[key] = row.value
    if label:
        return values
    return _display_value(values[None]) if values else None


async def _days(metrics, selector, start, end):
    """Query complete Minsk days together and clip the two partial edges."""
    if end - start > timedelta(days=90):
        raise ValueError("Разбивка по дням ограничена 90 сутками")
    day = timedelta(days=1)
    first = start.replace(hour=0, minute=0, second=0)
    last = end.replace(hour=0, minute=0, second=0)
    days = {}
    if first < start:
        stop = min(first + day, end)
        days[first.date().isoformat()] = await _read(metrics, f"sum(increase({selector}{_span(start, stop)}))")
        first += day
    if first < last:
        # VM aligns long ranges to UTC steps. Shift evaluation back to Minsk midnight.
        shift = timedelta(hours=3)
        points = {int((first + (i + 1) * day + shift).timestamp()): (first + i * day).date().isoformat()
                  for i in range((last - first).days)}
        days.update(dict.fromkeys(points.values()))
        series = await metrics.query_range(
            f"sum(increase({selector}[1d] offset 3h))", min(points), max(points), 86400, strict=True,
        )
        if len(series) > 1 or (series and series[0].labels):
            raise MetricQueryError("Unexpected time series")
        for ts, value in series[0].points if series else ():
            if ts not in points or not isfinite(value) or value < 0:
                raise MetricQueryError("Invalid daily value")
            days[points.pop(ts)] = _display_value(value)
    if first <= last < end:
        days[last.date().isoformat()] = await _read(metrics, f"sum(increase({selector}{_span(last, end)}))")
    return days


async def activity(ctx, scope, period, by_member, metric, source, group_by, *, chart=False):
    if by_member and (scope != "chat" or group_by != "none"):
        raise ValueError("Разбивка по людям доступна отдельно и только в текущей группе")
    if metric == "summary" and (source != "all" or group_by == "source"):
        metric = "downloads"
    if metric == "summary" and group_by != "none":
        raise ValueError("Для разбивки выбери конкретную метрику")
    start, end = _window(period, _now_msk().replace(microsecond=0))
    if start >= end:
        raise ValueError("В выбранном периоде пока нет наблюдений")
    span = _span(start, end)
    data = {"scope": scope, "period": period}
    if chart or metric != "summary":
        data.update(metric=metric, start=start.isoformat(), end=end.isoformat())
    members = defaultdict(dict)
    for key in _SUMMARY if metric == "summary" else (metric,):
        name, selector = _selector(ctx, scope, key, source, by_member)
        if source != "all":
            data["source"] = DOWNLOAD_SOURCES[source]
        expr = f"increase({selector}{span})"
        if by_member:
            values = await _read(ctx.metrics, f"sum by (user_id) ({expr})", "user_id")
            for uid, value in values.items():
                members[uid][key] = _display_value(value)
        elif group_by == "day":
            data["days"] = await _days(ctx.metrics, selector, start, end)
            if chart:
                # The period total is independent of rounding and gaps in daily observations.
                data[key] = await _read(ctx.metrics, f"sum({expr})")
        elif group_by != "none":
            if group_by not in _DIMENSIONS or name not in _DIMENSIONS[group_by][1]:
                raise ValueError("Для показателя нет такой разбивки")
            label, _, allowed = _DIMENSIONS[group_by]
            if group_by == "game" and name == "party_events_total":
                allowed = TITLES
            totals = defaultdict(float)
            values = await _read(ctx.metrics, f"sum by ({label}) ({expr})", label)
            for raw, value in values.items():
                if group_by == "source":
                    raw = raw.removesuffix("_inline")
                if isinstance(allowed, dict):
                    bucket = allowed.get(raw, "other")
                else:
                    bucket = raw if raw in allowed else "other"
                totals[bucket] += value
            data[group_by] = {k: _display_value(v) for k, v in totals.items()}
        else:
            data[key] = await _read(ctx.metrics, f"sum({expr})")

    if by_member:
        # Project current group members only, after all network requests.
        data["members"] = [
            {"name": f"@{u.username}" if u.username else u.first_name, "mine": u.id == ctx.user_id,
             **members[str(u.id)]}
            for u in ctx.repository.users_in_chat(ctx.chat_id) if str(u.id) in members
        ]
    elif metric == "summary" and scope != "me":
        users = ctx.repository.db.users
        chat = ctx.chat_id if scope == "chat" else None
        data["active_users"] = await _read(ctx.metrics, active_users_query(users, chat, span))
        data["known_users"] = len({u.id for u in users if u.id > 0 and not u.is_bot
                                   and (chat is None or chat in (u.chat_ids or []))})
    return data
