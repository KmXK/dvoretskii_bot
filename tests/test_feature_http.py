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
    assert (await web_client.delete("/api/birthdays", json=data)).status == 403
    web_client.server.app["repository"].chat_settings_for(-10).chat_admins.add(42)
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


async def test_settings_admin_from_telegram_is_not_persisted(web_client):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from steward.features.settings import service
    from telegram.error import TelegramError

    repo = web_client.server.app["repository"]
    admin = SimpleNamespace(user=SimpleNamespace(id=42), status="administrator")
    lookup = AsyncMock(return_value=[admin])
    web_client.server.app["bot"] = SimpleNamespace(get_chat_administrators=lookup)
    url = "/api/chats/-10/settings"

    async def patch(**change):
        return (await web_client.patch(url, json={"change": change})).status

    assert (await (await web_client.get(url)).json())["is_chat_admin"]
    assert await patch(section="ai", enabled=True) == 200
    assert service.enabled(repo, -10, "summarize")
    assert not service.enabled(repo, -10, "diana")
    assert await patch(feature="diana", enabled=True) == 400
    assert await patch(feature="diana", enabled=True, confirmed=True) == 200
    assert service.enabled(repo, -10, "diana")
    assert await patch(section="ai", enabled=False) == 200
    assert await patch(section="ai", enabled=True) == 200
    assert not service.enabled(repo, -10, "diana")
    assert await patch(feature="googledrive", enabled=True) == 403
    assert not repo.chat_settings_for(-10).chat_admins
    lookup.return_value = []
    assert await patch(feature="joke", enabled=True) == 403
    lookup.side_effect = TelegramError("unavailable")
    assert await patch(feature="joke", enabled=True) == 403
    assert not (await (await web_client.get(url)).json())["is_chat_admin"]


async def test_settings_typed_options_and_notifications(web_client):
    from steward.features.settings import service
    from steward.delayed_action.pretty_time import PrettyTimeDelayedAction
    repo = web_client.server.app["repository"]
    repo.chat_settings_for(-10).chat_admins.add(42)

    async def change(feature, key, value):
        option = dict(feature=feature, key=key, value=value)
        return (await web_client.patch("/api/chats/-10/settings", json={"option": option})).status

    for _ in range(2):
        assert await change("prettytime", "schedule", True) == 200
    assert len([a for a in repo.db.delayed_actions if isinstance(a, PrettyTimeDelayedAction)]) == 1
    assert await change("prettytime", "chart", True) == 400
    assert await change("curse", "chart", "no") == 400
    assert await change("joke", "interval", -1) == 400
    assert await change("joke", "interval", True) == 400
    assert await change("joke", "interval", 7200) == 200
    assert repo.db.joke_settings[-10].total_seconds() == 7200
    assert not service.enabled(repo, -10, "joke")
    assert await change("joke", "interval", 0) == 200
    assert -10 not in repo.db.joke_settings
    url = "/api/user/me/preferences"
    assert (await web_client.patch(url, json={"quiet": [24, 42]})).status == 400
    assert (await web_client.patch(url, json={"quiet": [22, 8]})).status == 200
    assert (await (await web_client.get(url)).json())["quiet"] == [22, 8]


async def test_shared_options_require_extra_permission_and_enabled_feature(web_client):
    from steward.data.models.role import Role, UserRole

    repo = web_client.server.app["repository"]
    settings = repo.chat_settings_for(-10)
    settings.chat_admins.add(42)
    settings.enabled_capabilities.add("stats")
    repo.db.roles.append(Role(id=10, name="Идеолог", permissions={"curse.manage"}))

    async def patch(key, action, text):
        option = dict(feature="curse", key=key, value={"action": action, "text": text})
        return (await web_client.patch("/api/chats/-10/settings", json={"option": option})).status

    assert await patch("words", "add", "Тест") == 403
    assert not repo.db.curse_words
    repo.db.user_roles.append(UserRole(user_id=42, role_id=10))
    assert await patch("words", "add", "Тест") == 200
    assert repo.db.curse_words == {"тест"}
    assert await patch("punishment", "add", "5 приседаний") == 200
    assert await patch("punishment", "weight", "1 NaN") == 400
    assert await patch("punishment", "weight", "1 3") == 200
    assert repo.db.curse_punishments[0].selection_weight == 3
    settings.disabled_features.add("curse")
    assert await patch("words", "remove", "тест") == 403
    assert repo.db.curse_words == {"тест"}


async def test_durak_reconnect(web_client):
    async with web_client.ws_connect("/ws/durak") as ws:
        assert (await ws.receive_json())["room"] is None
        await ws.send_json(dict(action="create", transfer=True, stake=10, bot=True))
        state = await ws.receive_json()
        assert state["balance"] == 90
        assert len(state["room"]["hand"]) == 6
    async with web_client.ws_connect("/ws/durak") as ws:
        room = (await ws.receive_json())["room"]
        assert room["id"] == state["room"]["id"]
        await ws.send_json(dict(action="leave", id=room["id"], version=room["version"]))
        assert (await ws.receive_json())["room"]["result"] == "loss"


async def test_settings_help_for_member(web_client):
    from steward.features.registry import application_handlers

    web_client.server.app["handlers"].extend(application_handlers(None))
    data = await (await web_client.get("/api/chats/-10/settings")).json()
    index = data["help"]
    commands = {item["command"]: item for item in index["commands"]}
    assert "/help remind" in commands["help"]["guide"][0]
    assert "settings" in commands
    assert "joke" in index["keys"]
    assert "crocodile" in index["games"]
    assert all(item["section"] != "system" for item in index["commands"])
    joke = next(item for item in data["features"] if item["key"] == "joke")
    assert "/joke 12h" not in "".join(joke["guide"])
    assert (await web_client.get("/api/chats/-11/settings")).status == 403
