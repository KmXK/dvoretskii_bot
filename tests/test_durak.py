from random import Random

import pytest

from steward.durak.engine import Game
from steward.durak.http import Lobby
from steward.data.models.user import User


@pytest.mark.parametrize("transfer", [True, False])
def test_bots_finish(transfer):
    for seed in range(50):
        g = Game(transfer, rng=Random(seed))
        for _ in range(1500):
            if g.result is not None:
                break
            cards = g.deck + sum(g.hands, []) + [c for pair in g.table for c in pair if c]
            assert len(cards) == len(set(cards))
            assert len(g.table) <= 6
            g.play(g.bot())
        assert g.result in (-1, 0, 1)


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
