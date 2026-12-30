import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.api import metrics_explorer as explorer


@pytest.mark.asyncio
@pytest.mark.parametrize("admin", [True, False])
async def test_live_ai_metrics_include_first_scrape_and_fractional_usd(monkeypatch, admin):
    monkeypatch.setattr(explorer, "session_user_id", lambda _: 1)
    now = 1798644833
    clock = SimpleNamespace(now=lambda tz: SimpleNamespace(timestamp=lambda: now))
    monkeypatch.setattr(explorer, "datetime", SimpleNamespace(datetime=clock))
    values = {"bot_ai_requests_total": 7, "bot_ai_tokens_total": 34934, "bot_ai_cost_usd_total": 0.0057908}

    async def query_range(query, start, end, step):
        name = next(name for name in values if name in query)
        return [SimpleNamespace(points=[(end, values[name])])]

    metrics = SimpleNamespace(
        query=AsyncMock(return_value=[SimpleNamespace(labels={"__name__": name}) for name in values]),
        query_range=AsyncMock(side_effect=query_range),
    )
    repo = SimpleNamespace(db=SimpleNamespace(users=[], chats=[]), is_admin=lambda _: admin)
    request = SimpleNamespace(app={"repository": repo, "metrics": metrics},
                              query={"metrics": ",".join(values), "mode": "metric", "period": "3d"})
    result = json.loads((await explorer.handle_metrics_range(request)).body)
    assert result["buckets"] == list(range(now - 23 * 10800, now + 1, 10800))
    assert {s["key"]: s["total"] for s in result["series"]} == (values if admin else {})
    assert metrics.query_range.await_count == (3 if admin else 0)
    for call in metrics.query_range.await_args_list:
        assert "increase_pure(" in call.args[0]
        assert call.args[1:] == (now - 23 * 10800, now, 10800)
