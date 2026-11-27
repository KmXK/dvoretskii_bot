import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.delayed_action_handler import DelayedActionHandler
from steward.delayed_action.bill_payment_reminder import BillPaymentReminderGenerator
from steward.delayed_action.reminder import ReminderGenerator
from tests.conftest import make_repository


async def test_overdue_payment_does_not_block_new_reminder_or_send_old_alerts():
    now = datetime.now(timezone.utc)
    repo = make_repository()
    bill = SimpleNamespace(generator=BillPaymentReminderGenerator((now - timedelta(days=2, hours=1)).replace(tzinfo=None)),
                           execute=AsyncMock())
    reminder = SimpleNamespace(generator=ReminderGenerator(now - timedelta(seconds=1)))
    repo.db.delayed_actions = [bill, reminder]
    consumed = asyncio.Event()

    async def deliver(ctx):
        repo.db.delayed_actions.remove(reminder)
        consumed.set()
        await repo.save()

    reminder.execute = AsyncMock(side_effect=deliver)
    queue = DelayedActionHandler(repo, MagicMock(), MagicMock(), MagicMock())
    worker = asyncio.create_task(queue.start())
    try:
        await asyncio.wait_for(consumed.wait(), timeout=1)
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker
    bill.execute.assert_not_awaited()
    reminder.execute.assert_awaited_once()
    assert bill.generator.fire_at == now + timedelta(hours=7)


async def test_overdue_maintenance_runs_once_and_new_updates_interrupt_wait():
    repo = make_repository()
    queue = DelayedActionHandler(repo, MagicMock(), MagicMock(), MagicMock())
    worker = asyncio.create_task(queue.start())
    try:
        await asyncio.sleep(0)
        processed = asyncio.Event()
        job = SimpleNamespace(generator=ReminderGenerator(datetime.now(timezone.utc) - timedelta(days=1)))

        async def run(ctx):
            repo.db.delayed_actions.remove(job)
            processed.set()

        job.execute = AsyncMock(side_effect=run)
        repo.db.delayed_actions.append(job)
        await repo.save()
        await asyncio.wait_for(processed.wait(), timeout=1)
        job.execute.assert_awaited_once()
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker


def test_missed_daily_reminder_advances_to_allowed_day_at_original_clock():
    friday = datetime(2026, 11, 27, 20, tzinfo=timezone.utc)
    gen = ReminderGenerator(friday - timedelta(days=1, hours=14), 86400, 4, [0, 1, 2, 3, 4])
    assert gen.get_next(friday) == datetime(2026, 11, 30, 6, tzinfo=timezone.utc)
    assert gen.repeat_remaining == 4
