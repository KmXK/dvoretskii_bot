import argparse
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from steward.bot.bot import Bot
from steward.data.repository import Repository
from steward.data.split_storage import SplitJsonStorage, database_directory
from steward.features.registry import application_handlers as get_handlers
from steward.helpers import ai_usage
from steward.metrics.ai_usage import Ledger
from steward.logging.configure import configure_logging
from steward.metrics import MetricsEngine, NoopMetricsEngine, PrometheusMetricsEngine

logger: logging.Logger


def main():
    load_dotenv()

    parser = argparse.ArgumentParser("bot")
    parser.add_argument("--prod", help="Use production environment", action="store_true")
    parser.add_argument("--log-file", help="Log to file")
    parser.add_argument("--debug", help="Debug mode", action="store_true")
    args = parser.parse_args()
    is_test = not args.prod

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    assert token

    configure_logging(token, args.log_file, args.debug, args.prod)

    repository = Repository(SplitJsonStorage(database_directory(), legacy=Path("db.json")))
    handlers = get_handlers(args.log_file)

    metrics_engine: MetricsEngine
    if os.environ.get("METRICS_ENABLED") == "true":
        metrics_port = int(os.environ.get("METRICS_PORT", "9090"))
        vm_url = os.environ.get("VICTORIAMETRICS_URL", "http://victoriametrics:8428")
        metrics_engine = PrometheusMetricsEngine(vm_url=vm_url)
        metrics_engine.start_server(metrics_port)
        logging.info(f"Metrics server started on port {metrics_port}")
    else:
        metrics_engine = NoopMetricsEngine()

    ai_usage.install(Ledger(database_directory(), metrics_engine))
    Bot(handlers, repository, metrics_engine).start(
        token,
        drop_pending_updates=is_test,
        local_server=os.environ.get("TELEGRAM_API_HOST") if not is_test else None,
    )


if __name__ == "__main__":
    main()
