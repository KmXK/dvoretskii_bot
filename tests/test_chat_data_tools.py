from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from steward.data.models.bill_v2 import BillItemAssignment, BillPaymentV2, BillPerson, BillTransaction, BillV2
from steward.data.models.user import User
from steward.delayed_action.reminder import ReminderDelayedAction, ReminderGenerator
from steward.features.bills import BillsFeature
from steward.features.remind import RemindFeature
from steward.framework.types import from_chat_context
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, make_text_context


async def test_chat_reminders_match_the_chat_list_without_author_ids():
    ctx = from_chat_context(make_text_context("Напоминания"))
    feature = RemindFeature()
    feature.repository = ctx.repository
    ctx.repository.save = AsyncMock()
    now = datetime(2030, 1, 1, 6, tzinfo=timezone.utc)

    def reminder(number, chat, user, text):
        when = now + timedelta(hours=number)
        return ReminderDelayedAction(
            id=number, chat_id=chat, user_id=user, text=text,
            created_at=now, generator=ReminderGenerator(when),
        )

    ctx.repository.db.delayed_actions = [
        reminder(2, CHAT_ID, 77, "встреча"),
        reminder(3, DEFAULT_USER_ID, DEFAULT_USER_ID, "личное"),
        reminder(1, CHAT_ID, DEFAULT_USER_ID, "магазин"),
    ]
    assert await feature.chat_reminders(ctx) == [
        {"mine": True, "id": 1, "next_fire": "2030-01-01T07:00:00+00:00", "text": "магазин"},
        {"mine": False, "id": 2, "next_fire": "2030-01-01T08:00:00+00:00", "text": "встреча"},
    ]
    ctx.repository.save.assert_not_awaited()
    ctx.message.reply_text.assert_not_awaited()


async def test_debts_are_personal_even_for_admins_and_keep_currencies_separate():
    ctx = from_chat_context(make_text_context("Долги", chat_id=DEFAULT_USER_ID))
    feature = BillsFeature()
    feature.repository = ctx.repository
    ctx.repository.save = AsyncMock()
    db = ctx.repository.db
    db.admin_ids.add(ctx.user_id)
    assert await feature.my_debts(ctx) == []
    db.bill_persons = [
        BillPerson("me", "Автор", ctx.user_id),
        BillPerson("a", "Ира", description="реквизиты"),
        BillPerson("b", "Иван"),
    ]

    def tx(debtor, creditor, amount):
        return BillTransaction("tx", "Еда", creditor, amount, assignments=[BillItemAssignment(1, [debtor])])

    db.bills_v2 = [
        BillV2(1, "Общий", "me", ["me", "a", "b"], [tx("me", "a", 900), tx("b", "a", 500)]),
        BillV2(2, "Другой", "a", ["me", "a"], [tx("a", "me", 400)], currency="USD"),
        BillV2(3, "Закрытый", "a", ["me", "a"], [tx("me", "a", 100)], closed=True),
    ]
    db.bill_payments_v2 = [
        BillPaymentV2("p1", "me", "a", 350, "confirmed", bill_ids=[1]),
        BillPaymentV2("p2", "me", "a", 150, "pending", bill_ids=[1]),
    ]
    assert await feature.my_debts(ctx) == [
        {"direction": "i_owe", "person": "Ира", "currency": "BYN", "amount": "5.50 р"},
        {"direction": "owed_to_me", "person": "Ира", "currency": "USD", "amount": "$4"},
    ]
    db.bill_persons[1].telegram_id = 77
    db.bill_persons[1].telegram_username = "no_shared_chats"
    db.users = [User(ctx.user_id, chat_ids=[-10]), User(77, chat_ids=[-20])]
    hidden = await feature.my_debts(ctx)
    assert hidden and all(row["person"] == "?" for row in hidden)
    db.users[1].chat_ids.append(-10)
    assert (await feature.my_debts(ctx))[0]["person"] == "@no_shared_chats"
    group = from_chat_context(make_text_context("Долги", repo=ctx.repository))
    with pytest.raises(ValueError, match="личке"):
        await feature.my_debts(group)
    ctx.repository.save.assert_not_awaited()
    ctx.message.reply_text.assert_not_awaited()
