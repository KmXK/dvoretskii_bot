import asyncio
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from html import escape, unescape
from math import isfinite
from pathlib import Path

from steward.framework import FeatureContext
from steward.framework import text as tg
from steward.metrics.base import MetricQueryError

_FIELDS = {
    "users": "id username first_name is_bot monkeys",
    "chats": "id name",
    "bill_persons": "id telegram_id",
    "chat_nicknames": "chat_id person_id nick",
    "bills_v2": "id author_person_id origin_chat_id created_at closed closed_at currency distribution_status",
    "bill_payments_v2": "id debtor creditor amount_minor status created_at settled_at initiated_chat_id",
    "bill_activity": "id bill_id created_at actor_telegram_id currency",
    "tennis_sessions": "id chat_id player_a_id player_b_id player_a2_id player_b2_id started_at ended_at sport",
    "incidents": "id chat_id author_id created_at status closed_at closed_by",
    "todo_items": "id chat_id is_done",
    "feature_requests": "id author_id creation_timestamp chat_id priority status",
    "curse_streaks": "user_id days last_finalized_date last_curse_date curses_on_last_curse_date",
    "curse_punishment_debts": "id user_id rule_id punishment_count interest_percent paid_since_interest",
    "rewards": "id name",
}
_SCHEMA = {t: fields.split() for t, fields in _FIELDS.items()}
_SCHEMA.update(
    {
        "user_chats": ["user_id", "chat_id"],
        "user_rewards": ["user_id", "reward_id"],
        "tennis_matches": ["session_id", "started_at", "ended_at", "winner", "score_a", "score_b"],
        "bill_transactions": [
            "bill_id",
            "creditor",
            "unit_price_minor",
            "quantity",
            "source",
            "created_at",
        ],
        "feature_votes": ["request_id", "user_id"],
        "belarus_daily_guesses": ["day", "user_id", "round", "region", "distance_m", "points"],
        "periods": ["period"],
        "metrics": ["metric", "period", "user_id", "chat_id", "user_name", "chat_name", "labels", "value"],
    }
)
SCHEMA_DESCRIPTION = "\n".join(f"{t}({', '.join(c)})" for t, c in _SCHEMA.items())
_IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_NAME = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
_MAX_ROWS = 30_000


def visible_report_text(fragment: tg.Html) -> str:
    """Statistics use only bold and italic elements around escaped literals."""
    return unescape(re.sub(r"</?[bi]>", "", fragment))


def display_number(value: int | float) -> str:
    number = format(value, ",").removesuffix(".0")
    return number.replace(",", "\u202f").replace(".", ",")


def _cell(column: str, value) -> str:
    if value is None:
        return "нет данных"
    if isinstance(value, (int, float)) and "id" not in re.split(r"[\W_]+", column.casefold()):
        return display_number(value)
    return str(value)


