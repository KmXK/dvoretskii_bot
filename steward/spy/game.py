"""One match. Only seat numbers cross the network, never Telegram IDs."""
from collections import Counter
from dataclasses import dataclass, field
from secrets import SystemRandom

rng = SystemRandom()
PLACES = (
    "Аквапарк", "Арктическая станция", "Аэропорт", "Библиотека", "Ботанический сад",
    "Вагон-ресторан", "Ветеринарная клиника", "Горнолыжный курорт", "Зоопарк",
    "Картинг", "Киностудия", "Космическая станция", "Круизный лайнер", "Летний лагерь",
    "Луна-парк", "Маяк", "Метро", "Музей", "Ночной рынок", "Обсерватория",
    "Океанариум", "Оперный театр", "Отель", "Пекарня", "Планетарий", "Пляж",
    "Радиостудия", "Салон красоты", "Свадьба", "Стадион", "Стройка",
    "Супермаркет", "Тату-салон", "Тропический остров", "Фестиваль музыки", "Цирк",
)
LIMIT = 12
MINUTES = (3, 5, 8, 12)


class GameError(ValueError):
    pass


def check(condition, message="Состояние игры изменилось. Обновите комнату."):
    if not condition:
        raise GameError(message)


@dataclass
class Player:
    seat: int
    name: str
    seen: float
    left: bool = False
    last_message: float = -10


@dataclass
class Room:
    code: str
    host: int
    private: bool
    count: int
    minutes: int
    players: dict[int, Player] = field(default_factory=dict)
    phase: str = "lobby"
    stage: int = 0
    deadline: float = 0
    round: int = 0
    spies: set[int] = field(default_factory=set)
    active: set[int] = field(default_factory=set)
    ready: set[int] = field(default_factory=set)
    votes: dict[int, int] = field(default_factory=dict)
    runoff: set[int] = field(default_factory=set)
    location: str = ""
    winner: str = ""
    summary: str = ""
    messages: list[dict] = field(default_factory=list)
    events: list[str] = field(default_factory=list)

    def add(self, name, now):
        check(self.phase == "lobby", "Партия уже идёт.")
        check(len(self.players) < LIMIT, "В комнате нет мест.")
        seat = next(i for i in range(1, LIMIT + 1) if i not in self.players)
        self.players[seat] = Player(seat, name, now)
        return seat

    def transition(self, phase, now, seconds=0):
        self.stage += 1
        self.phase = phase
        self.deadline = now + seconds if seconds else 0
        self.ready.clear()
        self.votes.clear()
        self.runoff.clear()

    def discuss(self, now):
        self.round += 1
        self.transition("talk", now, 60 if len(self.active) == 2 else self.minutes * 60)

    @property
    def voters(self):
        if len(self.active) == 2:
            return {s for s, p in self.players.items() if s not in self.active and not p.left}
        return self.active

    def finish(self, team, reason):
        self.winner = team
        self.summary = reason
        self.transition("end", 0)

    def eliminate(self, seat, reason):
        self.active.remove(seat)
        self.events.append(f"{reason} · №{seat} {self.players[seat].name}")
        if not (self.spies & self.active):
            self.finish("locals", "В игре не осталось шпионов.")
        elif len(self.active) == 1:
            self.finish("spies", "Шпион остался за столом один.")

    def leave(self, seat, now):
        if self.phase == "lobby":
            del self.players[seat]
        else:
            self.players[seat].left = True
            if seat in self.active and self.phase != "end":
                self.eliminate(seat, "Выход")
                if self.phase in ("talk", "vote"):
                    self.discuss(now)
                elif self.phase == "deal":
                    self.advance(now)
            elif self.phase == "vote":
                self.votes.pop(seat, None)
                self.advance(now)
        if seat == self.host:
            self.host = next((s for s, p in self.players.items() if not p.left), 0)

    def resolve(self, now):
        totals = Counter(self.votes.values())
        top = max(totals.values(), default=0)
        leaders = {s for s in (self.runoff or self.active) if totals[s] == top}
        if len(leaders) > 1 and not self.runoff and top:
            self.transition("vote", now, 30)
            self.runoff = leaders
            return
        reason = "Жребий" if len(leaders) > 1 else f"Совет {self.round} · голосов {top}"
        self.eliminate(rng.choice(sorted(leaders)), reason)
        if self.phase != "end":
            self.discuss(now)

    def advance(self, now):
        expired = now >= self.deadline
        if self.phase == "deal" and (expired or self.active <= self.ready):
            self.discuss(now)
        elif self.phase == "talk" and (expired or len(self.ready & self.active) * 2 > len(self.active)):
            self.transition("vote", now, 45)
        elif self.phase == "vote" and (expired or self.voters <= self.votes.keys()):
            self.resolve(now)

    def play(self, seat, action, body, now):
        player = self.players[seat]
        if action == "start":
            check(seat == self.host and self.phase == "lobby")
            check(len(self.players) >= max(3, self.count), "Дождитесь остальных игроков.")
            self.active = set(self.players)
            size = self.count or rng.randint(1, len(self.active))
            self.spies = set(rng.sample(sorted(self.active), size))
            self.location = rng.choice(PLACES)
            self.transition("deal", now, 45)
        elif action == "reset":
            check(seat == self.host and self.phase == "end")
            self.players = {s: p for s, p in self.players.items() if not p.left}
            self.spies.clear()
            self.active.clear()
            self.events.clear()
            self.messages.clear()
            self.location = self.summary = self.winner = ""
            self.round = 0
            self.transition("lobby", now)
        elif action == "chat":
            check(self.phase == "lobby" or (seat in self.active and self.phase in ("talk", "vote")))
            message = body.get("text")
            check(isinstance(message, str) and 0 < len(message.strip()) <= 280, "Напишите до 280 символов.")
            check(now - player.last_message >= 0.6, "Слишком быстро.")
            player.last_message = now
            self.messages.append(dict(name=player.name, seat=seat, text=message.strip()))
            self.messages = self.messages[-50:]
        elif action == "ready":
            check(seat in self.active and self.phase in ("deal", "talk"))
            self.ready.add(seat)
            self.advance(now)
        elif action == "vote":
            target = body.get("target")
            check(self.phase == "vote" and seat in self.voters and seat not in self.votes)
            check(type(target) is int and target != seat and target in (self.runoff or self.active))
            self.votes[seat] = target
            self.advance(now)
        else:
            raise GameError("Неизвестное действие.")

    def info(self):
        return dict(code=self.code, private=self.private, count=self.count, minutes=self.minutes,
                    owner=self.players[self.host].name, size=len(self.players))

    def view(self, seat, now):
        finished = self.phase == "end"
        roster = []
        for s, p in self.players.items():
            roster.append(dict(seat=s, name=p.name, left=p.left, online=now - p.seen < 12,
                               ready=s in self.ready or s in self.votes, active=s in self.active,
                               spy=(s in self.spies) if finished else None))
        return dict(**self.info(), me=seat, host=self.host, phase=self.phase, stage=self.stage,
                    round=self.round, remaining=max(0, self.deadline - now), roster=roster,
                    spy=seat in self.spies,
                    location=self.location if finished or seat not in self.spies else None,
                    voters=sorted(self.voters), vote=self.votes.get(seat), runoff=sorted(self.runoff), winner=self.winner,
                    summary=self.summary, events=self.events, messages=self.messages)
