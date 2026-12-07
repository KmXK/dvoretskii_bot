import asyncio
import hmac
import json
from unittest.mock import Mock
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.boardgames import room_manager as board
from steward.poker import room_manager as poker
from tests.conftest import make_repository


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "game-room-tests")
    monkeypatch.setattr(board, "_manager", board.BoardRoomManager())
    monkeypatch.setattr(poker, "_manager", poker.RoomManager())
    app = web.Application()
    app["repository"] = make_repository()
    app["metrics"] = Mock()
    app.router.add_get("/ws/boardgames", board.boardgames_ws_handler)
    app.router.add_get("/ws/poker", poker.poker_ws_handler)
    async with TestClient(TestServer(app)) as client:
        yield client
    for manager in (board._manager, poker._manager):
        for room in manager.rooms.values():
            room.cancel_tasks()
    for task in poker._manager._disconnect_timers.values():
        task.cancel()


async def connect(client, path, uid):
    cookie = f"{SESSION_COOKIE}={make_session_token(uid)}"
    return await client.ws_connect(f"/ws/{path}", headers={"Cookie": cookie})


async def connect_miniapp(client, path, uid):
    user = json.dumps({"id": uid, "first_name": f"Player {uid}"})
    key = hmac.digest(b"WebAppData", b"game-room-tests", "sha256")
    signature = hmac.digest(key, f"user={user}".encode(), "sha256").hex()
    ws = await client.ws_connect(f"/ws/{path}")
    await ws.send_json({"type": "auth", "initData": urlencode({"user": user, "hash": signature})})
    return ws


async def receive(ws, kind):
    async with asyncio.timeout(2):
        while True:
            message = await ws.receive_json()
            assert message["type"] != "error" or kind == "error", message
            if message["type"] == kind:
                return message


@pytest.mark.parametrize("game", ["chess", "checkers"])
async def test_two_players_start_move_and_resume(client, game):
    white = await connect(client, "boardgames", 1)
    await white.send_json({"type": "create_room", "gameType": game})
    rid = (await receive(white, "room_joined"))["room"]["id"]
    black = await connect(client, "boardgames", 2)
    await black.send_json({"type": "join_room", "roomId": rid})
    assert (await receive(black, "room_joined"))["role"] == "black"
    waiting = (await receive(black, "room_state"))["state"]
    assert not waiting["started"] and waiting["legalMoves"] == []

    await white.send_json({"type": "start_game"})
    state = (await receive(black, "room_state"))["state"]
    assert state["started"] and state["turn"] == "white"
    move = {"move": "e2e4"} if game == "chess" else {"from": [5, 0], "to": [4, 1]}
    await white.send_json({"type": "move", **move})
    while state["turn"] != "black":
        state = (await receive(black, "room_state"))["state"]
    await black.close()
    back = await connect_miniapp(client, "boardgames", 2)
    restored = (await receive(back, "room_state"))["state"]
    assert restored["board"] == state["board"]
    reply = restored["legalMoves"][0]
    await back.send_json({"type": "move", **({"move": reply} if game == "chess" else reply)})
    assert (await receive(back, "room_state"))["state"]["turn"] == "white"


async def test_poker_replacing_socket_keeps_live_hand(client):
    host = await connect(client, "poker", 1)
    await host.send_json({"type": "create_room", "smallBlind": 10, "bigBlind": 20})
    rid = (await receive(host, "room_joined"))["room"]["id"]
    guest = await connect(client, "poker", 2)
    await guest.send_json({"type": "join_room", "roomId": rid})
    await receive(guest, "room_joined")
    await host.send_json({"type": "start_game"})
    first = (await receive(host, "game_state"))["state"]
    back = await connect(client, "poker", 1)
    assert (await receive(back, "game_state"))["state"]["myCards"] == first["myCards"]
    await host.close()
    await back.send_json({"type": "action", "action": "call"})
    updated = (await receive(back, "game_state"))["state"]
    assert updated["handNum"] == first["handNum"]
    assert updated["lastAction"]["action"] == "call"
    await back.send_json({"type": "start_game"})
    await receive(back, "error")
    await guest.send_json({"type": "action", "action": "check"})
    assert (await receive(back, "game_state"))["state"]["phase"] == "flop"


