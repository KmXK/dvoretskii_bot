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


@pytest.fixture
def providers():
    from steward.features.registry import application_handlers

    ctx = from_chat_context(make_text_context("Дворецкий"))
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.update({"trackers", "chat_meta", "stats"})
    ctx.repository.save = AsyncMock()
    agent = handlers[-2]

    async def read(name, **args):
        feature, spec = agent._available(ctx)[name]
        assert spec.confirm is None
        return await spec.func(feature, ctx, **spec.arguments(args))

    return ctx, read


async def test_feature_visibility_respects_current_chat_settings_and_private_tools(providers):
    ctx, read = providers
    features = str(await read("chat_features"))
    assert "activity" in features and "my_debts" not in features and "chat_incidents" in features
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    settings.disabled_features.add("incident")
    settings.enabled_capabilities.remove("stats")
    features = str(await read("chat_features"))
    assert "chat_incidents" not in features and "activity" not in features
    with pytest.raises(KeyError):
        await read("chat_incidents")
    with pytest.raises(ValueError):
        await read("chat_birthdays", chat_id=-2)


async def test_chat_providers_never_mix_other_chats_or_mutate_data(providers):
    from steward.data.models.birthday import Birthday
    from steward.data.models.channel_subscription import ChannelSubscription
    from steward.data.models.feature_request import FeatureRequest
    from steward.data.models.incident import Incident
    from steward.data.models.todo_item import TodoItem
    from steward.delayed_action.reminder import CompletedReminder

    ctx, read = providers
    db = ctx.repository.db
    now = datetime.now(timezone.utc)
    for chat, text in [(CHAT_ID, "Встреча"), (-2, "Секрет"), (DEFAULT_USER_ID, "Личное")]:
        db.birthdays.append(Birthday(text, 3, 10, chat, description="скрыто"))
        db.incidents.append(Incident(8, chat, ctx.user_id, text, now.timestamp()))
        db.channel_subscriptions.append(ChannelSubscription(778899, text, chat, [], 902, source="tiktok"))
        db.feature_requests.append(FeatureRequest(7, text, ctx.user_id, "скрыто", 0, 0, chat, notes=["скрыто"]))
        db.todo_items.append(TodoItem(4, chat, text, True))
        db.completed_reminders.append(CompletedReminder(5, chat, ctx.user_id, text, now, now))
    db.incidents.append(Incident(9, CHAT_ID, 778899, "чужое", now.timestamp()))
    db.feature_requests.append(FeatureRequest(10, "чужое", 778899, "скрыто", 0, 0, CHAT_ID))
    db.completed_reminders.append(CompletedReminder(6, CHAT_ID, 778899, "чужое", now, now))

    for name, params in [
        ("chat_birthdays", {"month": 10}), ("chat_incidents", {"mine": True}),
        ("chat_ideas", {"mine": True, "status": "open"}), ("chat_subscriptions", {"source": "tiktok"}),
        ("todo_list", {"status": "done"}), ("chat_reminders", {"status": "completed", "mine": True}),
    ]:
        rows = await read(name, **params)
        assert len(rows) == 1 and "Встреча" in str(rows)
        for hidden in ["Секрет", "Личное", "скрыто", "чужое", "778899", "user_id", "chat_id", str(ctx.user_id)]:
            assert hidden not in str(rows)
    assert await read("chat_birthdays", month=11) == []
    with pytest.raises(ValueError):
        await read("chat_birthdays", month=-1)
    assert await read("chat_incidents", status="resolved") == []
    assert await read("chat_ideas", status="done") == []
    assert await read("chat_subscriptions", source="telegram") == []
    assert await read("todo_list") == []
    assert await read("todo_list", status="all", query="СТРЕЧ") == [{"id": 4, "text": "Встреча", "done": True}]
    assert await read("chat_reminders", status="completed", query="несуществующее") == []
    ctx.repository.save.assert_not_awaited()
    ctx.message.reply_text.assert_not_awaited()


async def test_profile_only_returns_author_balance_and_reward_names(providers):
    from steward.data.models.reward import Reward

    ctx, read = providers
    ctx.repository.db.users = [User(ctx.user_id, monkeys=12, reward_ids=[3]), User(77, monkeys=398, reward_ids=[2])]
    ctx.repository.db.rewards = [Reward(2, "Секрет", ""), Reward(3, "Бонус", "", description="скрыто")]
    assert await read("my_profile") == {"monkeys": 12, "rewards": ["Бонус"]}
    with pytest.raises(ValueError):
        await read("my_profile", user_id=77)


async def test_crypto_quote_preserves_chart_preferences(providers, monkeypatch):
    from steward.features import crypto
    from steward.features.crypto.market import MarketUnavailable, Series, Snapshot

    ctx, read = providers
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    previous = settings.crypto
    fetch = AsyncMock(return_value=Snapshot("ETH", 42, {"7d": Series(0, 1, [(3, 6, 2, 5)])}))
    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    result = await read("crypto_quote", symbol="eth", period="7d")
    assert result == {"symbol": "ETH", "quote": "USDT", "period": "7d", "at_unix": 42,
                      "price": 5, "open": 3, "low": 2, "high": 6}
    with pytest.raises(ValueError):
        await read("crypto_quote", symbol="ETH/USDT")
    fetch.assert_awaited_once_with("ETH")
    fetch.side_effect = MarketUnavailable()
    with pytest.raises(ValueError, match="недоступны"):
        await read("crypto_quote", symbol="ETH")
    assert settings.crypto == previous
    ctx.repository.save.assert_not_awaited()
