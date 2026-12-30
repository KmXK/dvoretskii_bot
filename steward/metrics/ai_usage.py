"""Private per-attempt ledger and low-cardinality counters for VictoriaMetrics."""
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from time import time

from steward.helpers.ai_usage import COST_PARTS

logger = logging.getLogger(__name__)
DIMENSIONS = ("provider", "model", "operation", "feature", "actor", "chat", "slot", "ttl", "outcome")
COUNTS = ("tokens", "input", "output", "cached", "written", "reasoning", "image_input", "text_input",
          "audio_input", "audio_output", "searches", "tool_calls", "measured")
AMOUNTS = ("seconds", "elapsed", "cost", "savings", *COST_PARTS)
TOTALS = (*COUNTS, *AMOUNTS)
SCHEMA = ", ".join([*(f"{key} TEXT" for key in DIMENSIONS), *(f"{key} INTEGER" for key in COUNTS),
                    "ts INTEGER", *(f"{key} REAL" for key in AMOUNTS)])


class Ledger:
    def __init__(self, directory, metrics):
        self.path = directory / "ai-usage.sqlite3"
        self.metrics = metrics
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-usage")
        self.pruned = 0

    def __call__(self, row):
        self.worker.submit(self.write, row)
        labels = {key: row[key] for key in ("provider", "model", "operation")}
        self.metrics.inc("bot_ai_requests_total", dict(labels, outcome=row["outcome"]))
        self.metrics.observe("bot_ai_request_seconds", labels, row["elapsed"])
        for key in ("input", "output", "cached", "written", "reasoning", "audio_input", "audio_output", "image_input"):
            if row[key]:
                self.metrics.inc(f"bot_ai_{key}_tokens_total", labels, row[key])
        if row["cost"] is not None:
            self.metrics.inc("bot_ai_cost_usd_total", labels, row["cost"])
        elif row["outcome"] == "ok":
            self.metrics.inc("bot_ai_unpriced_total", labels)
        for part in COST_PARTS:
            if row[part]:
                self.metrics.inc("bot_ai_cost_component_usd_total", dict(labels, component=part), row[part])
        if row["tokens"]:
            self.metrics.inc("bot_ai_tokens_total", labels, row["tokens"])
        if row["written"] or row["cached"]:
            self.metrics.inc("bot_ai_cache_requests_total", labels)
        if row["searches"]:
            self.metrics.inc("bot_ai_search_calls_total", labels, row["searches"])
        if row["cached"]:
            self.metrics.inc("bot_ai_cache_hits_total", labels)

    def write(self, row):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(f"CREATE TABLE IF NOT EXISTS calls ({SCHEMA})")
                db.execute("CREATE INDEX IF NOT EXISTS by_time ON calls(ts)")
                db.execute(f"INSERT INTO calls ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                           tuple(row.values()))
                if row["ts"] - self.pruned >= 86400:
                    db.execute("DELETE FROM calls WHERE ts < ?", (row["ts"] - 180 * 86400,))
                    self.pruned = row["ts"]
        except (OSError, sqlite3.Error) as exc:
            logger.warning("AI ledger unavailable (%s)", type(exc).__name__)
            self.metrics.inc("bot_ai_ledger_errors_total", {"error": type(exc).__name__})


def report(path, days, filters):
    # Minsk calendar days, including the current day. SQL identifiers are fixed here.
    now = int(time())
    start = (now + 10800) // 86400 * 86400 - 10800 - (days - 1) * 86400
    step = 3600 if days == 1 else 86400
    result = dict(start=start, step=step, end=now, groups={}, series=[], totals=None)
    if not path.exists():
        return result
    where = ["ts BETWEEN ? AND ?"]
    params = [start, now]
    for key in DIMENSIONS:
        if filters.get(key):
            where.append(f"{key} = ?")
            params.append(filters[key])
    sums = ", ".join(f"SUM({k}) AS {k}" for k in TOTALS)
    select = f"""COUNT(*) AS calls, {sums}, COUNT(cost) AS priced,
        SUM(cached>0) AS hits, SUM(cached+written>0) AS eligible,
        SUM(outcome!='ok') AS errors, SUM(outcome='429') AS limited,
        SUM(outcome='ok' AND cost IS NULL) AS unpriced, SUM(outcome='ok' AND measured=0) AS missing,
        COUNT(savings) AS detailed,
        MIN(ts) AS first, MAX(ts) AS last"""
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='calls'").fetchone():
            return result

        def aggregate(expr, order):
            return [dict(row) for row in db.execute(
                f"SELECT {expr} AS name, {select} FROM calls WHERE {' AND '.join(where)} "
                f"GROUP BY 1 ORDER BY {order}", params)]

        totals = aggregate("'all'", "1")
        if totals:
            result["totals"] = totals[0]
            result["series"] = aggregate(f"(ts-{start})/{step}", "1")
            result["groups"] = {key: aggregate(key, "cost DESC, tokens DESC, calls DESC") for key in DIMENSIONS}
    return result
