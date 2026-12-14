import base64
import io
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.mafia.http import COLLECTIONS, register_routes
from steward.mafia.roles import ART, CIVILIAN, MAFIA, PRESETS, SHERIFF, catalog
from steward.mafia.room import RoomError, Rooms
from steward.party.rooms import IDLE


class Table:
    def __init__(self, size=6, rooms=None):
        self.rooms = rooms or Rooms()
        self.code = self.rooms.request(1, "Лена", {"action": "create"}, 0)["code"]
        for uid in range(2, size + 2):
            self.send("join", uid)
        self.send("host")

    def send(self, action, uid=1, **fields):
        room = self.rooms.rooms[self.code]
        body = {"code": self.code, "version": room.version, "action": action, **fields}
        return self.rooms.request(uid, str(uid), body, 1)


@pytest.mark.parametrize("key", PRESETS)
def test_manual_private_deal_and_notes(key):
    preset = PRESETS[key]
    t = Table(preset["size"])
    for name, count in preset["counts"].items():
        t.send("count", name=name, count=count)
    host = t.send("deal")
    assert len(host["players"]) == preset["size"] and "card" not in host
    for name, count in preset["counts"].items():
        assert sum(p["card"]["name"] == name for p in host["players"]) == count
    t.send("notes", notes="Личная запись")
    assert t.rooms.request(1, "", None, 2)["notes"] == "Личная запись"
    for p in host["players"]:
        uid = int(p["name"])
        view = t.rooms.request(uid, "", None, 3)
        assert "count" not in view["card"]
        assert view["card"] == p["card"] and view["seat"] == p["seat"]
        assert not {"players", "notes", "members", "cards", "offers"} & view.keys()
    for action, uid in [("deal", 1), ("resign", 1), ("host", 2), ("notes", 2), ("close", 2),
                        ("join", 42), ("preset", 1), ("leave", 1), ("offer", 1)]:
        with pytest.raises(RoomError):
            t.send(action, uid, dealt=True)
    t.send("leave", 2, dealt=True)
    assert t.rooms.request(2, "", None, 4) is None
    t.send("close")
    assert not t.rooms.active and not t.rooms.rooms


@pytest.mark.parametrize("key", PRESETS)
def test_rules_have_complete_chapters_and_roles(key):
    guide = catalog()[key]
    for chapter in ("first", "day", "vote", "night", "examples"):
        assert len(guide[chapter]) >= 2
        assert all(step.strip() for step in guide[chapter])
    assert guide["goal"] and guide["order"]
    roles = {c["name"] for c in guide["cards"] if c["count"] or c["name"] == CIVILIAN}
    assert set(guide["order"].split(" → ")) == roles - {CIVILIAN}
    assert all(c["text"] for c in guide["cards"] if c["name"] in roles)


def test_all_roles_available_and_rules_do_not_change_counts():
    t = Table(2)
    initial = t.rooms.request(1, "", None, 1)
    assert "preset" not in initial
    assert {c["name"] for c in initial["cards"]} == set(ART)
    assert {c["name"]: c["count"] for c in initial["cards"] if c["count"]} == {CIVILIAN: 2}
    t.send("count", name=MAFIA, count=1)
    t.send("add", name="Гость")
    t.send("join", 4)
    guide = catalog()
    assert "маньяк" in next(c["text"] for c in guide["city"]["cards"] if c["name"] == SHERIFF)
    with pytest.raises(RoomError):
        t.send("preset", preset="sport")
    host = t.rooms.request(1, "", None, 1)
    assert {c["name"]: c["count"] for c in host["cards"] if c["count"]} == {
        CIVILIAN: 1, MAFIA: 1, "Гость": 1,
    }
    t.send("leave", 4)
    assert {p["card"]["name"] for p in t.send("deal")["players"]} == {MAFIA, "Гость"}


