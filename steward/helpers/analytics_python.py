import asyncio
from textwrap import indent

from pydantic_monty import AsyncMonty, MontyError, MontyRuntimeError, MontySyntaxError


async def calculate(code: str, rows: list[dict]) -> str:
    if not isinstance(code, str) or not code.strip() or len(code) > 4000:
        raise ValueError("Нужен код расчёта длиной до 4000 символов")
    source = (
        "def calculate(rows):\n" + indent(code, "    ") + "\n"
        "value = calculate(rows)\n"
        "if type(value) not in (int, float, str):\n"
        "    raise ValueError('Верни число или короткую строку')\n"
        "str(value)[:500]"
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
                    return await session.feed_run(
                        source, inputs={"rows": rows}, print_callback=lambda stream, text: None,
                    )
    except (MontyRuntimeError, MontySyntaxError) as exc:
        raise ValueError(f"Ошибка расчёта Python: {str(exc)[:240]}") from exc
    except (MontyError, TimeoutError) as exc:
        raise ValueError("Среда выполнения прервала расчёт") from exc
