"""Choose a chart from authorized observations and render the original data."""
import asyncio
import json
import logging

from steward.features.stats.chart import activity_chart
from steward.features.stats.explore import explore_activity
from steward.features.stats.timeline import timeline_report
from steward.helpers.ai import Model, make_text_query, uses_openai_functions
from steward.helpers.analytics_chart import ChartReport
from steward.helpers.openai_provider import FunctionSession, function_schema

logger = logging.getLogger(__name__)

_STYLES = ["trend", "compare", "calendar", "ranking", "donut"]
_CHOICE = (
    "Выбери один самый содержательный график из доступной статистики. Ищи заметный пик, "
    "различия в ритме двух показателей или неожиданный состав категорий. Учитывай пропуски "
    "и неполные крайние интервалы. Для timeline выбери trend, calendar (дни за несколько недель) "
    "или compare (два связанных ряда с общей осью времени и независимыми шкалами). "
    "Для categories выбери ranking или donut для долей до шести категорий. "
    "primary — id первого ряда, secondary — id второго только для compare, иначе null."
)


async def _select(ctx, choices):
    messages = [("user", json.dumps(choices, ensure_ascii=False))]
    if uses_openai_functions():
        ids = [row["id"] for row in choices["candidates"]]
        schema = function_schema("plot", "Построить выбранный график.", {
            "primary": {"type": "string", "enum": ids},
            "secondary": {"type": ["string", "null"], "enum": [*ids, None]},
            "style": {"type": "string", "enum": _STYLES},
        })
        session = FunctionSession(ctx.user_id, messages)
        name, args = await session.next_call(_CHOICE + " Вызови plot.", [schema], required=True)
        return args if name == "plot" else {}
    prompt = _CHOICE + ' Верни только JSON вида {"primary":"id","secondary":null,"style":"trend"}.'
    return json.loads(await make_text_query(ctx.user_id, Model.SMART, messages, prompt, provider_timeout=25))


def _layout(candidates, selection):
    if not isinstance(selection, dict):
        selection = {}
    by_id = {row["id"]: row for row in candidates}
    primary = by_id.get(str(selection.get("primary"))) or candidates[0]
    secondary = by_id.get(str(selection.get("secondary")))
    style = selection.get("style")
    if primary["shape"] == "categories":
        donut = style == "donut" and 2 <= primary["points"] <= 6 and primary["max"] > 0
        return primary, None, "donut" if donut else "ranking"
    if style == "calendar" and primary["group_by"] == "day" and primary["points"] >= 14:
        return primary, None, "calendar"
    if style not in ("trend", "calendar"):
        peers = [row for row in candidates if row["group_by"] == primary["group_by"]
                 and row["id"] != primary["id"] and row["varies"]]
        if peers:
            return primary, secondary if secondary in peers else peers[0], "compare"
    return primary, None, "trend"


async def suggest_chart(ctx, scope, period, allowed):
    choices, datasets = await explore_activity(ctx, scope, period)
    candidates = choices["candidates"]
    result = "error"
    try:
        if not allowed(ctx):
            result = "revoked"
            return ChartReport("Доступ к статистике изменился.", b"")
        if not candidates:
            if choices["unavailable"]:
                result = "unavailable"
                return ChartReport("Не удалось получить достаточно данных для графика. Попробуй чуть позже.", b"")
            result = "empty"
            return ChartReport("За этот период нет наблюдений для графика. Попробуй другой период.", b"")
        if any(c["varies"] for c in candidates):
            candidates = choices["candidates"] = [c for c in candidates if c["varies"]]
        try:
            async with asyncio.timeout(35):
                selection = await _select(ctx, choices)
        except Exception as error:
            logger.warning("Chart selection failed (%s)", type(error).__name__)
            selection = {}
        primary, secondary, style = _layout(candidates, selection)
        data = datasets[primary["id"]]
        if primary["shape"] == "categories":
            report = await asyncio.to_thread(activity_chart, data, primary["group_by"], style)
        else:
            other = datasets[secondary["id"]] if secondary else None
            report = await asyncio.to_thread(timeline_report, data, other, style)
        result = style if report.png else "empty"
        return report
    finally:
        ctx.metrics.inc("bot_ai_chart_total", {"scope": scope, "result": result})
        logger.info("Chart exploration scope=%s candidates=%d result=%s", scope, len(candidates), result)