def test_host_staleness_and_count_validation():
    t = Table(2)
    for action in ["deal", "close", "host", "count", "add", "preset", "select"]:
        with pytest.raises(RoomError):
            t.send(action, 2, name=MAFIA, count=2)
    t.send("count", name=MAFIA, count=3)
    with pytest.raises(RoomError):
        t.send("deal")
    t.send("resign")
    prior = t.send("host", 2)
    t.send("join", 4)
    with pytest.raises(RoomError):
        t.send("deal", 2, version=prior["version"])
    for count in [-1, 25, True, 2.5, None]:
        with pytest.raises(RoomError):
            t.send("count", 2, name=CIVILIAN, count=count)
    t.send("count", 2, name=CIVILIAN, count=1)
    with pytest.raises(RoomError):
        t.send("deal", 2)
    assert t.send("auto", 2)["cards"][0]["count"] == 0
    t.send("leave", 2)
    assert t.send("host", 3)["host"]
    assert t.rooms.request(3, "", None, IDLE + 1) is None
    assert not t.rooms.rooms


def test_repeat_portraits_and_custom_cards():
    rooms = Rooms()
    last = None
    for _ in range(6):
        t = Table(7, rooms)
        for name in [" ", MAFIA.lower(), "я" * 33]:
            with pytest.raises(RoomError):
                t.send("add", name=name)
        t.send("count", name=MAFIA, count=3)
        t.send("add", name="Незнакомец", text="Только ночью")
        cards = [p["card"] for p in t.send("deal")["players"]]
        assert len({c["variant"] for c in cards if c["name"] == CIVILIAN}) == 3
        assert next(c for c in cards if c["art"] is None)["text"] == "Только ночью"
        current = next(c["variant"] for c in cards if c["name"] == MAFIA)
        assert current != last
        last = current
        t.send("close")


def test_every_civilian_gets_a_new_portrait_on_repeat():
    rooms = Rooms()
    last = {}
    for _ in range(5):
        t = Table(3, rooms)
        dealt = t.send("deal")["players"]
        assert {p["card"]["variant"] for p in dealt} == {0, 1, 2}
        for player in dealt:
            variant = player["card"]["variant"]
            assert last.get(player["seat"]) != variant
            last[player["seat"]] = variant
        t.send("close")


def photo(color):
    data = io.BytesIO()
    Image.new("RGB", (20, 40), color).save(data, "PNG")
    return base64.b64encode(data.getvalue()).decode()


