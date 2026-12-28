"""Explore authorized statistics without exposing private labels or accepting selectors."""
import asyncio
import logging
from datetime import datetime, timedelta

from steward.features.stats.activity import _window, activity
from steward.features.stats.service import _MSK, _now_msk
from steward.helpers.analytics_chart import _ticks
from steward.metrics.base import MetricQueryError

logger = logging.getLogger(__name__)


def _queries(scope, group):
    for metric in ("messages", "reactions", "downloads", "curses"):
        yield metric, group
    yield "downloads", "source"
    if scope in ("me", "bot"):
        yield "belarus_games_total", group
        yield "poker_games_total", group
        yield "casino_games_total", "game"
    if scope == "bot":
        yield "party_events_total", "event"
    if scope == "chat":
        yield "tennis_points_total", group


def _summarize(data, group):
    metric = data["metric"]
    key = {"day": "days", "hour": "hours"}.get(group, group)
    points = list(data[key].items())
    observed = [(k, v) for k, v in points if v is not None]
    if not observed:
        return None
    values = [v for _, v in observed]
    label, peak = max(observed, key=lambda item: item[1])
    return {
        "id": f"{metric}_{group}",
        "metric": metric,
        "group_by": group,
        "shape": "timeline" if group in ("day", "hour") else "categories",
        "points": len(points),
        "observed": len(observed),
        "missing": len(points) - len(observed),
        "total": data.get(metric),
        "min": min(values),
        "max": peak,
        "peak": {"label": label, "value": peak},
        "varies": len(set(values)) > 1,
        "sample": [points[i] for i in _ticks(len(points), 16)],
    }


async def explore_activity(ctx, scope, period):
    if scope not in ("me", "chat", "bot") or (scope == "chat" and ctx.chat_id >= 0):
        raise ValueError("Область chat доступна только в группе")
    stamp = ctx.message.date
    now = stamp.astimezone(_MSK) if isinstance(stamp, datetime) else _now_msk()
    start, end = _window(period, now.replace(microsecond=0))
    if end - start > timedelta(days=90):
        raise ValueError("Для графика укажи период до 90 дней")
    group = "hour" if end - start <= timedelta(hours=24) else "day"
    limit = asyncio.Semaphore(3)
    datasets = {}
    candidates = []
    failed = []

    async def read(metric, dimension):
        async with limit:
            try:
                async with asyncio.timeout(8):
                    data = await activity(ctx, scope, period, False, metric, "all", dimension, chart=True)
            except (MetricQueryError, TimeoutError, ValueError) as error:
                logger.warning("Chart source failed: %s/%s (%s)", metric, dimension, type(error).__name__)
                failed.append(metric)
                return
        if summary := _summarize(data, dimension):
            datasets[summary["id"]] = data
            candidates.append(summary)

    await asyncio.gather(*(read(*query) for query in _queries(scope, group)))
    candidates.sort(key=lambda c: (c["varies"], c["max"] > 0, c["observed"], c["id"]), reverse=True)
    return {"scope": scope, "period": period, "candidates": candidates, "unavailable": failed}, datasets
