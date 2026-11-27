import datetime
from abc import abstractmethod
from dataclasses import dataclass
from typing import Awaitable

type GeneratorResponse = datetime.datetime | None

LATE_TOLERANCE = datetime.timedelta(minutes=5)


def next_periodic_fire(scheduled: datetime.datetime, now: datetime.datetime, period: datetime.timedelta):
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=datetime.timezone.utc)
    delay = now - scheduled
    if delay >= LATE_TOLERANCE:
        return scheduled + (delay // period + 1) * period
    return scheduled


@dataclass
class Generator:
    @abstractmethod
    def get_next(
        self,
        now: datetime.datetime,
    ) -> GeneratorResponse | Awaitable[GeneratorResponse]:
        pass
