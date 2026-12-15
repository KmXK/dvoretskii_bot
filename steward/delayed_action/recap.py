import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram.error import TelegramError

from steward.delayed_action.base import DelayedAction
from steward.delayed_action.context import DelayedActionContext
from steward.delayed_action.reminder import ReminderGenerator
from steward.helpers.class_mark import class_mark

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")


def preparation_time(year: int) -> datetime:
    return datetime(year, 11, 29, 9, tzinfo=MSK)


def opening_time(year: int) -> datetime:
    return datetime(year, 12, 1, 9, tzinfo=MSK)


def recap_is_open(now: datetime) -> bool:
    local = now.astimezone(MSK)
    return local >= opening_time(local.year)


@dataclass
@class_mark("delayed_action/recap_notice")
class RecapNotice(DelayedAction):
    generator: ReminderGenerator
    chat_id: int

    @classmethod
    def schedule(cls, chat_id: int, now: datetime) -> "RecapNotice":
        today = now.astimezone(MSK).date()
        for event in (preparation_time(today.year), opening_time(today.year)):
            if today <= event.date():
                return cls(ReminderGenerator(event), chat_id)
        return cls(ReminderGenerator(preparation_time(today.year + 1)), chat_id)

    async def execute(self, context: DelayedActionContext):
        now = datetime.now(MSK)
        preparation = preparation_time(now.year)
        opening = opening_time(now.year)
        if recap_is_open(now):
            text = f"🎉 /recap за {now.year} год открыт для всех до конца 31 декабря."
            next_fire = preparation_time(now.year + 1)
        elif now >= preparation:
            text = "🔔 Пора подготовить /recap. 1 декабря в 09:00 МСК команда откроется для всех."
            next_fire = opening
        else:
            # Both notices from the previous season have expired.
            text = None
            next_fire = preparation

        from steward.features.recap import RecapFeature
        if text and context.repository.is_capability_enabled(self.chat_id, RecapFeature):
            try:
                await context.bot.send_message(self.chat_id, text)
            except TelegramError:
                logger.exception("Failed to send recap notice")
                next_fire = min(next_fire, now + timedelta(minutes=5))

        self.generator.next_fire = next_fire
        await context.repository.save()
