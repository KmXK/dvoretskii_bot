from datetime import datetime
from unittest.mock import Mock, call

import pytest
from aiohttp.test_utils import TestClient, TestServer
from prometheus_client import CollectorRegistry

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.api.server import create_app
from steward.data.models.tennis import TennisSession
from steward.metrics import prometheus
from steward.tennis import room_manager
from tests.conftest import make_repository


@pytest.fixture
def room(monkeypatch):
    manager = room_manager.TennisRoomManager()
    monkeypatch.setattr(room_manager, "_manager", manager)
    repository = make_repository()
    session = TennisSession(1, -100, 1, 2, datetime.now())
    repository.db.tennis_sessions.append(session)
    return manager.attach(session, repository)


async def test_scoreboard_and_watch_share_point_metrics(room, monkeypatch):
    registry = CollectorRegistry()
    monkeypatch.setattr(prometheus, "REGISTRY", registry)
    monkeypatch.setattr(room_manager, "monotonic", Mock(side_effect=[10, 22.5]))
    app = create_app(room.repository, prometheus.PrometheusMetricsEngine())
    labels = {"chat_id": "-100"}

    async with TestClient(TestServer(app)) as client:
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(1)})
        async with client.ws_connect("/ws/tennis") as ws:
            assert (await ws.receive_json(timeout=2))["state"]["current_score"] == [0, 0]
            await ws.send_json({"type": "point", "side": "a"})
            assert (await ws.receive_json(timeout=2))["state"]["current_score"] == [1, 0]
            assert registry.get_sample_value("tennis_points_total", labels) == 1
            assert registry.get_sample_value("tennis_point_interval_seconds_count", labels) is None

            response = await client.post("/api/tennis/sessions/1/point", json={"side": "b"})
            assert response.status == 200
            assert (await response.json())["state"]["current_score"] == [1, 1]

    assert registry.get_sample_value("tennis_points_total", labels) == 2
    assert registry.get_sample_value("tennis_point_interval_seconds_count", labels) == 1
    assert registry.get_sample_value("tennis_point_interval_seconds_sum", labels) == 12.5
    assert registry.get_sample_value("tennis_point_interval_seconds_bucket", {**labels, "le": "20.0"}) == 1


@pytest.mark.parametrize("boundary, point_count", [("finish", 11), ("reset", 2), ("manual", 2)])
async def test_intervals_do_not_cross_party_boundaries(room, monkeypatch, boundary, point_count):
    monkeypatch.setattr(room_manager, "monotonic", Mock(side_effect=[*range(point_count), 100]))
    metrics = Mock()
    for _ in range(point_count):
        ok, _, info = await room.add_point("a", metrics=metrics)
        assert ok
    if boundary == "finish":
        assert info["match_completed"]
    elif boundary == "reset":
        assert (await room.reset_current_party())[0]
    else:
        assert (await room.record_match_with_score(11, 5))[0]
    assert (await room.add_point("b", metrics=metrics))[0]

    assert metrics.inc.call_args_list == [call("tennis_points_total", {"chat_id": "-100"})] * (point_count + 1)
    assert metrics.observe.call_args_list == [
        call("tennis_point_interval_seconds", {"chat_id": "-100"}, 1)
    ] * (point_count - 1)


async def test_undo_uses_previous_remaining_point(room, monkeypatch):
    monkeypatch.setattr(room_manager, "monotonic", Mock(side_effect=[10, 13, 19]))
    metrics = Mock()

    assert not (await room.add_point("invalid", metrics=metrics))[0]
    assert (await room.add_point("a", metrics=metrics))[0]
    assert (await room.add_point("b", metrics=metrics))[0]
    assert (await room.undo_point())[0]
    assert (await room.add_point("a", metrics=metrics))[0]
    room.session.ended_at = datetime.now()
    assert not (await room.add_point("a", metrics=metrics))[0]

    assert metrics.inc.call_count == 3
    assert metrics.observe.call_args_list == [
        call("tennis_point_interval_seconds", {"chat_id": "-100"}, 3),
        call("tennis_point_interval_seconds", {"chat_id": "-100"}, 9),
    ]


@pytest.mark.parametrize("sport", ["squash", "padel"])
async def test_other_racket_sports_do_not_emit_table_tennis_metrics(room, sport):
    room.session.sport = sport
    metrics = Mock()
    assert (await room.add_point("a", metrics=metrics))[0]
    assert (await room.add_point("b", metrics=metrics))[0]
    assert metrics.mock_calls == []
