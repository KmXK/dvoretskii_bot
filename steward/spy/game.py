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
ABSENCE = 90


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
    guest_of: int | None = None
    left: bool = False
    last_message: float = -10


@dataclass
class Room:
    code: str
    host: int
    private: bool
    count: int
    touched: float = 0.0
    players: dict[int, Player] = field(default_factory=dict)
    phase: str = "lobby"
    stage: int = 0
    round: int = 0
    spies: set[int] = field(default_factory=set)
    active: set[int] = field(default_factory=set)
    ready: set[int] = field(default_factory=set)
    votes: dict[int, int] = field(default_factory=dict)
    runoff: set[int] = field(default_factory=set)
    places: tuple[str, ...] = PLACES
    location: str = ""
    winner: str = ""
    summary: str = ""
    messages: list[dict] = field(default_factory=list)
    events: list[str] = field(default_factory=list)

    def add(self, name, now, guest_of=None):
        check(self.phase == "lobby", "Партия уже идёт.")
        check(len(self.players) < LIMIT, "В комнате нет мест.")
        seat = next(i for i in range(1, LIMIT + 1) if i not in self.players)
        self.players[seat] = Player(seat, name, now, guest_of)
        return seat

    def absent(self, seat, now):
        player = self.players.get(seat)
        return bool(player and not player.left and not player.guest_of and now - player.seen >= ABSENCE)

    def seats_for(self, owner):
        return [owner] + [s for s, p in self.players.items() if p.guest_of == owner]

    def turn(self, seats):
        if self.phase == "deal":
            pending = self.active - self.ready
        elif self.phase == "vote":
            pending = self.voters - self.votes.keys()
        else:
            return None
        return next((s for s in seats if s in pending), None)

    def device_action(self, owner, action, body, now):
        seats = self.seats_for(owner)
        if action == "add_guest":
            name = body.get("name")
            check(isinstance(name, str) and 0 < len(name.strip()) <= 28, "Введите имя гостя.")
            self.add(name.strip(), now, guest_of=owner)
        elif action == "remove_guest":
            guest = body.get("seat")
            check(self.phase == "lobby" and type(guest) is int and guest in seats[1:])
            self.leave(guest)
        else:
            actor = body.get("seat", owner)
            check(type(actor) is int and actor in seats)
            if len(seats) > 1 and (action == "vote" or (action == "ready" and self.phase == "deal")):
                check(actor == self.turn(seats), "Сейчас очередь другого игрока.")
            self.play(actor, action, body, now)

    def transition(self, phase):
        self.stage += 1
        self.phase = phase
        self.ready.clear()
        self.votes.clear()
        self.runoff.clear()

    def discuss(self):
        self.round += 1
        self.transition("talk")

    @property
    def voters(self):
        if len(self.active) == 2:
            return {s for s, p in self.players.items() if s not in self.active and not p.left}
        return self.active

    def finish(self, team, reason):
        self.winner = team
        self.summary = reason
        self.transition("end")

    def record_exit(self, seat, reason):
        self.active.remove(seat)
        self.events.append(f"{reason} · №{seat} {self.players[seat].name}")

    def check_winner(self):
        if not self.active:
            self.finish("draw", "Все игроки покинули стол.")
        elif not (self.spies & self.active):
            self.finish("locals", "В игре не осталось шпионов.")
        elif len(self.active) == 1:
            self.finish("spies", "Шпион остался за столом один.")

    def leave(self, seat):
        self.leave_seats([seat])

    def leave_seats(self, seats):
        # A disconnected phone leaves in one step, before deciding the winner.
        for seat in seats:
            if self.phase == "lobby":
                del self.players[seat]
            else:
                self.players[seat].left = True
                self.votes.pop(seat, None)
        if self.host in seats:
            self.host = next((s for s, p in self.players.items() if not p.left and not p.guest_of), 0)
        if self.phase in ("lobby", "end"):
            return
        leaving = self.active.intersection(seats)
        for seat in sorted(leaving):
            self.record_exit(seat, "Выход")
        if leaving:
            self.check_winner()
            if self.phase in ("talk", "vote"):
                self.discuss()
                return
        self.advance()

    def resolve(self):
        totals = Counter(self.votes.values())
        top = max(totals.values(), default=0)
        leaders = {s for s in (self.runoff or self.active) if totals[s] == top}
        if len(leaders) > 1 and not self.runoff and top:
            self.transition("vote")
            self.runoff = leaders
            return
        reason = "Жребий" if len(leaders) > 1 else f"Совет {self.round} · голосов {top}"
        self.record_exit(rng.choice(sorted(leaders)), reason)
        self.check_winner()
        if self.phase != "end":
            self.discuss()

    def advance(self):
        if self.phase == "deal" and self.active <= self.ready:
            self.discuss()
        elif self.phase == "talk" and len(self.ready & self.active) * 2 > len(self.active):
            self.transition("vote")
            if not self.voters:
                self.resolve()
        elif self.phase == "vote" and self.voters <= self.votes.keys():
            self.resolve()

    def play(self, seat, action, body, now):
        player = self.players[seat]
        if action == "start":
            check(seat == self.host and self.phase == "lobby")
            check(len(self.players) >= max(3, self.count), "Дождитесь остальных игроков.")
            self.active = set(self.players)
            size = self.count or rng.randint(1, len(self.active))
            self.spies = set(rng.sample(sorted(self.active), size))
            self.location = rng.choice(self.places)
            self.transition("deal")
        elif action == "reset":
            check(seat == self.host and self.phase == "end")
            self.players = {s: p for s, p in self.players.items() if not p.left}
            self.spies.clear()
            self.active.clear()
            self.events.clear()
            self.messages.clear()
            self.location = self.summary = self.winner = ""
            self.round = 0
            self.transition("lobby")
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
            self.advance()
        elif action == "unready":
            check(seat in self.active and self.phase == "talk")
            self.ready.discard(seat)
        elif action == "vote":
            target = body.get("target")
            check(self.phase == "vote" and seat in self.voters and seat not in self.votes)
            check(type(target) is int and target != seat and target in (self.runoff or self.active))
            self.votes[seat] = target
            self.advance()
        else:
            raise GameError("Неизвестное действие.")

    def info(self):
        return dict(code=self.code, private=self.private, count=self.count,
                    owner=self.players[self.host].name, size=len(self.players))

    def view(self, seat, now):
        finished = self.phase == "end"
        seats = self.seats_for(seat)
        shared = len(seats) > 1
        turn = self.turn(seats)
        # Shared phones only receive the next unconfirmed card during the deal.
        card = seat if not shared else turn if self.phase == "deal" else None
        roster = []
        for s, p in self.players.items():
            roster.append(dict(seat=s, name=p.name, left=p.left, online=now - p.seen < 12,
                               guest=bool(p.guest_of), dismissible=seat == self.host and self.absent(s, now),
                               ready=s in self.ready or s in self.votes, active=s in self.active,
                               spy=(s in self.spies) if finished else None))
        return dict(**self.info(), me=seat, host=self.host, phase=self.phase, stage=self.stage,
                    round=self.round, roster=roster,
                    claim=self.absent(self.host, now), seats=seats, turn=turn, spy=card in self.spies if card else None,
                    location=self.location if finished or (card and card not in self.spies) else None,
                    voters=sorted(self.voters), vote=None if shared else self.votes.get(seat),
                    runoff=sorted(self.runoff), winner=self.winner,
                    summary=self.summary, events=self.events, messages=self.messages)
