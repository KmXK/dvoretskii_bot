from random import Random

import pytest

from steward.durak.engine import Game
from steward.durak.http import Lobby
from steward.data.models.user import User


@pytest.mark.parametrize("transfer", [True, False])
@pytest.mark.parametrize("seats", range(2, 7))
def test_bots_finish(transfer, seats):
    for seed in range(50):
        g = Game(transfer, seats=seats, rng=Random(seed))
        for _ in range(1500):
            if g.result is not None:
                break
            cards = g.deck + sum(g.hands, []) + [c for pair in g.table for c in pair if c]
            assert len(cards) == len(set(cards))
            assert len(g.table) <= 6
            g.play(g.bot())
        assert g.result in range(-1, seats)


def test_transfer():
    g = Game(True)
    g.attack = 0
    g.trump = "♣"
    g.hands = [["6♦", "7♦", "8♣", "9♥"], ["6♠", "7♠"]]
    g.begin()
    g.play("6♦")
    g.play("6♠:send")
    assert g.turn == 0
    g.play("7♦:0")
    assert g.moves() == ["take", "8♣:1"]
    g.play("8♣:1")
    assert g.turn == 1 and "7♠" in g.moves()


def test_stakes():
    lobby = Lobby()
    a, b = User(10), User(20)
    lobby.act(a, dict(action="create", stake=25))
    room = lobby.rooms[a.id]
    assert a.monkeys == 100
    lobby.act(b, dict(action="join", id=room.id))
    assert a.monkeys == b.monkeys == 75
    assert not set(room.state(a.id)["hand"]).intersection(room.game.hands[1])
    room.deadline = 0
    lobby.tick()
    assert sorted([a.monkeys, b.monkeys]) == [75, 125]
    room.finish(-1, "")
    assert a.monkeys + b.monkeys == 200


def test_draw_refunds_both_stakes():
    lobby = Lobby()
    a, b = User(10), User(20)
    lobby.act(a, dict(action="create", stake=50))
    room = lobby.rooms[a.id]
    lobby.act(b, dict(action="join", id=room.id))
    g = room.game
    g.deck.clear()
    g.attack = 0
    g.hands = [["6♦"], ["7♦"]]
    g.begin()
    lobby.act(a, dict(action="play", id=room.id, version=1, move="6♦"))
    with pytest.raises(ValueError):
        lobby.act(a, dict(action="play", id=room.id, version=2, move="take"))
    lobby.act(b, dict(action="play", id=room.id, version=2, move="7♦:0"))
    assert room.collecting
    room.deadline = 0
    lobby.tick()
    assert g.result == -1
    assert a.monkeys == b.monkeys == 100


def test_take_allows_throw_in():
    g = Game()
    g.attack = 0
    g.hands = [["6♦", "6♥", "8♣"], ["6♠", "7♠"]]
    g.begin()
    g.play("6♦")
    assert "6♠:send" not in g.moves()
    g.play("take")
    assert g.moves() == ["pass", "6♥"]
    g.play("6♥")
    g.play("pass")
    assert g.attack == 0 and not g.table
    assert {"6♦", "6♥", "6♠", "7♠"} <= set(g.hands[1])


def test_three_seat_transfer_and_throw_order():
    g = Game(True, seats=3)
    g.attack = 0
    g.trump = "♣"
    g.hands = [["6♦", "7♥"], ["6♠", "9♥"], ["7♦", "7♠", "8♣"]]
    g.begin()
    g.play("6♦")
    g.play("6♠:send")
    assert g.defender == g.turn == 2
    g.play("7♦:0")
    g.play("7♠:1")
    assert g.turn == 1
    g.play("pass")
    assert g.turn == 0
    g.play("7♥")
    g.play("take")
    g.play("pass")
    assert g.attack == 0 and g.round == 3


def test_six_seats_and_host_transfer():
    lobby = Lobby()
    users = [User(i) for i in range(1, 8)]
    lobby.act(users[0], dict(action="create", stake=5, seats=6))
    room = lobby.rooms[1]
    for user in users[1:6]:
        if user.id == 3:
            lobby.act(users[0], dict(action="leave", id=room.id, version=0))
        lobby.act(user, dict(action="join", id=room.id))
    assert room.players[0] is users[1] and not room.game
    assert all(u.monkeys == 100 for u in users)
    lobby.act(users[6], dict(action="join", id=room.id))
    assert not room.game.deck
    assert room.state(7)["counts"] == [6]*6
    assert sum(u.monkeys for u in users) == 670
    for _ in range(1000):
        if room.version == -1:
            break
        room.deadline = 0
        lobby.tick()
    assert room.version == -1
    assert sum(u.monkeys for u in users) == 700


def test_mixed_table():
    lobby = Lobby()
    a, b = User(10), User(20)
    lobby.act(a, dict(action="create", stake=10, seats=4))
    room = lobby.rooms[a.id]
    lobby.act(b, dict(action="join", id=room.id))
    with pytest.raises(ValueError):
        lobby.act(b, dict(action="fill", id=room.id, version=0))
    lobby.act(a, dict(action="fill", id=room.id, version=0))
    assert room.players == [a, b, None, None]
    lobby.act(a, dict(action="leave", id=room.id, version=1))
    assert room.players[0] is None and a.id not in lobby.rooms
    room.finish(1, "")
    assert a.monkeys == 90 and b.monkeys == 130
