"""HTTP endpoints for stats."""
from aiohttp import web

from steward.api.auth import require_user
from steward.api.metrics_explorer import (
    handle_metrics_catalog,
    handle_metrics_range,
    handle_metrics_vm_proxy,
)
from steward.data.repository import Repository
from steward.features.stats.service import (
    PERIOD_LABELS, SCOPE_LABELS, STATS, Period, Scope, leaderboard_items,
)
from steward.metrics.base import MetricQueryError, MetricsEngine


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

    user_id = require_user(request)
    if not repository.is_admin(user_id) and (scope_enum == Scope.ALL or not repository.user_is_in_chat(user_id, chat_id)):
        return web.json_response({"error": "forbidden"}, status=403)
    if not 1 <= top_n <= 100:
        return web.json_response({"error": "top must be between 1 and 100"}, status=400)

    sections = []
    for stat in STATS:
        try:
            items = await leaderboard_items(repository, metrics, stat, scope_enum, period_enum, chat_id, top_n)
        except MetricQueryError:
            items = []
        sections.append({"label": stat.label, "items": items})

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