async def test_http_private_decks_and_invitation(monkeypatch, tmp_path):
    monkeypatch.setenv("DOMAIN", "localhost")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-mafia")
    app = web.Application(middlewares=[auth_middleware])
    app["repository"] = SimpleNamespace(db=SimpleNamespace(users=[]))
    app["bot"] = SimpleNamespace(username="test_bot")
    register_routes(app)
    app[COLLECTIONS].path = tmp_path
    async with TestClient(TestServer(app)) as client:
        async def send(uid, body=None, status=200, path=""):
            headers = {"Cookie": f"{SESSION_COOKIE}={make_session_token(uid)}"} if uid else {}
            res = await client.request("GET" if body is None else "POST", "/api/mafia" + path,
                                       headers=headers, json=body)
            assert res.status == status
            if status == 200:
                assert res.headers["Cache-Control"] == "no-store"
            return await res.json()

        await send(0, status=401)
        await send(0, status=401, path="/deck")
        await send(2, {"image": "bad", "name": MAFIA}, 409, "/deck")
        saved = await send(2, {"image": photo("red"), "name": MAFIA}, path="/deck")
        assert saved == await send(2, path="/deck") and not await send(1, path="/deck")
        assert saved[MAFIA].startswith("data:image/webp;base64,")
        created = await send(1, {"action": "create"})
        code = created["room"]["code"]
        assert created["invite"].endswith("mafia_" + code)
        for uid in range(2, 6):
            await send(uid, dict(action="join", code=code.lower()))

        async def act(uid, action, **kwargs):
            v = (await send(uid))["room"]["version"]
            return (await send(uid, dict(code=code, version=v, action=action, **kwargs)))["room"]

        assert not (await act(1, "host"))["offers"]
        await act(2, "offer")
        offered = (await send(1))["room"]["offers"][0]["token"]
        chosen = await act(1, "select", token=offered)
        assert saved[MAFIA] in json.dumps(chosen)
        assert saved[MAFIA] not in json.dumps(await send(3))
        await act(2, "withdraw")
        assert not (await send(1))["room"]["selected"]
        await act(2, "offer")
        await act(1, "select", token=(await send(1))["room"]["offers"][0]["token"])
        await act(2, "leave")
        assert not (await send(1))["room"]["offers"]
        await send(2, dict(action="join", code=code))
        await act(2, "offer")
        await act(1, "select", token=(await send(1))["room"]["offers"][0]["token"])
        await act(1, "count", name=MAFIA, count=1)
        await act(1, "add", name="Гость", image=photo("blue"))
        host = await act(1, "deal")
        await send(2, {"image": None, "name": MAFIA}, path="/deck")
        assert (await send(1))["room"] == host
        assert await send(1, path=f'?since={code}-{host["version"]}') == {"unchanged": True}
        images = {p["card"]["name"]: p["card"]["image"] for p in host["players"]}
        assert images[MAFIA] == saved[MAFIA] and images["Гость"] and images["Гость"] != saved[MAFIA]
        for uid in range(2, 6):
            player = (await send(uid))["room"]
            assert (saved[MAFIA] in json.dumps(player)) == (player["card"]["name"] == MAFIA)
        lobby = await act(1, "finish")
        assert lobby["selected"] and lobby["selected"] == lobby["offers"][0]["token"]
        assert saved[MAFIA] in json.dumps(lobby)
        assert saved[MAFIA] not in json.dumps(await send(3))
        await act(1, "deal")
        await act(2, "leave", dealt=True, round=2)
        lobby = await act(1, "finish")
        assert not lobby["selected"] and not lobby["offers"]
        assert saved[MAFIA] not in json.dumps(lobby)


def test_mixed_handoff_scoped_to_current_guest_and_host_pin():
    t = Table(1)
    for name in ("", " ", "Лена", "Я" * 33):
        with pytest.raises(RoomError):
            t.send("guest", name=name)
    with pytest.raises(RoomError):
        t.send("guest", 2, name="Ася")
    t.send("guest", name="Ася")
    with pytest.raises(RoomError):
        t.send("guest", name=" ася ")
    lobby = t.send("guest", name="Олег")
    assert lobby["cards"][0]["count"] == 3
    assert len(t.rooms.active) == 2
    for bad in [None, 1234, "1", "abcd", "12 3"]:
        with pytest.raises(RoomError):
            t.send("deal", pin=bad)
    t.send("count", name=MAFIA, count=1)
    start = t.send("deal", pin="0123")
    assert start == t.rooms.request(1, "", None, 2)
    assert start["passing"]["current"]["name"] == "Ася"
    assert not {"players", "notes", "cards"} & start.keys()
    assert "Олег" not in json.dumps(start, ensure_ascii=False) and "0123" not in json.dumps(start)
    online = t.rooms.request(2, "", None, 3)
    assert online["seat"] == 1 and not {"passing", "players", "notes"} & online.keys()
    for action in ["next", "show", "unlock", "guest", "remove_guest"]:
        with pytest.raises(RoomError):
            t.send(action, 2, pin="0123", name="Ася", seat=1)
    for action in ["show", "guest", "remove_guest", "notes", "deal"]:
        with pytest.raises(RoomError):
            t.send(action, seat=1, name="Ася", notes="...")
    second = t.send("next")
    assert second["passing"]["current"]["name"] == "Олег"
    assert "Ася" not in json.dumps(second, ensure_ascii=False)
    with pytest.raises(RoomError):
        t.send("next", version=start["version"])
    assert t.send("next")["passing"]["current"] is None
    with pytest.raises(RoomError):
        t.send("unlock", pin="0000")
    host = t.send("unlock", pin="0123")
    assert [p["seat"] for p in host["players"]] == [1, 2, 3]
    assert host["players"][0]["card"] == online["card"]
    assert host["players"][1:] == [start["passing"]["current"], second["passing"]["current"]]
    t.send("notes", notes="Запись")
    replay = t.send("show", seat=1, pin="1537")
    assert replay["passing"]["current"]["card"] == online["card"]
    assert "notes" not in replay and "players" not in replay
    t.send("next")
    assert t.send("unlock", pin="1537")["notes"] == "Запись"
    t.send("close")
    assert not t.rooms.active and not t.rooms.rooms
    assert all(type(u) is int for u in t.rooms.previous)