async def test_timeout_schedules_next_hand_after_sending_state(monkeypatch):
    class Socket:
        async def send_str(self, payload):
            await asyncio.sleep(0)  # A real network write may suspend.

    room = poker.Room("r", "r", 1)
    for uid in (1, 2):
        room.game.add_player(uid, str(uid))
        room.connections[uid] = Socket()
    room.started = room.game.start_hand()
    monkeypatch.setattr(poker, "_TURN_TIMEOUT", 0)
    try:
        room._arm_turn_timer()
        await room._turn_task
        assert room.game.phase == poker.PHASE_SHOWDOWN
        assert room._next_hand_task is not None
    finally:
        room.cancel_tasks()


async def test_last_spectator_leaves_during_disconnect_grace(client, monkeypatch):
    monkeypatch.setattr(board, "GRACE_SECONDS", 0.15)
    host = await connect(client, "boardgames", 1)
    await host.send_json({"type": "create_room", "stake": 10})
    rid = (await receive(host, "room_joined"))["room"]["id"]
    guest = await connect(client, "boardgames", 2)
    await guest.send_json({"type": "join_room", "roomId": rid})
    await receive(guest, "room_state")
    await host.send_json({"type": "start_game"})
    await receive(guest, "room_state")
    viewer = await connect(client, "boardgames", 3)
    await viewer.send_json({"type": "join_room", "roomId": rid})
    await viewer.send_json({"type": "place_bet", "side": "white", "amount": 10})
    await receive(viewer, "bet_ok")

    await host.close()
    await guest.close()
    await viewer.send_json({"type": "leave_room"})
    await receive(viewer, "left_room")
    room = board._manager.rooms[rid]
    assert room.offline == {1, 2}
    await asyncio.gather(*room.grace_tasks.values(), return_exceptions=True)
    assert rid not in board._manager.rooms
    assert not board._manager.player_rooms
    assert [u.monkeys for u in client.app["repository"].db.users] == [100, 100, 100]


async def test_board_waiting_room_transfers_start_button(client):
    host = await connect(client, "boardgames", 1)
    await host.send_json({"type": "create_room"})
    rid = (await receive(host, "room_joined"))["room"]["id"]
    guest = await connect(client, "boardgames", 2)
    await guest.send_json({"type": "join_room", "roomId": rid})
    await receive(guest, "room_state")
    await host.send_json({"type": "leave_room"})
    assert (await receive(guest, "room_updated"))["room"]["creatorId"] == 2
    new_player = await connect(client, "boardgames", 3)
    await new_player.send_json({"type": "join_room", "roomId": rid})
    await receive(new_player, "room_state")
    await guest.send_json({"type": "start_game"})
    assert (await receive(new_player, "room_state"))["state"]["started"]


async def test_paid_poker_exit_and_restart_preserve_stacks(client):
    host = await connect(client, "poker", 1)
    await host.send_json({"type": "create_room", "playForMonkeys": True})
    rid = (await receive(host, "room_joined"))["room"]["id"]
    guest = await connect(client, "poker", 2)
    await guest.send_json({"type": "join_room", "roomId": rid})
    await receive(guest, "room_joined")
    await host.send_json({"type": "start_game"})
    await receive(host, "game_state")
    await guest.send_json({"type": "leave_room"})
    assert (await receive(guest, "left_room"))["monkeysBalance"] == 98
    await receive(host, "game_over")
    room = poker._manager.rooms[rid]
    assert room.game.players[0].chips == 1020

    replacement = await connect(client, "poker", 3)
    await replacement.send_json({"type": "join_room", "roomId": rid})
    await receive(replacement, "room_joined")
    await host.send_json({"type": "update_settings", "startChips": 1000})
    await host.send_json({"type": "start_game"})
    state = (await receive(host, "game_state"))["state"]
    assert state["players"][0]["chips"] + state["players"][0]["bet"] == 1020


async def test_poker_reconnect_on_turn_keeps_cards_and_deadline(client):
    host = await connect(client, "poker", 1)
    await host.send_json({"type": "create_room", "botCount": 1})
    rid = (await receive(host, "room_joined"))["room"]["id"]
    await host.send_json({"type": "start_game"})
    first = (await receive(host, "game_state"))["state"]
    room = poker._manager.rooms[rid]
    deadline = room._turn_deadline
    await host.close()
    back = await connect_miniapp(client, "poker", 1)
    resumed = (await receive(back, "game_state"))["state"]
    assert resumed["myCards"] == first["myCards"]
    assert resumed["actions"] == first["actions"] and "call" in resumed["actions"]
    assert room._turn_deadline == deadline
    await back.send_json({"type": "action", "action": "call"})
    assert (await receive(back, "game_state"))["state"]["lastAction"]["action"] == "call"
