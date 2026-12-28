from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.features.stats import explore
from steward.metrics.base import MetricQueryError


def context(chat_id=-100123):
    return SimpleNamespace(
        chat_id=chat_id, user_id=42,
        message=SimpleNamespace(date=datetime(2026, 12, 28, 11, tzinfo=timezone.utc)),
    )


@pytest.mark.parametrize("period,dimension", [("3h", "hour"), ("14d", "day")])
async def test_exploration_distinguishes_partial_data_flat_series_and_failed_sources(monkeypatch, period, dimension):
    async def read(ctx, scope, window, by_member, metric, source, group_by, *, chart):
        assert scope == "chat" and not by_member and chart and source == "all"
        assert group_by in (dimension, "source") and metric != "bot_handler_calls_total"
        if metric == "downloads":
            raise MetricQueryError("offline")
        values = {"messages": {"a": 0, "b": None, "c": 2}, "reactions": {"a": 0, "b": 0}}
        return {"metric": metric, dimension + "s": values.get(metric, {}), metric: None}

    monkeypatch.setattr(explore, "activity", read)
    choices, datasets = await explore.explore_activity(context(), "chat", period)
    varying, flat = choices["candidates"]
    assert varying["metric"] == "messages" and varying["varies"]
    assert varying["total"] is None and varying["missing"] == 1
    assert varying["peak"] == {"label": "c", "value": 2}
    assert datasets[varying["id"]][dimension + "s"] == {"a": 0, "b": None, "c": 2}
    assert not flat["varies"] and flat["max"] == 0
    assert "downloads" in choices["unavailable"]


@pytest.mark.parametrize("scope, period", [("chat", "14d"), ("me", "91d")])
async def test_discovery_validates_scope_and_window_before_loading_data(monkeypatch, scope, period):
    read = AsyncMock()
    monkeypatch.setattr(explore, "activity", read)
    with pytest.raises(ValueError):
        await explore.explore_activity(context(42), scope, period)
    read.assert_not_awaited()
