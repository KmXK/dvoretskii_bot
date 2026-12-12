import asyncio
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from html import escape
from math import isfinite
from zoneinfo import ZoneInfo

from steward.framework import FeatureContext
from steward.framework import text as tg
from steward.framework.access import can_analyze
from steward.helpers.admin_agent import ADMIN_REQUIRED, AgentTool, run_admin_agent
from steward.helpers.ai import get_prompt
from steward.helpers.analytics_chart import ChartReport, render_chart
from steward.helpers.analytics_python import calculate
from steward.helpers.analytics_tables import QueryResult, SCHEMA_DESCRIPTION, display_number, query_tables
from steward.metrics.base import MetricQueryError
from steward.metrics.catalog import metric_meta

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


@dataclass(frozen=True)
class TableReport:
    html: str
    fallback: str | ChartReport


def _measurement_lines(results: list[Measurement]) -> list[tg.Html]:
    return [
        tg.join(_LABELS[r.metric], " — ", tg.bold(display_number(r.value) if r.value is not None else "нет данных"),
                "\n", tg.italic(f"{r.scope}, {r.period}"))
        for r in results
    ]


def _measurement_notes(results: list[Measurement], compare: bool) -> list[tg.Html]:
    lines = []
    if compare:
        if len(results) != 2 or results[0].metric != results[1].metric:
            raise ValueError("Для сравнения нужны два измерения одного показателя")
        before, after = (r.value for r in results)
        if before is not None and after is not None:
            diff = after - before
            percent = f" ({diff / before:+.1%})".replace(".", ",") if before else ""
            change = ("+" if diff >= 0 else "") + display_number(diff) + percent
            lines.append(tg.join("Изменение — ", tg.bold(change)))
    if any(r.metric == "unique_users" for r in results):
        lines.append(tg.italic(_USAGE_NOTE))
    return lines


