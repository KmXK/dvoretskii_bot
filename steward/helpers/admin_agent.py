import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pyrate_limiter import BucketFullException

from steward.framework import FeatureContext
from steward.framework.access import can_analyze
from steward.helpers.agent_protocol import parse_action
from steward.helpers.ai import Model, make_text_query
from steward.metrics.base import MetricQueryError

logger = logging.getLogger(__name__)

ADMIN_REQUIRED = "Статистика агента доступна только администраторам бота в личке."


@dataclass(frozen=True)
class AgentTool:
    execute: Callable[[dict], Awaitable[str]]
    final: bool = False


async def run_admin_agent(
    ctx: FeatureContext, question: str, prompt: str, tools: dict[str, AgentTool],
) -> str:
    history = [("user", question)]
    for _ in range(8):
        if not can_analyze(ctx):
            return ADMIN_REQUIRED
        try:
            raw = await make_text_query(
                ctx.user_id, Model.SMART, history, prompt, provider_timeout=20,
            )
        except BucketFullException:
            return "Слишком много запросов. Попробуй чуть позже."
        except Exception:
            logger.exception("Admin agent model failed")
            return "Не удалось обработать вопрос. Попробуй позже."
        if not can_analyze(ctx):
            return ADMIN_REQUIRED
        try:
            if not isinstance(raw, str):
                return "Не удалось прочитать ответ модели. Попробуй позже."
            name, action = parse_action(raw)
            tool = tools.get(name)
            if tool is None:
                raise ValueError("Неизвестный инструмент")
            observation = await tool.execute(action)
            if not can_analyze(ctx):
                return ADMIN_REQUIRED
            if tool.final:
                return observation
        except (ValueError, TypeError) as exc:
            observation = f"Ошибка параметров: {exc}"
        except (MetricQueryError, TimeoutError):
            return "Не удалось получить статистику из VictoriaMetrics. Попробуй позже."
        history.extend([("assistant", raw[:2000]), ("user", "Результат инструмента:\n" + observation)])
    return "Не удалось собрать отчёт. Уточни показатель и период."