def test_guests_count_toward_limit_and_pin_cooldown():
    t = Table(0)
    for i in range(24):
        t.send("guest", name=f"Гость {i}")
    for action in ("guest", "join"):
        with pytest.raises(RoomError):
            t.send(action, 1 if action == "guest" else 2, name="Лишний")
    lobby = t.send("remove_guest", name="Гость 0")
    assert lobby["cards"][0]["count"] == 23
    t.send("join", 2)
    handoff = t.send("deal", pin="0000")
    for pin in ["1111"] * 5 + ["0000"]:
        with pytest.raises(RoomError):
            t.send("unlock", pin=pin)
    result = t.rooms.request(1, "", dict(action="unlock", code=t.code, pin="0000", version=handoff["version"]), 32)
    assert len(result["players"]) == 24


def test_finish_keeps_room_and_deck_and_allows_another_host():
    t = Table(2)
    t.send("guest", name="Ира")
    t.send("add", name="Почтальон", text="Особая роль")
    t.send("count", name=MAFIA, count=1)
    t.send("count", name=CIVILIAN, count=1)
    first = t.send("deal", pin="0123")
    with pytest.raises(RoomError):
        t.send("finish")
    t.send("next")
    t.send("unlock", pin="0123")
    saved = t.send("notes", notes="Первая ночь")
    with pytest.raises(RoomError):
        t.send("finish", 2)
    with pytest.raises(RoomError):
        t.send("finish", version=first["version"])

    lobby = t.send("finish")
    assert lobby["round"] == 2 and lobby["host"] and not lobby["dealt"]
    assert lobby["members"][-1] == dict(name="Ира", guest=True)
    assert not lobby["auto"]
    assert not {"players", "notes", "card", "passing"} & lobby.keys()
    for uid in (1, 2, 3):
        view = t.rooms.request(uid, "", None, 2)
        assert view["code"] == t.code and not view["dealt"] and "card" not in view
    with pytest.raises(RoomError):
        t.send("finish")
    t.send("resign")
    assert t.send("host", 2)["cards"] == lobby["cards"]
    with pytest.raises(RoomError):
        t.send("deal", pin="3456")
    second = t.send("deal", 2, pin="3456")
    assert second["round"] == 2 and second["passing"]["index"] == 0
    assert "card" in t.rooms.request(1, "", None, 3)
    with pytest.raises(RoomError):
        t.send("leave", 3, dealt=True, round=1)
    with pytest.raises(RoomError):
        t.send("finish", 2, version=saved["version"])
    t.send("next", 2)
    with pytest.raises(RoomError):
        t.send("unlock", 2, pin="0123")
    host = t.send("unlock", 2, pin="3456")
    assert host["notes"] == ""
    assert {p["name"] for p in host["players"]} == {"Лена", "3", "Ира"}
    t.send("close", 2)
    assert not t.rooms.active and not t.rooms.rooms


def test_finish_recounts_seats_and_can_discard_a_locked_deal():
    t = Table(2)
    t.send("guest", name="Вера")
    t.send("deal", pin="1111")
    t.send("leave", 2, dealt=True, round=1)
    t.send("next")
    lobby = t.send("finish")
    assert lobby["cards"][0]["count"] == 2 and "passing" not in lobby
    t.send("remove_guest", name="Вера")
    t.send("join", 4)
    assert len(t.send("deal")["players"]) == 2
    t.send("finish")
    assert t.send("deal")["round"] == 3