async def answer_stats_question(ctx: FeatureContext, question: str) -> str | TableReport:
    now = datetime.now(_ZONE)
    prompt = (_PROMPT.replace("{today}", now.date().isoformat())
              .replace("{schema}", SCHEMA_DESCRIPTION).replace("{chat_id}", str(ctx.chat_id)))
    results: list[Measurement] = []
    remaining = _MAX_READS
    calculation = ""
    dataset: QueryResult | None = None
    image: bytes | None = None
    rich_body: str | None = None
    saved: dict[str, QueryResult] = {}

    async def catalog(args: dict) -> str:
        if args.keys() == {"metric"} and isinstance(args["metric"], str):
            labels = await ctx.metrics.metric_labels(args["metric"])
            return ", ".join(labels) or "За доступный период метки не найдены"
        search = args.get("search", "")
        if args.keys() - {"search"} or not isinstance(search, str):
            raise ValueError("search — необязательная часть имени метрики")
        names = []
        for name in await ctx.metrics.metric_names():
            title, _, known = metric_meta(name)
            item = f"{name} ({title})" if known else name
            if search.casefold() in item.casefold():
                names.append(item)
        if len(names) > 160:
            return ", ".join(names[:160]) + f" … Всего {len(names)}. Уточни search."
        return ", ".join(names) or "Совпадений нет"

    async def query(args: dict) -> str:
        nonlocal dataset, calculation
        dataset = None
        calculation = ""
        results.clear()
        alias = args.pop("save_as", None)
        if alias is not None and (
            not isinstance(alias, str) or not re.fullmatch(r"r_[a-z][a-z0-9_]{0,29}", alias)
            or (alias not in saved and len(saved) >= 6)
        ):
            raise ValueError("save_as: имя r_name, до шести выборок на вопрос")
        dataset = await query_tables(ctx, args, now, saved)
        if alias:
            saved[alias] = dataset
        return dataset.render(limit=1800)

    async def measure(args: dict) -> str:
        nonlocal remaining, calculation, dataset
        dataset = None
        queries = args.get("queries")
        if args.keys() != {"queries"} or not isinstance(queries, list) or not 1 <= len(queries) <= remaining:
            raise ValueError(f"Передай от 1 до {remaining} измерений в queries")
        batch = []
        for query in queries:
            if not can_analyze(ctx):
                return ADMIN_REQUIRED
            remaining -= 1
            batch.append(await _measure(ctx, query, now))
        results.extend(batch)
        calculation = ""
        return "\n".join(r.render() for r in results)

    async def python(args: dict) -> str:
        nonlocal calculation, dataset
        label = args.get("label")
        if args.keys() - {"label", "code", "output"} or "code" not in args or not isinstance(label, str) or not 1 <= len(label) <= 100:
            raise ValueError("Для расчёта нужны code и короткая подпись label")
        rows = dataset.rows if dataset is not None else [asdict(r) for r in results]
        if not rows:
            raise ValueError("Сначала получи данные через query или measure")
        mode = args.get("output", "scalar")
        if mode not in ("scalar", "table"):
            raise ValueError("output должен быть scalar или table")
        value = await calculate(args["code"], rows, table=mode == "table")
        if isinstance(value, list):
            source = dataset.context if dataset else "; ".join(dict.fromkeys(r.scope + ", " + r.period for r in results))
            dataset = QueryResult(label, source, list(value[0]), value)
            calculation = ""
            return dataset.render(limit=1800)
        display = display_number(value) if isinstance(value, (int, float)) else value
        calculation = tg.join(label, " — ", tg.bold(display))
        return f"{label} — {value}"

    async def report(args: dict) -> str:
        nonlocal image, rich_body
        if args.keys() - {"compare", "chart"} or not isinstance(args.get("compare", False), bool):
            raise ValueError("Для отчёта допустимы compare и chart")
        if dataset is None and not results:
            raise ValueError("Сначала получи данные")
        if dataset is not None and args.get("compare"):
            raise ValueError("Сравни строки query в SQL или Python")
        notes = [] if dataset is not None else _measurement_notes(results, args.get("compare", False))
        if calculation:
            notes.append(calculation)
        data = dataset
        if data is None and (len(results) > 1 or "chart" in args):
            data = QueryResult(
                "Сравнение" if args.get("compare") else "Показатели", "",
                ["Показатель", "Область", "Период", "Значение"],
                [{"Показатель": _LABELS[r.metric], "Область": r.scope, "Период": r.period,
                  "Значение": r.value} for r in results],
            )
        if "chart" in args:
            chart_data = dataset or QueryResult(
                "Статистика бота", results[0].scope, ["metric", "scope", "period", "value"],
                [{**asdict(r), "metric": _LABELS[r.metric]} for r in results],
            )
            image = await asyncio.to_thread(render_chart, chart_data, args["chart"])
        if data is not None:
            blocks = [f"<h2>{escape(data.title)}</h2>"]
            if data.context:
                blocks.append(f"<p><i>{escape(data.context)}</i></p>")
            if image is not None:
                blocks.append('<img src="tg://photo?id=chart"/>')
            blocks.extend(f"<p>{note}</p>" for note in notes)
            blocks.append(data.rich_table(collapsible=image is not None))
            rich_body = "".join(blocks)
        lines = [dataset.render_html()] if dataset is not None else _measurement_lines(results)
        return tg.join(*lines, *notes, sep="\n\n")

    async def unsupported(args: dict) -> str:
        return "По доступным показателям на этот вопрос ответить не могу."

    tools = {
        "catalog": AgentTool(catalog),
        "query": AgentTool(query),
        "measure": AgentTool(measure),
        "python": AgentTool(python),
        "report": AgentTool(report, final=True),
        "unsupported": AgentTool(unsupported, final=True),
    }
    text = await run_admin_agent(ctx, question, prompt, tools)
    if not can_analyze(ctx):
        return ADMIN_REQUIRED
    if rich_body is not None:
        return TableReport(rich_body, ChartReport(text, image) if image is not None else text)
    return text