@dataclass
class QueryResult:
    title: str
    context: str
    columns: list[str]
    rows: list[dict]

    def render(self, limit=2800):
        lines = [self.title, self.context, " · ".join(self.columns)]
        used = sum(len(line.encode("utf-16-le")) // 2 + 1 for line in lines)
        for idx, row in enumerate(self.rows):
            line = " · ".join("—" if v is None else str(v) for v in row.values())
            used += len(line.encode("utf-16-le")) // 2 + 1
            if used > limit:
                lines.append(f"Показано строк: {idx} из {len(self.rows)}")
                break
            lines.append(line)
        if not self.rows:
            lines.append("Нет строк для выбранных условий.")
        return "\n".join(lines)

    def render_html(self) -> tg.Html:
        header = tg.join(tg.bold(self.title), tg.italic(self.context), sep="\n")
        if not self.rows:
            return tg.join(header, "Нет строк для выбранных условий.", sep="\n\n")

        label_counts = (
            len(self.columns) == 2
            and self.columns[1].casefold() in {"количество", "всего", "count"}
            and all(isinstance(row[self.columns[0]], str) for row in self.rows)
        )
        separator = "\n" if label_counts or len(self.columns) == 1 else "\n\n"
        rows = []
        used = len(visible_report_text(header).encode("utf-16-le")) // 2 + 2
        for row in self.rows:
            if label_counts:
                label, count = self.columns
                line = tg.join(row[label], " — ", tg.bold(_cell(count, row[count])))
            else:
                fields = [tg.join(col, " — ", tg.bold(_cell(col, row[col]))) for col in self.columns]
                line = tg.join(*fields, sep="\n")
            used += len(visible_report_text(line).encode("utf-16-le")) // 2 + len(separator)
            if used > 2800:
                rows.append(tg.italic(f"Показано строк: {len(rows)} из {len(self.rows)}"))
                break
            rows.append(line)
        return tg.join(header, tg.join(*rows, sep=separator), sep="\n\n")

    def rich_table(self, *, collapsible: bool) -> str:
        if not self.rows:
            return "<p>Нет строк для выбранных условий.</p>"

        numeric = {
            col for col in self.columns
            if all(row[col] is None or isinstance(row[col], (int, float)) for row in self.rows)
        }
        heading = []
        for col in self.columns:
            align = "right" if col in numeric else "left"
            heading.append(f'<th align="{align}">{escape(col)}</th>')
        table_start = "<table striped compact><tr>" + "".join(heading) + "</tr>"
        rows = []
        # Leave room for headings, notes and the surrounding blocks in the rich message.
        remaining = 24000
        for row in self.rows[:480]:
            values = [_cell(col, row[col]) for col in self.columns]
            remaining -= sum(map(len, values))
            if remaining < 0:
                break
            cells = []
            for col, value in zip(self.columns, values):
                align = "right" if col in numeric else "left"
                cells.append(f'<td align="{align}">{escape(value)}</td>')
            rows.append("<tr>" + "".join(cells) + "</tr>")

        def table(body: list[str]) -> str:
            return table_start + "".join(body) + "</table>"

        shown = len(rows)
        if collapsible:
            html = f"<details><summary>Данные графика · {shown}</summary>{table(rows)}</details>"
        elif shown > 12:
            html = table(rows[:8]) + (
                f"<details><summary>Ещё строк: {shown - 8}</summary>{table(rows[8:])}</details>"
            )
        else:
            html = table(rows)
        if shown < len(self.rows):
            html += f"<footer>Показано строк: {shown} из {len(self.rows)}</footer>"
        return html


def _records(db, table):
    if table in ("user_chats", "user_rewards"):
        key = "chat_ids" if table == "user_chats" else "reward_ids"
        for user in db.users:
            for item in set(getattr(user, key)):
                yield (user.id, item)
    elif table == "feature_votes":
        for request in db.feature_requests:
            for uid in request.votes:
                yield (request.id, uid)
    elif table == "tennis_matches":
        for session in db.tennis_sessions:
            for match in session.matches:
                yield (
                    session.id,
                    match.started_at.isoformat(),
                    match.ended_at.isoformat() if match.ended_at else None,
                    match.winner,
                    match.score_a,
                    match.score_b,
                )
    elif table == "bill_transactions":
        for bill in db.bills_v2:
            for tx in bill.transactions:
                yield (
                    bill.id,
                    tx.creditor,
                    tx.unit_price_minor,
                    tx.quantity,
                    tx.source,
                    tx.created_at.isoformat(),
                )
    elif table == "belarus_daily_guesses":
        for day, board in db.belarus_days.items():
            for uid, attempt in board.attempts.items():
                for index, (place, guess) in enumerate(zip(board.rounds, attempt.guesses), 1):
                    yield (day, int(uid), index, place.region, guess.distance_m, guess.points)
    else:
        for record in getattr(db, table):
            values = [getattr(record, key) for key in _SCHEMA[table]]
            yield tuple(v.isoformat() if isinstance(v, date) else v for v in values)


def _windows(args, now):
    first = date.fromisoformat(args["start"])
    last = date.fromisoformat(args["end"])
    if not now.date() - timedelta(days=540) <= first <= last <= now.date():
        raise ValueError("Выбери даты за последние 540 дней по Минску")
    bucket = args.get("bucket", "period")
    if bucket not in ("period", "hour", "day", "week", "month"):
        raise ValueError("Неизвестный шаг группировки")
    begin = datetime.combine(first, time.min, now.tzinfo)
    end = min(datetime.combine(last + timedelta(days=1), time.min, now.tzinfo), now)
    windows = []
    while begin < end:
        if bucket == "month":
            stop = (begin.replace(day=28) + timedelta(days=4)).replace(day=1)
        elif bucket == "week":
            stop = begin + timedelta(days=7 - begin.weekday())
        elif bucket == "period":
            stop = end
        else:
            stop = begin + (timedelta(days=1) if bucket == "day" else timedelta(hours=1))
        stop = min(stop, end)
        if len(windows) >= 96:
            raise ValueError("Больше 96 интервалов. Увеличь шаг группировки.")
        end_ts = int(stop.timestamp())
        seconds = end_ts - int(begin.timestamp())
        if seconds > 0:
            label = begin.strftime("%Y-%m-%d %H:00" if bucket == "hour" else "%Y-%m-%d")
            windows.append((label, f"[{seconds}s] @ {end_ts}"))
        begin = stop
    return windows


async def _metric_rows(ctx, args, names, now):
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 24
        or not all(isinstance(n, str) and len(n) <= 128 and _NAME.fullmatch(n) for n in names)
    ):
        raise ValueError("Передай от 1 до 24 имён метрик")
    filters = args.get("filters", {})
    if not isinstance(filters, dict) or len(filters) > 12:
        raise ValueError("Некорректные фильтры меток")
    matchers = ['job="bot"']
    for k, v in filters.items():
        if (
            not _IDENTIFIER.fullmatch(k)
            or k in ("job", "__name__")
            or not isinstance(v, str)
            or len(v) > 128
        ):
            raise ValueError("Фильтр должен содержать имя метки и короткое строковое значение")
        matchers.append(f"{k}={json.dumps(v, ensure_ascii=False)}")
    choices = {
        "increase": "increase",
        "last": "last_over_time",
        "avg": "avg_over_time",
        "min": "min_over_time",
        "max": "max_over_time",
    }
    groups = {}
    for name in sorted(set(names)):
        default = "increase" if name.endswith(("_total", "_count", "_sum", "_bucket")) else "last"
        op = args.get("rollup", "auto")
        function = choices.get(default if op == "auto" else op)
        if function is None:
            raise ValueError("Неизвестная операция rollup")
        groups.setdefault(function, []).append(name)
    dimensions = args.get("group_by")
    if dimensions is not None and (
        not isinstance(dimensions, list)
        or len(dimensions) > 12
        or not all(isinstance(d, str) and _IDENTIFIER.fullmatch(d) and d != "__name__" for d in dimensions)
    ):
        raise ValueError("group_by должен содержать имена меток")

    def id_value(labels, key):
        val = labels.get(key, "")
        if val.removeprefix("-").isdecimal():
            return int(val)
        return "inline" if key == "chat_id" and val == "inline" else None

    rows = []
    seen = set()
    for period, window in _windows(args, now):
        for function, group in groups.items():
            selectors = ",".join([*matchers, '__name__=~"' + "|".join(group) + '"'])
            expr = f"{function}({{{selectors}}}{window}) keep_metric_names"
            if dimensions is not None:
                keys = ", ".join(["__name__", *dimensions])
                expr = f"sum by ({keys}) ({expr})"
            remaining = _MAX_ROWS - len(rows)
            samples = await asyncio.wait_for(
                ctx.metrics.query(f"limit_offset({remaining + 1}, 0, {expr})", strict=True), 15
            )
            if len(samples) > remaining:
                raise ValueError("Больше 30 000 рядов. Добавь group_by, фильтр меток или сузь период.")
            for sample in samples:
                labels = sample.labels
                metric = labels.get("__name__")
                if metric not in group:
                    raise MetricQueryError("VictoriaMetrics returned an unexpected series")
                if not isfinite(sample.value):
                    continue
                rows.append(
                    (
                        metric,
                        period,
                        id_value(labels, "user_id"),
                        id_value(labels, "chat_id"),
                        labels.get("user_name"),
                        labels.get("chat_name"),
                        json.dumps(labels, ensure_ascii=False),
                        sample.value,
                    )
                )
                seen.add(metric)
    return rows, sorted(set(names) - seen)


