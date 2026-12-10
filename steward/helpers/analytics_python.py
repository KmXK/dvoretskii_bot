import asyncio
import json
from math import isfinite
from textwrap import indent

from pydantic_monty import AsyncMonty, MontyError, MontyRuntimeError, MontySyntaxError


_TABLE_RESULT = """
import json
if type(value) != list or not 1 <= len(value) <= 500:
    raise ValueError('Ожидается список из 1–500 строк')
for row in value:
    if type(row) != dict or not 1 <= len(row) <= 16:
        raise ValueError('Строка должна быть словарём')
    for key, cell in row.items():
        if type(key) != str or len(key) > 100 or type(cell) not in (int, float, str, type(None)):
            raise ValueError('Недопустимый столбец или значение')
        if type(cell) == str and len(cell) > 512:
            raise ValueError('Слишком длинная строка')
encoded = json.dumps(value, ensure_ascii=False)
if len(encoded) > 180000:
    raise ValueError('Слишком большой результат')
encoded
"""


async def calculate(code: str, rows: list[dict], *, table: bool = False) -> int | float | str | list[dict]:
    if not isinstance(code, str) or not code.strip() or len(code) > 4000:
        raise ValueError("Нужен код расчёта длиной до 4000 символов")
    source = "def calculate(rows):\n" + indent(code, "    ") + "\nvalue = calculate(rows)\n"
    source += _TABLE_RESULT if table else (
        "if type(value) not in (int, float, str):\n"
        "    raise ValueError('Верни число или короткую строку')\n"
        "value if len(str(value)) <= 500 else str(value)[:500]"
    )
    limits = {
        "max_memory": 2_000_000,
        "max_feed_duration_secs": 0.3,
        "max_total_sleep_secs": 0,
        "max_recursion_depth": 64,
        "max_suspensions": 8,
    }
    try:
        async with asyncio.timeout(5):
            async with AsyncMonty(max_processes=1, request_timeout=2) as pool:
                async with pool.checkout(limits=limits) as session:
                    output = await session.feed_run(
                        source, inputs={"rows": rows}, print_callback=lambda stream, text: None,
                    )
    except (MontyRuntimeError, MontySyntaxError) as exc:
        raise ValueError(f"Ошибка расчёта Python: {str(exc)[:240]}") from exc
    except (MontyError, TimeoutError) as exc:
        raise ValueError("Среда выполнения прервала расчёт") from exc
    if not table:
        return output
    values = json.loads(output)
    if any(row.keys() != values[0].keys() for row in values):
        raise ValueError("Все строки должны иметь одинаковые столбцы")
    if any(isinstance(v, float) and not isfinite(v) for row in values for v in row.values()):
        raise ValueError("В таблице есть бесконечность или NaN")
    return [{k: row[k] for k in values[0]} for row in values]
