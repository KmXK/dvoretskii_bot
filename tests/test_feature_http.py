"""Public HTTP contracts across feature modules, using an in-memory repository."""
from aiohttp.test_utils import TestClient, TestServer
import pytest

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.api.server import create_app
from steward.casino import http as casino
from steward.data.models.todo_item import TodoItem
from steward.data.models.user import User
from steward.metrics import NoopMetricsEngine
from tests.conftest import make_repository


@pytest.fixture
async def web_client():
    repo = make_repository()
    repo.db.users.append(User(42, "user", [-10]))
    repo.chat_settings_for(-10).enabled_capabilities.add("trackers")
    repo.db.todo_items.append(TodoItem(1, -10, "проверить"))
    async with TestClient(TestServer(create_app(repo, NoopMetricsEngine()))) as client:
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(42)})
        yield client


@pytest.mark.parametrize(("path", "expected"), [
    ("/api/army", []),
    ("/api/incidents/active-count", {"count": 0}),
    ("/api/feature-requests", []),
    ("/api/reminders/42", {"active": [], "completed": []}),
    ("/api/fuck/assets", []),
])
async def test_empty_collection_contracts(web_client, path, expected):
    response = await web_client.get(path)
    assert response.status == 200 and await response.json() == expected


async def test_todo_update_is_visible_in_list(web_client):
    response = await web_client.patch("/api/todos/1")
    assert response.status == 200
    updated = await response.json()
    assert updated["is_done"] and updated["text"] == "проверить"
    assert await (await web_client.get("/api/todos")).json() == [updated]
    assert (await web_client.patch("/api/todos/99")).status == 404


async def test_todo_explicit_state_is_repeatable_and_scoped(web_client):
    repo = web_client.server.app["repository"]
    repo.db.todo_items.append(TodoItem(2, -20, "чужая"))
    repo.chat_settings_for(-20).enabled_capabilities.add("trackers")
    for done in (True, True, False):
        response = await web_client.patch("/api/todos/1", json={"is_done": done})
        assert response.status == 200 and (await response.json())["is_done"] is done
    assert (await web_client.patch("/api/todos/1", json={"is_done": "false"})).status == 400
    assert (await web_client.patch("/api/todos/2", json={"is_done": True})).status == 404
    assert not repo.db.todo_items[1].is_done
    assert [t["id"] for t in await (await web_client.get("/api/todos")).json()] == [1]

    repo.chat_settings_for(-10).disabled_features.add("todo")
    assert await (await web_client.get("/api/todos")).json() == []
    assert (await web_client.patch("/api/todos/1")).status == 404


async def test_birthday_update_and_removal(web_client):
    data = {"name": "Ира", "month": 3, "chat_id": -10}
    for day in (14, 15):
        assert (await web_client.post("/api/birthdays", json={**data, "day": day})).status == 201
        entries = await (await web_client.get("/api/birthdays?chat_id=-10")).json()
        assert entries == [{**data, "day": day, "month_name": "марта"}]
    assert (await web_client.delete("/api/birthdays", json=data)).status == 200
    assert (await web_client.delete("/api/birthdays", json=data)).status == 404


async def test_profile_and_stats_preserve_own_user_scope(web_client):
    profile = await (await web_client.get("/api/profile/42")).json()
    assert profile["stats"] == {"messages": 0, "reactions": 0, "videos": 0}
    assert (await web_client.get("/api/profile/43")).status == 403
    assert (await web_client.get("/api/reminders/43")).status == 403
    stats = await (await web_client.get("/api/chat-stats?chat_id=-10")).json()
    assert any({"name": "user", "value": 100, "emoji": "🐵"} in section["items"] for section in stats["sections"])
    assert (await web_client.get("/api/chat-stats?chat_id=invalid")).status == 400


async def test_casino_session_balance_and_repeat_bonus(web_client, monkeypatch):
    monkeypatch.setattr(casino, "_casino_sessions", {})
    assert (await web_client.get("/api/casino/balance")).status == 401
    opened = await web_client.post("/api/casino/session", json={})
    assert opened.status == 200
    # Production sets a Secure cookie. The test HTTP server runs on loopback.
    web_client.session.cookie_jar.update_cookies({"casino_sid": opened.cookies["casino_sid"].value})
    claimed = await web_client.post("/api/casino/bonus", json={})
    assert claimed.status == 200
    balance = (await claimed.json())["monkeys"]
    assert balance == casino.CASINO_INITIAL_BALANCE + casino.CASINO_DAILY_BONUS
    assert (await web_client.post("/api/casino/bonus", json={})).status == 429
    assert (await (await web_client.get("/api/casino/balance")).json())["monkeys"] == balance


async def test_blackjack_room_through_registered_websocket(web_client, monkeypatch):
    from steward.blackjack import room_manager

    monkeypatch.setattr(room_manager, "_manager", room_manager.RoomManager())
    async with web_client.ws_connect("/ws/blackjack") as ws:
        assert (await ws.receive_json(timeout=2))["type"] == "authed"
        await ws.send_json({"type": "create_room", "name": "Тест"})
        event = await ws.receive_json(timeout=2)
        assert event["type"] == "room_joined" and event["room"]["name"] == "Тест"
        await ws.send_json({"type": "leave_room"})
        assert (await ws.receive_json(timeout=2))["type"] == "left_room"
        await ws.send_json({"type": "list_rooms"})
        assert (await ws.receive_json(timeout=2))["rooms"] == []
