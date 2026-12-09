"""HTTP endpoints for stats."""
from aiohttp import web

from steward.api.metrics_explorer import (
    handle_metrics_catalog,
    handle_metrics_range,
    handle_metrics_vm_proxy,
)
from steward.data.repository import Repository
from steward.features.stats.service import (
    PERIOD_LABELS, SCOPE_LABELS, STATS, Period, Scope, monkey_leaderboard, promql,
)
from steward.metrics.base import MetricsEngine


async def handle_chat_stats(request: web.Request):
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    try:
        chat_id = int(request.query.get("chat_id") or 0)
        top_n = int(request.query.get("top", "15"))
    except ValueError:
        return web.json_response({"error": "chat_id and top must be integers"}, status=400)
    period = request.query.get("period", "day")
    scope = request.query.get("scope", "chat")

    try:
        scope_enum = Scope(scope)
    except ValueError:
        scope_enum = Scope.CHAT
    try:
        period_enum = Period(period)
    except ValueError:
        period_enum = Period.DAY

    sections = []
    for stat in STATS:
        if stat.is_db:
            entries = monkey_leaderboard(repository, scope_enum, chat_id, top_n)
            items = [{"name": name, "value": val, "emoji": "🐵"} for name, val in entries]
            sections.append({"label": stat.label, "items": items})
        else:
            try:
                result = await metrics.query(promql(stat, scope_enum, period_enum, chat_id, top_n=top_n))
                items = [
                    {"name": s.labels.get("user_name", s.labels.get("user_id", "?")), "value": int(s.value) if s.value == int(s.value) else round(s.value, 1)}
                    for s in result
                ]
                sections.append({"label": stat.label, "items": items})
            except Exception:
                sections.append({"label": stat.label, "items": []})

    return web.json_response({
        "scope": SCOPE_LABELS.get(scope_enum, ""),
        "period": PERIOD_LABELS.get(period_enum, ""),
        "sections": sections,
    })


def register_routes(app):
    app.router.add_get("/api/chat-stats", handle_chat_stats)
    app.router.add_get("/api/metrics/catalog", handle_metrics_catalog)
    app.router.add_get("/api/metrics/range", handle_metrics_range)
    app.router.add_get("/api/metrics/vm/{vm_path:.+}", handle_metrics_vm_proxy)
