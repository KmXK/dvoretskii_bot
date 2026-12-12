"""One read-only query on an in-memory copy, in a resource-limited child process."""

import json
import math
import resource
import sqlite3
import sys
import time
from contextlib import closing

FUNCTIONS = set(
    """
    abs avg cast ceil ceiling char coalesce concat count cume_dist date datetime dense_rank
    exp first_value floor format glob group_concat hex ifnull iif instr json_array_length
    json_extract json_type lag last_value lead length like ln log log10 lower ltrim
    max min mod nth_value ntile nullif percent_rank pow power printf rank replace
    round row_number rtrim sign sqrt strftime substr substring sum time total trim
    typeof unicode unixepoch upper -> ->>
""".split()
)


def select(data):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        for table, (columns, rows) in data["tables"].items():
            fields = ", ".join('"' + c.replace('"', '""') + '"' for c in columns)
            db.execute(f'CREATE TABLE "{table}" ({fields})')
            marks = ", ".join("?" for _ in columns)
            db.executemany(f'INSERT INTO "{table}" VALUES ({marks})', rows)
        db.execute("PRAGMA query_only=ON")
        db.create_function("lower", 1, lambda s: str(s).casefold() if s is not None else None)
        db.create_function("upper", 1, lambda s: str(s).upper() if s is not None else None)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 64_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 80)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 60)
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        deadline = time.monotonic() + 2
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)

        def authorize(action, first, second, database, trigger):
            if (
                action == sqlite3.SQLITE_SELECT
                or (action == sqlite3.SQLITE_READ and first in data["tables"])
                or (action == sqlite3.SQLITE_FUNCTION and second in FUNCTIONS)
            ):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        cursor = db.execute(data["sql"])
        columns = [c[0] for c in cursor.description or ()]
        if (
            not 1 <= len(columns) <= 16
            or len(columns) != len(set(columns))
            or any(not c or len(c) > 100 or "\0" in c for c in columns)
        ):
            raise ValueError("Используй до 16 разных коротких имён столбцов AS")
        rows = []
        size = 0
        for row in cursor:
            if len(rows) >= 500:
                raise ValueError("Больше 500 строк результата. Сгруппируй данные или уточни выборку.")
            for v in row:
                if isinstance(v, bytes) or (isinstance(v, str) and len(v) > 512):
                    raise ValueError("Слишком длинная строка или двоичные данные в результате")
                if isinstance(v, float) and not math.isfinite(v):
                    raise ValueError("Нечисловой результат расчёта")
            size += sum(len(str(v)) for v in row)
            if size > 200_000:
                raise ValueError("Результат слишком большой для отчёта")
            rows.append(row)
        return {"columns": columns, "rows": rows}


if __name__ == "__main__":
    if sys.platform == "darwin":
        # macOS aliases RLIMIT_AS to RLIMIT_RSS and rejects the Linux limit.
        # Bound SQLite's allocator in this isolated worker instead.
        with closing(sqlite3.connect(":memory:")) as db:
            limit, = db.execute("PRAGMA hard_heap_limit = 134217728").fetchone()
            if not 0 < limit <= 128 << 20:
                raise RuntimeError("SQLite memory limit unavailable")
    else:
        resource.setrlimit(resource.RLIMIT_AS, (192 << 20, 192 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    try:
        result = select(json.load(sys.stdin))
    except (sqlite3.Error, ValueError, MemoryError) as exc:
        result = {"error": str(exc)[:280] or "Превышен лимит памяти"}
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
