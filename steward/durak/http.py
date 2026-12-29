"""In-memory tables. All mutations run synchronously on the app event loop."""
import asyncio
import json
import time
from uuid import uuid4

from aiohttp import web

from steward.api.auth import _origin_allowed, require_user
from steward.data.models.user import User
from .engine import Game


class Table:
    def __init__(self, host, stake, transfer, seats):
        self.seats = seats
        self.id = uuid4().hex
        self.players = [host]
        self.stake = stake
        self.transfer = transfer
        self.game = None
        self.version = 0
        self.reason = ""
        self.collecting = False
        self.deadline = time.time() + 180

    def join(self, user):
        if user.monkeys < self.stake:
            raise ValueError("Недостаточно обезьянок")
        if len(self.players) + 1 == self.seats:
            self.start(user)
        else:
            self.players.append(user)

    def start(self, other=None):
        players = self.players + ([other] if other else [])
        if any(user.monkeys < self.stake for user in players):
            raise ValueError("Недостаточно обезьянок у игрока")
        self.game = Game(self.transfer, seats=self.seats)
        self.players = players + [None] * (self.seats - len(players))
        for user in players:
            user.monkeys -= self.stake
        self.advance()
        self.deadline += 2

    def play(self, move):
        self.game.play(move)
        # Keep the last cards visible before sweeping them off the table.
        while self.game.moves() == ["pass"] and len(self.game.passed) < self.seats - 2:
            self.game.play("pass")
        self.advance()

    def advance(self):
        self.version += 1
        self.collecting = self.game.moves() == ["pass"]
        if self.game.result is not None:
            self.finish(self.game.result, "")
        elif self.collecting:
            self.deadline = time.time() + .85
        else:
            self.deadline = time.time() + (45 if self.players[self.game.turn] else 1.15)

    def finish(self, winner, reason):
        if self.version < 0:
            return
        self.version = -1
        self.reason = reason
        self.game.result = winner
        self.deadline = time.time() + 120
        for i, user in enumerate(self.players):
            if user:
                user.monkeys += self.stake * (1 if winner == -1 else self.seats * (winner == i))

    def name(self, i):
        user = self.players[i]
        if user:
            return user.username or f"Игрок {i+1}"
        return "Бот " + ("Лис", "Феликс", "Луна", "Макс", "Туз", "Мира")[i]

    def summary(self):
        return dict(id=self.id, stake=self.stake, transfer=self.transfer, seats=self.seats,
                    host=self.name(0), occupied=len(self.players))

    def state(self, uid):
        i = next(i for i, p in enumerate(self.players) if p and p.id == uid)
        data = dict(**self.summary(), version=self.version, seconds=max(0, self.deadline-time.time()),
                    me=i, names=[self.name(j) for j in range(len(self.players))])
        g = self.game
        if g:
            data.update(hand=sorted(g.hands[i], key=lambda c: (c[1] == g.trump, c[1], g.cost(c))),
                        counts=list(map(len, g.hands)), turn=g.turn, defender=g.defender,
                        bot=self.players[g.turn] is None, deck=len(g.deck),
                        trump=g.trump, bottom=g.deck[0] if g.deck else None,
                        table=g.table, round=g.round, taking=g.taking, attacking=i != g.defender,
                        winner=self.name(g.result) if g.result is not None and g.result >= 0 else None,
                        collecting=self.collecting, reason=self.reason,
                        moves=g.moves() if g.turn == i and not self.collecting else [],
                        result=None if g.result is None else "draw" if g.result == -1
                        else "win" if g.result == i else "loss")
        return data


