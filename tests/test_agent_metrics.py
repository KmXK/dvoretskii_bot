"""Exercise the entire public metric catalog with no live Telegram, VM or model."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from steward.data.models.user import User
from steward.features.stats import StatsFeature
from steward.metrics.base import MetricSample, MetricSeries
from steward.metrics.catalog import METRIC_META
from tests.conftest import make_repository

NOW = datetime(2026, 12, 13, 3, 6, 44, tzinfo=timezone(timedelta(hours=3)))


@pytest.fixture
def viewer(monkeypatch):
    monkeypatch.setattr("steward.features.stats.activity._now_msk", lambda: NOW)
    repo = make_repository()
    repo.db.admin_ids.add(42)
    repo.db.users = [User(42, "here", [-10, -20]), User(55, "both", [-10, -20]), User(77, "hidden", [-20])]
    metrics = SimpleNamespace(query=AsyncMock(return_value=[MetricSample({}, 5)]),
                              query_range=AsyncMock(return_value=[]))
    return SimpleNamespace(repository=repo, metrics=metrics, user_id=42, chat_id=-10)


@pytest.mark.parametrize("metric", METRIC_META)
async def test_catalog_is_discoverable_and_scoped_before_aggregation(viewer, metric):
    spec = StatsFeature._tools[0]
    assert metric in spec.parameters()["metric"]["enum"]
    for scope in ("me", "chat", "bot"):
        viewer.metrics.query.reset_mock()
        allowed = scope == "bot" or (
            metric not in {"bot_handler_calls_total", "party_events_total"} and
            (not metric.startswith("tennis_") if scope == "me" else metric.startswith(("bot_", "tennis_")))
        )
        if not allowed:
            with pytest.raises(ValueError):
                await StatsFeature().activity(viewer, scope, metric=metric)
            viewer.metrics.query.assert_not_awaited()
            continue
        result = await StatsFeature().activity(viewer, scope, metric=metric)
        assert result[metric] == 5
        assert viewer.metrics.query.await_count == 1
        query = viewer.metrics.query.await_args.args[0]
        assert query.startswith(f"sum(increase({metric}{{")
        assert ('user_id="42"' in query) == (scope == "me")
        assert ('chat_id="-10"' in query) == (scope == "chat")
        assert "user_name" not in query and "chat_name" not in query
        assert not any(key in str(result) for key in ["user_id", "chat_id", "hidden", "here", "both"])


@pytest.mark.parametrize("params", [
    {"period": "0d"}, {"period": "541d"}, {"period": "2026-12-14"}, {"period": "2026-12-11..2026-12-01"},
    {"period": '7d]) or vector(1)'}, {"source": 'tiktok"}'}, {"source": "youtube", "metric": "messages"},
    {"metric": "process_cpu_seconds_total"}, {"metric": 'bot_messages_total{} or {}'},
    {"metric": "downloads", "group_by": "chat_id"}, {"group_by": "user_name"},
    {"scope": "bot", "by_member": True}, {"scope": "chat", "metric": "poker_games_total", "by_member": True},
    {"scope": "chat", "metric": "tennis_points_total", "by_member": True},
    {"metric": "downloads", "group_by": "day", "period": "91d"},
    {"metric": "downloads", "group_by": "game"}, {"scope": "chat", "by_member": True, "group_by": "source"},
])
async def test_unavailable_breakdown_or_injection_never_reaches_backend(viewer, params):
    with pytest.raises(ValueError):
        await StatsFeature().activity(viewer, **params)
    viewer.metrics.query.assert_not_awaited()
    viewer.metrics.query_range.assert_not_awaited()


@pytest.mark.parametrize("period,seconds,end", [
    ("week", 604800, NOW), ("7d", 604800, NOW),
    ("previous_7d", 604800, NOW - timedelta(days=7)),
    ("last_week", 604800, NOW.replace(day=7, hour=0, minute=0, second=0)),
    ("last_month", 30 * 86400, NOW.replace(day=1, hour=0, minute=0, second=0)),
    ("2026-12-01..2026-12-02", 172800, NOW.replace(day=3, hour=0, minute=0, second=0)),
    ("2026-12-12", 86400, NOW.replace(day=13, hour=0, minute=0, second=0)),
])
async def test_fixed_minsk_windows(viewer, period, seconds, end):
    result = await StatsFeature().activity(viewer, period=period, source="tiktok")
    query = viewer.metrics.query.await_args.args[0]
    assert f"[{seconds}s] @ {int(end.timestamp())}" in query
    assert result["downloads"] == 5 and result["end"] == end.isoformat()


@pytest.mark.parametrize("metric,group,label,public,expected", [
    ("bot_messages_total", "action", "action_type", "callback", "callback"),
    ("party_events_total", "game", "game", "spy", "Шпион"),
    ("party_events_total", "event", "event", "join", "Входы в комнату"),
    ("casino_games_total", "result", "result", "win", "win"),
    ("casino_monkeys_bet_total", "game", "game", "slots", "slots"),
    ("poker_combinations_total", "combination", "combination", "Pair", "Pair"),
    ("bot_handler_calls_total", "handler", "handler", "TodoFeature", "todo"),
])
async def test_untrusted_label_values_are_not_returned(viewer, metric, group, label, public, expected):
    viewer.metrics.query.return_value = [MetricSample({label: public}, 2), MetricSample({label: "secret"}, 3)]
    result = await StatsFeature().activity(viewer, "bot", metric=metric, group_by=group)
    assert result[group] == {expected: 2, "other": 3}
    assert "secret" not in json.dumps(result)
    viewer.metrics.query.return_value = [MetricSample({label: public, "chat_name": "secret"}, 9)]
    with pytest.raises(ValueError, match="недоступен"):
        await StatsFeature().activity(viewer, "bot", metric=metric, group_by=group)


async def test_sources_merge_aliases_and_inline_without_leaking_labels(viewer):
    viewer.metrics.query.return_value = [MetricSample({"download_type": name}, 1) for name in
                                         ("tiktok", "tiktok_inline", "instagram.com_inline", "reels", "secret")]
    data = await StatsFeature().activity(viewer, "bot", period="7d", group_by="source")
    assert data["source"] == {"TikTok": 2, "Instagram": 2, "other": 1}
    assert viewer.metrics.query.await_args.args[0].startswith("sum by (download_type) (increase(bot_downloads_total{}")
    assert "secret" not in str(data)


async def test_filtered_download_leaderboard_projects_only_current_group(viewer):
    viewer.metrics.query.return_value = [MetricSample({"user_id": str(uid)}, n)
                                         for uid, n in [(42, 3), (55, 7), (77, 42)]]
    data = await StatsFeature().activity(viewer, "chat", "7d", True, source="tiktok")
    assert data["members"] == [{"name": "@here", "mine": True, "downloads": 3},
                               {"name": "@both", "mine": False, "downloads": 7}]
    query = viewer.metrics.query.await_args.args[0]
    assert 'chat_id="-10"' in query and 'download_type=~"(tiktok)(_inline)?"' in query
    assert "-20" not in query and "user_name" not in query


async def test_daily_minsk_series_preserves_gaps_and_clips_edges(viewer):
    midnight = NOW.replace(hour=0, minute=0, second=0, tzinfo=timezone.utc)
    viewer.metrics.query_range.return_value = [MetricSeries({}, [(midnight.timestamp(), 0)])]
    result = await StatsFeature().activity(viewer, period="3d", metric="downloads", source="tiktok", group_by="day")
    assert result["days"] == {"2026-12-10": 5, "2026-12-11": None, "2026-12-12": 0, "2026-12-13": 5}
    query, start, end, step = viewer.metrics.query_range.await_args.args
    assert "[1d] offset 3h" in query
    assert (start, end, step) == (midnight.timestamp() - 86400, midnight.timestamp(), 86400)
    for expr in (query, *(c.args[0] for c in viewer.metrics.query.await_args_list)):
        assert 'user_id="42"' in expr and "tiktok" in expr and "chat_id" not in expr
    viewer.metrics.query_range.return_value = [MetricSeries({"user_id": "77"}, [])]
    with pytest.raises(ValueError, match="недоступен"):
        await StatsFeature().activity(viewer, "bot", "7d", metric="downloads", group_by="day")


@pytest.mark.parametrize("kind", ["auto", "line", "area", "table"])
async def test_chart_of_week_keeps_zero_gap_and_clipped_dates(viewer, kind):
    midnight = NOW.replace(hour=0, minute=0, second=0, tzinfo=timezone.utc)
    points = [((midnight - timedelta(days=5 - i)).timestamp(), v)
              for i, v in enumerate([2, 1, 2, 0, None, 2]) if v is not None]
    viewer.metrics.query_range.return_value = [MetricSeries({}, points)]
    viewer.metrics.query.side_effect = [[MetricSample({}, n)] for n in [1, 1, 9]]
    report = await StatsFeature().activity(viewer, period="7d", metric="downloads", source="tiktok", chart=kind)
    assert report.png.startswith(b"\x89PNG")
    assert "TikTok" in report.text and "6–13 декабря 2026" in report.text and "9" in report.text
    assert "2026-12-10   0" in report.fallback and "2026-12-11   —" in report.fallback
    assert "2026-12-06   1" in report.fallback and "2026-12-13   1" in report.fallback
    for call in viewer.metrics.query.await_args_list + viewer.metrics.query_range.await_args_list:
        assert 'user_id="42"' in call.args[0] and "tiktok" in call.args[0] and "chat_id" not in call.args[0]


async def test_chart_projection_hides_members_of_other_chats_and_raw_labels(viewer):
    viewer.metrics.query.return_value = [MetricSample({"user_id": str(i)}, i) for i in [42, 55, 77]]
    result = await StatsFeature().activity(viewer, "chat", "7d", True, metric="downloads", chart="ranking")
    assert result.png and "1. @\u2060both" in result.fallback and "2. @\u2060here" in result.fallback
    assert "hidden" not in result.fallback and "77" not in result.fallback
    with pytest.raises(ValueError):
        await StatsFeature().activity(viewer, "bot", "7d", True, metric="downloads", chart="ranking")
    viewer.metrics.query.return_value = [MetricSample({"download_type": x}, 3) for x in ["tiktok", "secret"]]
    result = await StatsFeature().activity(viewer, "bot", "7d", metric="downloads", chart="donut")
    assert result.png and "TikTok" in result.fallback and "secret" not in result.fallback


async def test_summary_card_and_missing_series(viewer):
    assert (await StatsFeature().activity(viewer, "bot", chart="auto")).png
    assert (await StatsFeature().activity(viewer, metric="curses", chart="card")).png
    viewer.metrics.query.return_value = []
    result = await StatsFeature().activity(viewer, period="7d", source="tiktok", chart="auto")
    assert not result.png and "нет наблюдений" in result.text
    spec = StatsFeature._tools[0]
    for params in ({"chart": "html"}, {"chart": "auto", "rows": [1]}, {"chart": "line", "user_id": 88}):
        with pytest.raises(ValueError):
            spec.arguments(params)


@pytest.mark.parametrize("kind", ["bar", "auto"])
async def test_long_series_spanning_month_boundary(viewer, kind):
    midnight = NOW.replace(hour=0, minute=0, second=0, tzinfo=timezone.utc)
    points = [((midnight - timedelta(days=i)).timestamp(), i % 8) for i in range(24) if i not in (4, 5)]
    viewer.metrics.query_range.return_value = [MetricSeries({}, points)]
    report = await StatsFeature().activity(viewer, period="25d", metric="messages", chart=kind)
    assert report.png.startswith(b"\x89PNG") and "18 ноября — 13 декабря 2026" in report.text
    assert "2026-12-07   —" in report.fallback and "2026-12-12   0" in report.fallback


@pytest.mark.parametrize("period", ["yesterday 00:00..06:00", "2026-12-12 00:00..2026-12-12 06:00"])
async def test_night_is_six_minsk_hours_only_in_this_group(viewer, period):
    midnight = NOW.replace(day=12, hour=0, minute=0, second=0)
    points = [((midnight + timedelta(hours=i)).timestamp(), v)
              for i, v in enumerate([8, 0, 5, None, 2, 1], 1) if v is not None]
    viewer.metrics.query_range.return_value = [MetricSeries({}, points)]
    viewer.metrics.query.return_value = [MetricSample({}, 16)]
    data = await StatsFeature().activity(viewer, "chat", period, metric="messages", group_by="hour")
    assert data["hours"] == {f"2026-12-12 {h:02d}:00": v for h, v in enumerate([8, 0, 5, None, 2, 1])}
    query, start, end, step = viewer.metrics.query_range.await_args.args
    assert (start, end, step) == (midnight.timestamp() + 3600, midnight.timestamp() + 21600, 3600)
    assert 'action_type="chat"' in query and 'chat_id="-10"' in query and "[1h]" in query
    assert "offset" not in query and "user_id" not in query
    report = await StatsFeature().activity(viewer, "chat", period, metric="messages", chart="auto")
    assert report.png.startswith(b"\x89PNG")
    assert "по часам" in report.text and "00:00–06:00" in report.text and "12 декабря" in report.text
    assert "01:00   0" in report.fallback and "03:00   —" in report.fallback and "05:00   1" in report.fallback
    assert "06:00   " not in report.fallback
    assert f"[21600s] @ {int(end)}" in viewer.metrics.query.await_args.args[0]


async def test_hourly_cross_midnight_and_partial_hours(viewer):
    midnight = NOW.replace(hour=0, minute=0, second=0)
    viewer.metrics.query_range.return_value = [MetricSeries({}, [(midnight.timestamp() + 3600, 8)])]
    result = await StatsFeature().activity(
        viewer, "chat", "yesterday 23:45..today 01:10", metric="messages", group_by="hour",
    )
    assert result["hours"] == {"2026-12-12 23:45": 5, "2026-12-13 00:00": 8, "2026-12-13 01:00": 5}
    left, right = viewer.metrics.query.await_args_list
    assert f"[900s] @ {int(midnight.timestamp())}" in left.args[0]
    assert f"[600s] @ {int(midnight.timestamp()) + 4200}" in right.args[0]


@pytest.mark.parametrize("period", ["yesterday 06:00..00:00", "yesterday 25:00..26:00", "73h",
                                    "2020-01-01 01:00..02:00", "today 00:00..01:00] or vector(1)"])
async def test_invalid_hourly_range_stops_before_query(viewer, period):
    with pytest.raises(ValueError):
        await StatsFeature().activity(viewer, "chat", period, metric="messages", group_by="hour")
    viewer.metrics.query.assert_not_awaited()
    viewer.metrics.query_range.assert_not_awaited()


async def test_telegram_fallback_uses_timestamps_beyond_200_and_counts_only_current_topic(viewer):
    from steward.metrics.base import MetricQueryError

    viewer.metrics.query_range.side_effect = MetricQueryError("offline")
    viewer.message = SimpleNamespace(chat=SimpleNamespace(id=-10, type="group"), id=400,
                                     is_topic_message=True, message_thread_id=5)
    midnight = NOW.replace(day=12, hour=0, minute=0, second=0)

    async def recent(peer, *, ids):
        assert peer == -10
        for mid in ids:
            # One message per minute from midnight to 05:59, with an excluded message at 06:00.
            topic = 6 if mid == 11 else 5
            yield SimpleNamespace(
                id=mid, date=midnight + timedelta(minutes=mid - 10), chat_id=-200 if mid == 12 else peer,
                reply_to=SimpleNamespace(forum_topic=True, reply_to_top_id=topic),
                action="join" if mid == 13 else None, raw_text="" if mid == 14 else "private message text",
                media=object() if mid == 14 else None,
            )

    viewer.client = SimpleNamespace(iter_messages=recent)
    data = await StatsFeature().activity(viewer, "chat", "yesterday 00:00..06:00", metric="messages", group_by="hour")
    assert data["history"] and data["messages"] == 357
    assert list(data["hours"].values()) == [57, 60, 60, 60, 60, 60]
    assert "private" not in str(data)
    report = await StatsFeature().activity(viewer, "chat", "yesterday 00:00..06:00", metric="messages", chart="auto")
    assert report.png and "переписке" in report.text and "357" in report.text
    viewer.metrics.query.assert_not_awaited()


async def test_incomplete_telegram_lookup_never_makes_zeroes_or_substitutes_chat_for_personal(viewer):
    from steward.metrics.base import MetricQueryError

    viewer.metrics.query_range.side_effect = MetricQueryError("offline")
    viewer.message = SimpleNamespace(chat=SimpleNamespace(id=-10, type="group"), id=400, is_topic_message=False)
    calls = []

    async def recent(peer, *, ids):
        calls.append(ids)
        if 399 not in ids:
            raise TimeoutError
        yield SimpleNamespace(id=399, chat_id=peer, date=NOW - timedelta(hours=1), raw_text="partial")

    viewer.client = SimpleNamespace(iter_messages=recent)
    for scope in ("me", "bot", "chat"):
        with pytest.raises(ValueError, match="недоступен"):
            await StatsFeature().activity(viewer, scope, "6h", metric="messages", chart="auto")
    assert len(calls) == 2


async def test_failure_of_optional_total_keeps_valid_hourly_plot(viewer):
    from steward.metrics.base import MetricQueryError

    start = NOW.replace(day=12, hour=0, minute=0, second=0)
    viewer.metrics.query_range.return_value = [MetricSeries({}, [(start.timestamp() + 3600, 3)])]
    viewer.metrics.query.side_effect = MetricQueryError("total unavailable")
    report = await StatsFeature().activity(viewer, "chat", "yesterday 00:00..06:00", metric="messages", chart="auto")
    assert report.png and "00:00   3" in report.fallback and "01:00   —" in report.fallback
