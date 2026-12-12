"""Metric definitions, reporting windows, leaderboards and their Telegram presentation."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from math import isfinite

from steward.data.repository import Repository
from steward.metrics.activity import active_users_query
from steward.metrics.base import ContextMetrics, MetricQueryError, MetricSample, MetricsEngine


@dataclass
class _StatMetric:
    label: str
    metric_name: str
    filters: dict[str, str] = field(default_factory=dict)
    is_db: bool = False
    short: str | None = None

    @property
    def key(self) -> str:
        parts = [self.metric_name] + [f"{k}={v}" for k, v in sorted(self.filters.items())]
        return "|".join(parts)


def _stat(label: str, metric_name: str, short: str | None = None, **filters) -> _StatMetric:
    return _StatMetric(label=label, metric_name=metric_name, short=short, filters=filters)


STATS_BY_NAME = {
    "messages": _stat("💬 Топ по сообщениям", "bot_messages_total", short="💬 Сообщения", action_type="chat"),
    "reactions": _stat("❤️ Топ по реакциям", "bot_messages_total", short="❤️ Реакции", action_type="reaction"),
    "curses": _stat("🤬 Топ по мату", "bot_curse_words_total", short="🤬 Мат"),
    "downloads": _stat("🎬 Топ по видосикам", "bot_downloads_total", short="🎬 Видосики"),
    "monkeys": _StatMetric(label="🐵 Топ по обезьянкам", metric_name="", is_db=True),
}
STATS = list(STATS_BY_NAME.values())


class Scope(Enum):
    CHAT = "chat"
    ALL = "all"


class Period(Enum):
    DAY = "day"
    MONTH = "month"
    ALL_TIME = "alltime"


SCOPE_LABELS = {Scope.CHAT: "Текущий чат", Scope.ALL: "Все чаты"}
PERIOD_LABELS = {
    Period.DAY: "Сегодня",
    Period.MONTH: "За месяц",
    Period.ALL_TIME: "За всё время",
}
_MSK = timezone(timedelta(hours=3))


def _now_msk() -> datetime:
    return datetime.now(_MSK)


def _period_range(period: Period) -> str:
    now = _now_msk()
    if period == Period.DAY:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return f"{max(int((now - midnight).total_seconds()), 60)}s"
    if period == Period.MONTH:
        first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return f"{max(int((now - first).total_seconds()), 60)}s"
    return "540d"


def prev_period(period: Period) -> tuple[str, str] | None:
    now = _now_msk()
    if period == Period.DAY:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        offset = f"{max(int((now - midnight).total_seconds()), 60)}s"
        return "86400s", offset
    if period == Period.MONTH:
        first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        offset = f"{max(int((now - first).total_seconds()), 60)}s"
        prev_month_days = (first - timedelta(days=1)).day
        return f"{prev_month_days * 86400}s", offset
    return None


def promql(
    metric: _StatMetric,
    scope: Scope,
    period: Period,
    chat_id: int,
    top_n: int | None = None,
    range_str: str | None = None,
    offset: str | None = None,
) -> str:
    filters = dict(metric.filters)
    if scope == Scope.CHAT:
        filters["chat_id"] = str(chat_id)
    label_filter = ", ".join(f'{k}="{v}"' for k, v in filters.items())
    r = range_str or _period_range(period)
    offset_str = f" offset {offset}" if offset else ""
    expr = f"increase({metric.metric_name}{{{label_filter}}}[{r}]{offset_str})"
    agg = f"sum by (user_id, user_name) ({expr})"
    return f"topk({top_n}, {agg})" if top_n else agg


async def _total(metrics, query):
    rows = await metrics.query(query, strict=True)
    if len(rows) > 1 or (rows and (rows[0].labels or not isfinite(rows[0].value) or rows[0].value < 0)):
        raise MetricQueryError("Expected a single anonymous total")
    return _display_value(rows[0].value) if rows else None


async def activity(ctx, scope: str, period: Period, by_member: bool) -> dict:
    if scope == "me":
        filters = {"user_id": ctx.user_id}
    elif scope == "chat" and ctx.chat_id < 0:
        filters = {"chat_id": ctx.chat_id}
    elif scope == "bot":
        filters = {}
    else:
        raise ValueError("Можно выбрать себя, текущую группу или общие итоги бота")
    if by_member and scope != "chat":
        raise ValueError("Разбивка по людям доступна только в текущей группе")

    window = _period_range(period)
    data = {"scope": scope, "period": period.value}
    members = {}
    for key in ("messages", "reactions", "curses", "downloads"):
        stat = STATS_BY_NAME[key]
        labels = ", ".join(f'{k}="{v}"' for k, v in (stat.filters | filters).items())
        expr = f"increase({stat.metric_name}{{{labels}}}[{window}])"
        if not by_member:
            data[key] = await _total(ctx.metrics, f"sum({expr})")
            continue
        rows = await ctx.metrics.query(f"sum by (user_id) ({expr})", strict=True)
        for row in rows:
            if row.labels.keys() != {"user_id"} or not isfinite(row.value) or row.value < 0:
                raise MetricQueryError("Unexpected member metric")
            members.setdefault(row.labels["user_id"], {})[key] = _display_value(row.value)

    if by_member:
        # Project only current members, using their chat-visible names after all awaits.
        data["members"] = [
            {"name": f"@{u.username}" if u.username else u.first_name, "mine": u.id == ctx.user_id,
             **members[str(u.id)]}
            for u in ctx.repository.users_in_chat(ctx.chat_id) if str(u.id) in members
        ]
    elif scope != "me":
        users = ctx.repository.db.users
        chat = filters.get("chat_id")
        data["active_users"] = await _total(ctx.metrics, active_users_query(users, chat, f"[{window}]"))
        data["known_users"] = len({u.id for u in users if u.id > 0 and not u.is_bot
                                   and (chat is None or chat in (u.chat_ids or []))})
    return data


def _display_value(value: float):
    return int(value) if value.is_integer() else round(value, 1)


def format_line(
    i: int, item: MetricSample, prev_map: dict[str, float] | None = None
) -> str:
    name = item.labels.get("user_name", f"@{item.labels.get('user_id', '???')}")
    value = _display_value(item.value)
    line = f"{i}. `@{name}` — {value}"
    if prev_map is not None:
        prev_val = prev_map.get(item.labels.get("user_id", ""))
        if prev_val and prev_val > 0:
            pct = (item.value - prev_val) / prev_val * 100
            sign = "+" if pct >= 0 else ""
            line += f" ({sign}{pct:.1f}%)"
    return line


def format_section(items: list[MetricSample], label: str) -> str:
    if not items:
        return f"{label}:\nНет данных"
    lines = [f"{label}:"]
    for i, item in enumerate(items, 1):
        lines.append(format_line(i, item))
    return "\n".join(lines)


def monkey_leaderboard(repo: Repository, scope: Scope, chat_id: int, top_n: int):
    users = [user for user in repo.db.users if not user.is_bot]
    if scope == Scope.CHAT:
        users = repo.users_in_chat(chat_id)
    ranked = sorted(users, key=lambda u: u.monkeys, reverse=True)[:top_n]
    return [(u.username or str(u.id), u.monkeys) for u in ranked if u.monkeys > 0]


def format_monkey_section(entries: list[tuple[str, int]], label: str) -> str:
    if not entries:
        return f"{label}:\nНет данных"
    lines = [f"{label}:"]
    for i, (name, val) in enumerate(entries, 1):
        lines.append(f"{i}. `@{name}` — {val} 🐵")
    return "\n".join(lines)


async def leaderboard_items(
    repo: Repository, metrics: MetricsEngine | ContextMetrics, stat: _StatMetric,
    scope: Scope, period: Period, chat_id: int, top_n: int,
) -> list[dict]:
    if stat.is_db:
        entries = monkey_leaderboard(repo, scope, chat_id, top_n)
        return [{"name": name, "value": val, "emoji": "🐵"} for name, val in entries]
    rows = await metrics.query(promql(stat, scope, period, chat_id, top_n), strict=True)
    if any(not isfinite(row.value) for row in rows):
        raise MetricQueryError("Invalid metric value")
    return [
        {"name": row.labels.get("user_name", row.labels.get("user_id", "?")), "value": _display_value(row.value)}
        for row in rows[:top_n]
    ]