async def _select(sql, tables):
    packet = json.dumps({"sql": sql, "tables": tables}, ensure_ascii=False).encode()
    if len(packet) > 12_000_000:
        raise ValueError("Набор данных слишком большой. Сузь запрос.")
    worker = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-S",
        str(Path(__file__).with_name("analytics_sql_worker.py")),
        env={"PYTHONIOENCODING": "utf-8"},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(worker.communicate(packet), 8)
    finally:
        if worker.returncode is None:
            worker.kill()
            await worker.wait()
    if worker.returncode:
        raise ValueError("Запрос превысил ресурсы. Упрости выборку.")
    result = json.loads(output)
    if "error" in result:
        raise ValueError(result["error"])
    return result["columns"], [dict(zip(result["columns"], row)) for row in result["rows"]]


async def query_tables(
    ctx: FeatureContext,
    args: dict,
    now: datetime,
    saved: dict[str, QueryResult] | None = None,
) -> QueryResult:
    saved = saved or {}
    if args.keys() - {
        "title",
        "sql",
        "tables",
        "metrics",
        "start",
        "end",
        "bucket",
        "filters",
        "rollup",
        "group_by",
    }:
        raise ValueError("Неизвестный параметр query")
    sql, title = args.get("sql"), args.get("title")
    if (
        not isinstance(sql, str)
        or not 1 <= len(sql) <= 8000
        or not isinstance(title, str)
        or not 1 <= len(title) <= 120
    ):
        raise ValueError("Нужны sql и короткий заголовок title")
    selected = args.get("tables", [])
    if not isinstance(selected, list) or not all(
        isinstance(t, str) and (t in saved or t in _SCHEMA) and t not in ("periods", "metrics")
        for t in selected
    ):
        raise ValueError("Неизвестная таблица")
    tables = {}
    total_rows = 0
    for table in set(selected):
        if table in saved:
            source = saved[table]
            tables[table] = (source.columns, [list(row.values()) for row in source.rows])
            total_rows += len(source.rows)
            continue
        rows = []
        for row in _records(ctx.repository.db, table):
            if total_rows >= _MAX_ROWS:
                raise ValueError(f"Слишком много строк в {table}")
            rows.append(row)
            total_rows += 1
        tables[table] = (_SCHEMA[table], rows)
    context = "Источник: " + ", ".join(
        f"{saved[t].title} ({saved[t].context[:120]})" if t in saved else t for t in sorted(tables)
    )
    if args.get("metrics"):
        if not all(isinstance(args.get(key), str) for key in ("start", "end")):
            raise ValueError("Для метрик нужны даты start и end")
        rows, missing = await _metric_rows(ctx, args, args["metrics"], now)
        tables["metrics"] = (_SCHEMA["metrics"], rows)
        tables["periods"] = (_SCHEMA["periods"], [(label,) for label, _ in _windows(args, now)])
        days = [date.fromisoformat(args[key]).strftime("%d.%m.%Y") for key in ("start", "end")]
        context = " — ".join(dict.fromkeys(days)) + " по Минску"
        if missing:
            context += " · Нет наблюдений: " + ", ".join(missing[:4])
            if len(missing) > 4:
                context += f" и ещё {len(missing) - 4}"
    elif args.keys() & {"start", "end", "bucket", "rollup", "filters", "group_by"}:
        raise ValueError("Для таблиц базы фильтруй даты и поля в самом SQL")
    if not tables:
        raise ValueError("Выбери источники через tables или metrics")
    columns, rows = await _select(sql, tables)
    if not selected and "metrics" in tables and not tables["metrics"][1]:
        rows = []
    return QueryResult(title, context, columns, rows)
