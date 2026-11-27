import asyncio
import logging
from datetime import datetime, timedelta, timezone
from inspect import isawaitable

from telegram.ext import ExtBot
from telethon import TelegramClient

from steward.data.repository import Repository
from steward.delayed_action.base import DelayedAction
from steward.delayed_action.context import DelayedActionContext
from steward.delayed_action.generators.base import LATE_TOLERANCE
from steward.metrics.base import MetricsEngine

logger = logging.getLogger(__name__)


default_actions: list[DelayedAction] = []


class DelayedActionHandler:
    def __init__(
        self,
        repository: Repository,
        bot: ExtBot[None],
        client: TelegramClient,
        metrics: MetricsEngine,
    ):
        self._repository = repository
        self._bot = bot
        self._client = client
        self._metrics = metrics
        self._update_future: asyncio.Future[None] = asyncio.Future()
        self._repository.subscribe_on_save(self._on_save)

    def _on_save(self) -> None:
        if not self._update_future.done():
            self._update_future.set_result(None)

    async def start(self):
        context = DelayedActionContext(self._repository, self._bot, self._client, self._metrics)

        while True:
            logger.info("Checking delayed actions...")
            nearest_time, actions = await self._get_nearest_actions()
            logger.info(
                f"Nearest actions count: {len(actions)}. Time to execute: {nearest_time.isoformat()}"
            )

            timeout = max(0, (nearest_time - datetime.now(timezone.utc)).total_seconds())
            if timeout:
                done, _ = await asyncio.wait([self._update_future], timeout=timeout)
                if done:
                    self._update_future = asyncio.get_running_loop().create_future()
                    continue

            lag = datetime.now(timezone.utc) - nearest_time
            if lag >= LATE_TOLERANCE:
                logger.warning("Rechecking delayed actions after waiting %s past deadline", lag)
                continue

            # waited -> execute actions
            for action in actions:
                logger.info(f"Executing action: {action}")
                await action.execute(context)

    async def _get_nearest_actions(self) -> tuple[datetime, list[DelayedAction]]:
        nearest_delayed_actions: list[DelayedAction] = []
        min_waiting_time = datetime.max.replace(tzinfo=timezone.utc) - timedelta(days=1)

        now = datetime.now(timezone.utc)

        has_deleted = False

        for action in list(self._repository.db.delayed_actions):
            nearest_time = action.generator.get_next(now)
            if isawaitable(nearest_time):
                nearest_time = await nearest_time

            if nearest_time is None:
                logging.debug(f"Delayed action is removed {action}")
                self._repository.db.delayed_actions.remove(action)
                has_deleted = True
                continue

            if nearest_time.tzinfo is None:
                nearest_time = nearest_time.replace(tzinfo=timezone.utc)

            nearest_time = max(nearest_time, now)
            if min_waiting_time == nearest_time:
                nearest_delayed_actions.append(action)
            elif min_waiting_time > nearest_time:
                nearest_delayed_actions = [action]
                min_waiting_time = nearest_time

        if has_deleted:
            await self._repository.save()

        return min_waiting_time, nearest_delayed_actions
