import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.data.models.user import User
from steward.features.exchange_rates import ExchangeRateFeature, service as rates
from steward.features.stats import StatsFeature, http
from steward.features.timezone import TimezoneFeature
from steward.metrics.base import MetricQueryError, MetricSample
from tests.conftest import make_repository


async def test_local_time_queries():
    lookup = TimezoneFeature().local_time
    assert (await lookup(None))["label"] == "UTC"
    assert (await lookup(None, " Минск "))["offset"] == "UTC+3"
    assert (await lookup(None, "-0:30"))["offset"] == "UTC-0:30"
    for query in ("+14:30", "Атлантида"):
        with pytest.raises(ValueError):
            await lookup(None, query)


async def test_currency_uses_normalized_codes_and_does_not_guess_rates(monkeypatch):
    ctx = SimpleNamespace(user_id=42)
    convert = ExchangeRateFeature().convert_currency
    rate = AsyncMock(side_effect=[2.5, None])
    monkeypatch.setattr(rates, "exchange_rate", rate)
    assert await convert(ctx, "byn", "usd", 3) == {
        "from": "USD", "to": "BYN", "amount": 3, "rate": 2.5, "result": 7.5,
    }
    rate.assert_awaited_once_with("USD", "BYN")
    with pytest.raises(ValueError, match="невозможна"):
        await convert(ctx, "EUR")


@pytest.fixture
def viewer():
    repo = make_repository()
    repo.db.users = [User(42, "here", [-10]), User(77, "elsewhere", [-20], monkeys=500)]
    metrics = SimpleNamespace(query=AsyncMock(return_value=[MetricSample({"user_name": "here"}, 12)]))
    return SimpleNamespace(repository=repo, metrics=metrics, user_id=42, chat_id=-10)


async def test_personal_activity_is_scoped_before_aggregation_even_for_admins(viewer):
    viewer.repository.db.admin_ids.add(viewer.user_id)
    viewer.metrics.query.side_effect = [[MetricSample({}, n)] for n in (12, 3, 1)] + [[]]
    result = await StatsFeature().activity(viewer, period="month")
    assert result == {"scope": "me", "period": "month", "messages": 12, "reactions": 3, "curses": 1, "downloads": None}
    assert viewer.metrics.query.await_count == 4
    for call in viewer.metrics.query.await_args_list:
        query = call.args[0]
        assert query.startswith("sum(increase(") and "chat_id" not in query and 'user_id="42"' in query
        assert "user_name" not in query and call.kwargs == {"strict": True}
    with pytest.raises(ValueError):
        await StatsFeature().activity(viewer, period="custom")
    assert viewer.metrics.query.await_count == 4


async def test_personal_activity_rejects_labeled_rows_and_errors(viewer):
    with pytest.raises(ValueError, match="недоступен"):
        await StatsFeature().activity(viewer)
    viewer.metrics.query.side_effect = MetricQueryError()
    with pytest.raises(ValueError, match="недоступен"):
        await StatsFeature().activity(viewer)


async def test_stats_http_checks_scope_before_query(viewer, monkeypatch):
    monkeypatch.setattr(http, "require_user", lambda request: viewer.user_id)
    request = SimpleNamespace(app={"repository": viewer.repository, "metrics": viewer.metrics}, query={"chat_id": "-20"})
    assert (await http.handle_chat_stats(request)).status == 403
    request.query = {"scope": "all"}
    assert (await http.handle_chat_stats(request)).status == 403
    viewer.metrics.query.assert_not_awaited()
    viewer.repository.db.admin_ids.add(viewer.user_id)
    result = json.loads((await http.handle_chat_stats(request)).text)
    assert result["sections"][-1]["items"][0]["name"] == "elsewhere"


@pytest.mark.parametrize("view", ["main", "detail"])
async def test_old_global_stats_buttons_cannot_publish_across_chats(viewer, view):
    viewer.repository.db.admin_ids.add(viewer.user_id)
    viewer.edit = AsyncMock()
    feature = StatsFeature()
    callback = feature.on_main if view == "main" else feature.on_detail
    await callback(viewer, "all", "day", 0, -20)
    assert viewer.metrics.query.await_count > 0
    for call in viewer.metrics.query.await_args_list:
        assert 'chat_id="-10"' in call.args[0]
    assert "Все чаты" not in viewer.edit.await_args.args[0]


@pytest.mark.parametrize("scope,chat,by_member", [
    ("bot", -10, True), ("me", -10, True), ("chat", 42, True), ("chat", 42, False),
    ("-20", -10, False), ("all", -10, True), ("elsewhere", -10, False),
])
async def test_invalid_breakdown_and_foreign_scopes_never_hit_metrics(viewer, scope, chat, by_member):
    viewer.chat_id = chat
    viewer.repository.db.admin_ids.add(viewer.user_id)
    with pytest.raises(ValueError):
        await StatsFeature().activity(viewer, scope, by_member=by_member)
    viewer.metrics.query.assert_not_awaited()


async def test_members_never_expand_to_other_groups_even_if_requester_belongs_to_both(viewer):
    viewer.repository.db.users[0].chat_ids.append(-20)
    viewer.repository.db.users.extend([User(99, "both", [-10, -20]), User(25, "bot", [-10], is_bot=True)])
    viewer.metrics.query.return_value = [MetricSample({"user_id": str(uid)}, n)
                                         for uid, n in [(42, 1), (77, 42), (99, 2), (25, 4), (555, 3)]]
    result = await StatsFeature().activity(viewer, "chat", by_member=True)
    assert [row["name"] for row in result["members"]] == ["@here", "@both"]
    assert [row["mine"] for row in result["members"]] == [True, False]
    assert "user_id" not in str(result) and "chat_id" not in str(result)
    for call in viewer.metrics.query.await_args_list:
        query = call.args[0]
        assert 'chat_id="-10"' in query and "-20" not in query and "user_name" not in query


@pytest.mark.parametrize("scope", ["chat", "bot"])
async def test_totals_do_not_expose_labels_or_identifiers(viewer, scope):
    viewer.repository.db.users.extend([User(42, "duplicate", [-10]), User(101, "robot", [-10], is_bot=True)])
    viewer.metrics.query.return_value = [MetricSample({}, 5)]
    result = await StatsFeature().activity(viewer, scope)
    assert result == {"scope": scope, "period": "day", "messages": 5, "downloads": 5, "curses": 5,
                      "reactions": 5, "active_users": 5, "known_users": 2 if scope == "bot" else 1}
    for call in viewer.metrics.query.await_args_list:
        query = call.args[0]
        assert query.startswith("sum(") and "user_name" not in query
        assert ('chat_id="-10"' in query) == (scope == "chat")
    for rows in ([MetricSample({"chat_id": "-20"}, 4)], [MetricSample({}, 3), MetricSample({}, 5)]):
        viewer.metrics.query.return_value = rows
        with pytest.raises(ValueError, match="недоступен"):
            await StatsFeature().activity(viewer, scope)
