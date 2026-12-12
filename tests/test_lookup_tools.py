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


async def test_chat_top_is_scoped_and_distinguishes_unavailable_metrics(viewer):
    top = StatsFeature().chat_top
    result = await top(viewer, "monkeys")
    assert result["items"] == [{"name": "here", "value": 100, "emoji": "🐵"}]
    viewer.metrics.query.assert_not_awaited()

    result = await top(viewer, "messages", "month", 3)
    assert result["items"] == [{"name": "here", "value": 12}]
    query = viewer.metrics.query.await_args.args[0]
    assert 'chat_id="-10"' in query and 'action_type="chat"' in query and 'topk(3,' in query
    for args in [("unknown",), ("messages", "all"), ("messages", "day", 0)]:
        with pytest.raises(ValueError):
            await top(viewer, *args)
    assert viewer.metrics.query.await_count == 1
    viewer.metrics.query.side_effect = MetricQueryError()
    with pytest.raises(ValueError, match="недоступен"):
        await top(viewer, "messages")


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
