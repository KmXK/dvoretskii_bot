"""One synchronous state machine per mixed-device table."""
from dataclasses import dataclass
import secrets

from .packs import PACKS


class GameError(Exception):
    pass


def check(ok, message="Сейчас это действие недоступно."):
    if not ok:
        raise GameError(message)


def clean(value, length):
    check(isinstance(value, str))
    result = " ".join(value.split())
    check(0 < len(result) <= length, f"Нужно от 1 до {length} символов.")
    return result


def pack_from(body):
    title = clean(body.get("title"), 32)
    words = body.get("words")
    check(isinstance(words, list) and 5 <= len(words) <= 500, "Нужно от 5 до 500 карточек.")
    words = [clean(w, 60) for w in words]
    check(len({w.casefold().replace("ё", "е") for w in words}) == len(words), "Есть повторяющиеся слова.")
    return dict(title=title, words=words)


@dataclass
class Player:
    name: str
    device: int
    team: int


class Room:
    def __init__(self, code, pack):
        self.code = code
        self.players: dict[int, Player] = {}
        self.seen: dict[int, float] = {}
        self.offers = {}
        self.pack = pack
        self.host = 1
        self.serial = 0
        self.stage = 0
        self.phase = "lobby"
        self.teams = 2
        self.scores = []
        self.queue = []
        self.deck = []
        self.word = None
        self.deadline = 0
        self.turn = 0
        self.hits = self.skips = 0
        self.proxy = None
        self.result = None

    def add(self, name, now, device=None):
        check(self.phase == "lobby", "Партия уже началась.")
        check(len(self.players) < 20, "В комнате уже 20 игроков.")
        name = clean(name, 28)
        team = min(range(self.teams), key=lambda t: sum(p.team == t for p in self.players.values()))
        self.serial += 1
        if device is None:
            device = self.serial
            self.seen[device] = now
        self.players[self.serial] = Player(name, device, team)
        return self.serial

    def leave(self, seat):
        del self.seen[seat]
        if not self.seen:
            return
        if self.host == seat:
            self.host = max(self.seen, key=self.seen.get)
        if self.proxy == seat:
            self.proxy = None
        for key, p in list(self.players.items()):
            if p.device == seat:
                if self.phase == "lobby":
                    del self.players[key]
                else:
                    p.device = self.host
        if self.phase == "lobby":
            self.withdraw(seat)
        self.stage += 1

    def withdraw(self, seat):
        if self.offers.pop(seat, None) and self.pack == f"offer-{seat}":
            self.pack = "warmup"

    def packs(self):
        return {**PACKS, **{f"offer-{k}": v for k, v in self.offers.items()}}

    def start(self):
        groups = [[i for i, p in self.players.items() if p.team == t] for t in range(self.teams)]
        check(min(map(len, groups)) >= 2, "В каждой команде нужно хотя бы двое.")
        # Give each team as many turns as the largest team.
        self.queue = [g[i % len(g)] for i in range(max(map(len, groups))) for g in groups]
        self.scores = [0] * self.teams
        self.turn = self.hits = self.skips = 0
        self.phase = "ready"
        self.deck = []
        self.word = self.proxy = self.result = None

    def draw(self):
        if not self.deck:
            self.deck = self.packs()[self.pack]["words"].copy()
            secrets.SystemRandom().shuffle(self.deck)
            if self.word == self.deck[-1]:
                self.deck[0], self.deck[-1] = self.deck[-1], self.deck[0]
        self.word = self.deck.pop()

    @property
    def device(self):
        return self.proxy or self.players[self.queue[self.turn]].device

    def tick(self, now):
        if self.phase == "play" and now >= self.deadline:
            self.phase = "last"
            self.stage += 1

    def configure(self, seat, action, body, library, now):
        host = seat == self.host
        target = body.get("id")
        if action in ("move", "remove", "rename"):
            check(type(target) is int and target in self.players)
            player = self.players[target]
            check(host or player.device == seat)
            if action == "move":
                team = body.get("team")
                check(type(team) is int and 0 <= team < self.teams)
                player.team = team
            elif action == "remove":
                check(target != player.device)
                del self.players[target]
            else:
                player.name = clean(body.get("name"), 28)
        elif action == "add":
            self.add(body.get("name"), now, seat)
        elif action == "teams":
            count = body.get("count")
            check(host and type(count) is int and 2 <= count <= 4)
            self.teams = count
            for i, p in enumerate(self.players.values()):
                p.team = i % count
        elif action == "offer":
            check(isinstance(target, str) and target in library)
            self.offers[seat] = {**library[target], "author": self.players[seat].name}
            if host:
                self.pack = f"offer-{seat}"
        elif action == "withdraw":
            self.withdraw(seat)
        elif action == "pick":
            check(host and isinstance(target, str) and target in self.packs())
            self.pack = target
        elif action == "start":
            check(host)
            self.start()
        else:
            raise GameError("Действие недоступно в лобби.")

    def play(self, seat, body, library, now):
        action = body.get("action")
        check(body.get("stage") == self.stage, "Игра уже изменилась. Проверьте экран.")
        if action == "claim":
            check(now - self.seen[self.host] > 20)
            self.host = seat
        elif self.phase == "lobby":
            self.configure(seat, action, body, library, now)
        elif action == "reset":
            check(seat == self.host)
            for owner in list(self.offers):
                if owner not in self.seen:
                    self.withdraw(owner)
            self.phase = "lobby"
            self.queue = []
            self.scores = []
            self.word = self.proxy = self.result = None
        elif action == "take":
            check(seat == self.host and self.phase in ("ready", "play", "last"))
            check(now - self.seen[self.device] > 12)
            self.proxy = seat
        elif self.phase == "ready" and action == "begin":
            check(seat == self.device)
            self.phase = "play"
            self.deadline = now + 60
            self.draw()
        elif self.phase == "play" and action in ("hit", "skip"):
            check(seat == self.device)
            if action == "hit":
                self.scores[self.players[self.queue[self.turn]].team] += 1
                self.hits += 1
            else:
                self.skips += 1
            self.draw()
        elif self.phase == "last" and action == "award":
            check(seat == self.device)
            team = body.get("team")
            check(type(team) is int and -1 <= team < self.teams)
            if team >= 0:
                self.scores[team] += 1
            self.result = dict(word=self.word, team=team, hits=self.hits, skips=self.skips)
            self.phase = "end" if self.turn + 1 == len(self.queue) else "summary"
        elif self.phase == "summary" and action == "next":
            check(seat in (self.host, self.device))
            self.turn += 1
            self.hits = self.skips = 0
            self.proxy = self.result = None
            self.phase = "ready"
        else:
            raise GameError("Этап игры уже сменился.")
        self.stage += 1

    def view(self, seat, now):
        players = [dict(id=i, name=p.name, team=p.team, device=p.device,
                        offline=now - self.seen[p.device] > 12) for i, p in self.players.items()]
        offers = {f"offer-{k}": dict(title=v["title"], author=v["author"], size=len(v["words"]))
                  for k, v in self.offers.items()}
        state = dict(code=self.code, me=seat, host=self.host, phase=self.phase, stage=self.stage,
                     players=players, teams=self.teams, pack=self.pack, offers=offers,
                     claim=now - self.seen[self.host] > 20)
        if self.queue:
            state.update(scores=self.scores.copy(), turn=self.turn, queue=self.queue,
                         control=self.device == seat, hits=self.hits, skips=self.skips, result=self.result,
                         take=seat == self.host and now - self.seen[self.device] > 12,
                         remaining=max(0, self.deadline - now) if self.phase == "play" else 0)
            if seat == self.device and self.phase in ("play", "last"):
                state["word"] = self.word
        return state
