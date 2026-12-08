import asyncio
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

from steward.framework import FeatureContext
from steward.helpers.admin_agent import ADMIN_REQUIRED, AgentTool, run_admin_agent
from steward.helpers.ai import get_prompt
from steward.helpers.analytics_python import calculate
from steward.metrics.base import MetricQueryError

_ZONE = ZoneInfo("Europe/Minsk")
_HISTORY = timedelta(days=540)
_PROMPT = get_prompt("stats_agent")
_MAX_READS = 14
_LABELS = {
    "unique_users": "Уникальные пользователи бота",
    "messages": "Входящие сообщения",
    "buttons": "Нажатия кнопок",
    "downloads": "Скачивания",
    "known_users": "Люди в базе бота",
}
_USAGE_NOTE = (
    "Пользователь считается один раз по Telegram ID. Учитываются сообщения в личке, "
    "нажатия кнопок, скачивания и обработанные ботом сообщения в группах. "
    "Последние учитываются с момента запуска нового счётчика."
)


@dataclass(frozen=True)
class Measurement:
    metric: str
    scope: str
    period: str
    value: int | None

    def render(self) -> str:
        value = self.value if self.value is not None else "нет данных"
        return f"{_LABELS[self.metric]} ({self.scope}, {self.period}) — {value}"


def _window(args: dict, now: datetime) -> tuple[str, str]:
    start, end = args.get("start"), args.get("end")
    if start is None and end is None:
        period = f"доступная история за последние {_HISTORY.days} дней"
        return f"[{_HISTORY.days}d] @ {int(now.timestamp())}", period
    if not isinstance(start, str) or not isinstance(end, str):
        raise ValueError("Для периода нужны обе даты")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not now.date() - _HISTORY <= first <= last <= now.date():
        raise ValueError("Даты выходят за пределы доступной истории")
    begin = datetime.combine(first, time.min, _ZONE)
    until = min(now, datetime.combine(last + timedelta(days=1), time.min, _ZONE))
    seconds = max(1, int(until.timestamp()) - int(begin.timestamp()))
    label = first.strftime("%d.%m.%Y")
    if last != first:
        label += " – " + last.strftime("%d.%m.%Y")
    return f"[{seconds}s] @ {int(until.timestamp())}", label + " по Минску"


async def _measure(ctx: FeatureContext, args: dict, now: datetime) -> Measurement:
    if not isinstance(args, dict) or args.keys() - {"metric", "scope", "start", "end"}:
        raise ValueError("Неизвестные параметры измерения")
    metric, scope = args.get("metric"), args.get("scope", "all")
    if metric not in _LABELS:
        raise ValueError("Неизвестный показатель")
    if type(scope) is int and any(chat.id == scope for chat in ctx.repository.db.chats):
        chat_id = scope
    elif scope in ("all", "chat"):
        chat_id = ctx.chat_id if scope == "chat" else None
    else:
        raise ValueError("Неизвестный чат")
    scope_label = f"чат {chat_id}" if chat_id is not None else "все чаты"
    users = ctx.repository.db.users
    if metric == "known_users":
        if args.get("start") is not None or args.get("end") is not None:
            raise ValueError("У списка пользователей нет истории по датам")
        known = {
            u.id for u in users
            if not u.is_bot and u.id > 0 and (chat_id is None or chat_id in u.chat_ids)
        }
        return Measurement(metric, scope_label, "текущее состояние базы", len(known))

    window, period = _window(args, now)
    filters = [] if chat_id is None else [f'chat_id="{chat_id}"']

    def increase(name: str, *extra: str) -> str:
        selector = ",".join([*filters, *extra])
        return f"increase({name}{{{selector}}}{window})"

    if metric == "unique_users":
        filters.append('user_id=~"[1-9][0-9]*"')
        bots = sorted({u.id for u in users if u.is_bot})
        if bots:
            filters.append('user_id!~"' + "|".join(map(str, bots)) + '"')
        sources = [
            increase("bot_messages_total", 'action_type="callback"'),
            increase("bot_downloads_total"),
            increase("bot_handled_group_messages_total"),
        ]
        if chat_id is None or chat_id > 0:
            private = ['chat_id=~"[1-9][0-9]*"'] if chat_id is None else []
            sources.append(increase("bot_messages_total", 'action_type="chat"', *private))
        query = "sum(max by (user_id) (" + " or ".join(sources) + ") >bool 0)"
    elif metric == "downloads":
        query = f"sum({increase('bot_downloads_total')})"
    else:
        action = "chat" if metric == "messages" else "callback"
        expression = increase("bot_messages_total", f'action_type="{action}"')
        query = f"sum({expression})"
    samples = await asyncio.wait_for(ctx.metrics.query(query, strict=True), timeout=20)
    value = samples[0].value if samples else None
    if value is not None and (len(samples) != 1 or not isfinite(value) or value < 0):
        raise MetricQueryError("Invalid aggregate from VictoriaMetrics")
    return Measurement(metric, scope_label, period, round(value) if value is not None else None)


def _report(results: list[Measurement], compare: bool) -> str:
    lines = [r.render() for r in results]
    if compare:
        if len(results) != 2 or results[0].metric != results[1].metric:
            raise ValueError("Для сравнения нужны два измерения одного показателя")
        before, after = (r.value for r in results)
        if before is not None and after is not None:
            diff = after - before
            percent = f" ({diff / before:+.1%})" if before else ""
            lines.append(f"Изменение от первого значения ко второму — {diff:+d}{percent}")
    if any(r.metric == "unique_users" for r in results):
        lines.append(_USAGE_NOTE)
    return "\n".join(lines)


async def answer_stats_question(ctx: FeatureContext, question: str) -> str:
    now = datetime.now(_ZONE)
    prompt = _PROMPT.replace("{today}", now.date().isoformat())
    results: list[Measurement] = []
    remaining = _MAX_READS
    calculation = ""

    async def measure(args: dict) -> str:
        nonlocal remaining, calculation
        queries = args.get("queries")
        if args.keys() != {"queries"} or not isinstance(queries, list) or not 1 <= len(queries) <= remaining:
            raise ValueError(f"Передай от 1 до {remaining} измерений в queries")
        batch = []
        for query in queries:
            if not ctx.repository.is_admin(ctx.user_id):
                return ADMIN_REQUIRED
            remaining -= 1
            batch.append(await _measure(ctx, query, now))
        results.extend(batch)
        calculation = ""
        return "\n".join(r.render() for r in results)

    async def python(args: dict) -> str:
        nonlocal calculation
        label = args.get("label")
        if args.keys() != {"label", "code"} or not isinstance(label, str) or not 1 <= len(label) <= 100:
            raise ValueError("Для расчёта нужны code и короткая подпись label")
        if not results:
            raise ValueError("Сначала получи данные через measure")
        value = await calculate(args["code"], [asdict(r) for r in results])
        calculation = f"{label} — {value}"
        return calculation

    async def report(args: dict) -> str:
        if not results or args.keys() - {"compare"} or not isinstance(args.get("compare", False), bool):
            raise ValueError("Для отчёта нужны измерения и необязательный флаг compare")
        report_text = _report(results, args.get("compare", False))
        return f"{report_text}\n{calculation}" if calculation else report_text

    async def unsupported(args: dict) -> str:
        return "По доступным показателям на этот вопрос ответить не могу."

    tools = {
        "measure": AgentTool(measure),
        "python": AgentTool(python),
        "report": AgentTool(report, final=True),
        "unsupported": AgentTool(unsupported, final=True),
    }
    return await run_admin_agent(ctx, question, prompt, tools)