class Lobby:
    def __init__(self):
        self.rooms = {}
        self.clients = {}

    def act(self, user, data):
        uid = user.id
        room = self.rooms.get(uid)
        action = data.get("action")
        if not room:
            if action == "create":
                stake = data.get("stake")
                if type(stake) is not int or stake not in (0, 5, 10, 25, 50) or stake > user.monkeys:
                    raise ValueError("Проверьте ставку и баланс")
                seats = data.get("seats", 2)
                if type(seats) is not int or not 2 <= seats <= 6:
                    raise ValueError("За столом от 2 до 6 игроков")
                room = Table(user, stake, data.get("transfer") is True, seats)
                if data.get("bot") is True:
                    room.start(None)
            elif action == "join":
                room = next((r for r in self.rooms.values() if r.id == data.get("id") and not r.game), None)
                if not room:
                    raise ValueError("Стол уже закрыт")
                room.join(user)
            else:
                raise ValueError("Выберите стол")
            self.rooms[uid] = room
            return
        if data.get("id") != room.id or data.get("version") != room.version:
            raise ValueError("Состояние стола изменилось")
        if action == "fill" and not room.game and room.players[0] is user:
            room.start()
        elif action == "leave":
            if room.game and room.version > 0:
                if room.seats == 2:
                    room.finish(int(room.players[0].id == uid), "Сдача")
                else:
                    idx = room.players.index(user)
                    room.players[idx] = None
                    del self.rooms[uid]
                    if room.game.turn == idx:
                        room.deadline = time.time() + 1
            else:
                del self.rooms[uid]
                if not room.game:
                    room.players.remove(user)
        elif (action == "play" and room.version > 0 and
              room.players[room.game.turn] is user):
            room.play(data.get("move"))
        else:
            raise ValueError("Сейчас ход соперника")

    def tick(self):
        changed = False
        for room in set(self.rooms.values()):
            if room.deadline > time.time():
                continue
            changed = True
            if room.version <= 0:
                for p in room.players:
                    if p and self.rooms.get(p.id) is room:
                        del self.rooms[p.id]
            elif room.collecting:
                room.play("pass")
            elif room.players[room.game.turn] is None or room.seats > 2:
                room.play(room.game.bot())
            else:
                room.finish(1-room.game.turn, "Время вышло")
        return changed

    async def publish(self):
        tables = [r.summary() for r in set(self.rooms.values()) if not r.game]
        sends = []
        for ws, user in list(self.clients.items()):
            room = self.rooms.get(user.id)
            sends.append(ws.send_json(dict(balance=user.monkeys, tables=[] if room else tables,
                                           room=room.state(user.id) if room else None)))
        await asyncio.gather(*sends, return_exceptions=True)


KEY = web.AppKey("durak", Lobby)


async def socket(request):
    uid = require_user(request)
    if not _origin_allowed(request):
        raise web.HTTPForbidden()
    users = request.app["repository"].db.users
    user = next((u for u in users if u.id == uid), None)
    if user is None:
        user = User(uid)
        users.append(user)
    lobby = request.app[KEY]
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=2048)
    await ws.prepare(request)
    lobby.clients[ws] = user
    try:
        await lobby.publish()
        async for message in ws:
            if message.type != web.WSMsgType.TEXT:
                continue
            expired = lobby.tick()
            try:
                data = json.loads(message.data)
                if not isinstance(data, dict):
                    raise ValueError("Неизвестная команда")
                lobby.act(user, data)
            except ValueError as exc:
                await ws.send_json({"error": str(exc)})
                if not expired:
                    continue
            await lobby.publish()
    finally:
        lobby.clients.pop(ws, None)
        room = lobby.rooms.get(uid)
        if room and not room.game and user not in lobby.clients.values():
            room.players.remove(user)
            del lobby.rooms[uid]
            await lobby.publish()
    return ws


async def run(lobby):
    while True:
        await asyncio.sleep(.2)
        if lobby.tick():
            await lobby.publish()


async def shutdown(app):
    lobby = app[KEY]
    for room in set(lobby.rooms.values()):
        if room.version > 0:
            room.finish(-1, "Перезапуск")
    await asyncio.gather(*(ws.close() for ws in list(lobby.clients)))


async def lifetime(app):
    task = asyncio.create_task(run(app[KEY]))
    yield
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def register_routes(app):
    app[KEY] = Lobby()
    app.router.add_get("/ws/durak", socket)
    app.cleanup_ctx.append(lifetime)
    app.on_shutdown.append(shutdown)
