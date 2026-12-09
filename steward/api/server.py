"""Build the HTTP application from the same feature catalog as the bot."""
import logging
from importlib import import_module

from aiohttp import web

from steward.api import auth_routes
from steward.api.auth import auth_middleware
from steward.api.bill_activity import activity_actor_middleware
from steward.data.repository import Repository
from steward.features.catalog import HTTP_MODULES
from steward.metrics.base import MetricsEngine

logger = logging.getLogger(__name__)


def create_app(repository: Repository, metrics: MetricsEngine, bot=None, handlers=None):
    app = web.Application(middlewares=[auth_middleware, activity_actor_middleware])
    app["repository"] = repository
    app["metrics"] = metrics
    app["bot"] = bot
    app["handlers"] = handlers or []

    auth_routes.register_routes(app)
    for module in HTTP_MODULES:
        import_module(module).register_routes(app)
    return app


async def start_api_server(repository: Repository, metrics: MetricsEngine, port: int = 8080, bot=None, handlers=None):
    app = create_app(repository, metrics, bot, handlers)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"API server started on port {port}")
