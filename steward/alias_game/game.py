"""One synchronous state machine per mixed-device table."""
from dataclasses import dataclass
import secrets
import time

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


def word_key(word):
    return word.casefold().replace("ё", "е")


def selection(ids, packs):
    check(isinstance(ids, list) and len(ids) <= len(packs))
    check(all(isinstance(i, str) and i in packs for i in ids))
    check(len(ids) == len(set(ids)))
    return ids.copy()


def pack_from(body):
    title = clean(body.get("title"), 32)
    words = body.get("words")
    check(isinstance(words, list) and 5 <= len(words) <= 500, "Нужно от 5 до 500 карточек.")
    words = [clean(w, 60) for w in words]
    check(len({word_key(w) for w in words}) == len(words), "Есть повторяющиеся слова.")
    return dict(title=title, words=words)


@dataclass
class Player:
    name: str
    device: int
    team: int


class Room:
    def __init__(self, code, selected):
        self.code = code
        self.touched = 0.0
        self.players: dict[int, Player] = {}
        self.seen: dict[int, float] = {}
        self.offers = {}
        self.selected = selection(selected, PACKS)
        self.histories: dict[int, dict[int, int]] = {}
        self.source = None
        self.round = 0
        self.goal = 0
        self.host = 1
        self.serial = 0
        self.stage = 0
        self.phase = "lobby"
        self.teams = 2
        self.names = ["Искры", "Кометы", "Молнии", "Призраки"]
        self.scores = []
        self.queue = []
        self.deck = []
        self.word = None
        self.deadline = 0
        self.turn = 0
        self.hits = self.skips = 0
        self.proxy = None
        self.result = None

    def add(self, name, now, device=None, history=None):
        check(self.phase == "lobby", "Партия уже началась.")
        check(len(self.players) < 20, "В комнате уже 20 игроков.")
        name = clean(name, 28)
        team = min(range(self.teams), key=lambda t: sum(p.team == t for p in self.players.values()))
        self.serial += 1
        if device is None:
            device = self.serial
            self.seen[device] = now
            self.histories[device] = history if history is not None else {}
        self.players[self.serial] = Player(name, device, team)
        return self.serial

    def leave(self, seat):
        del self.seen[seat]
        del self.histories[seat]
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
        key = f"offer-{seat}"
        if self.offers.pop(seat, None) and key in self.selected:
            self.selected.remove(key)
            if not self.selected:
                self.selected = ["warmup"]

    def packs(self):
        return {**PACKS, **{f"offer-{k}": v for k, v in self.offers.items()}}

    def shuffle_teams(self):
        players = list(self.players.values())
        check(len(players) >= self.teams)
        rng = secrets.SystemRandom()
        rng.shuffle(players)
        order = list(range(self.teams))
        rng.shuffle(order)
        targets = [order[i % self.teams] for i in range(len(players))]
        # A team relabel alone doesn't give anyone a new teammate.
        if (len(players) > self.teams
                and len({(p.team, t) for p, t in zip(players, targets)}) == self.teams
                and len({p.team for p in players}) == self.teams):
            targets[0], targets[1] = targets[1], targets[0]
        for player, target in zip(players, targets):
            player.team = target

    def start(self):
        check(self.selected, "Выберите хотя бы одну категорию.")
        groups = [[i for i, p in self.players.items() if p.team == t] for t in range(self.teams)]
        check(min(map(len, groups)) >= 2, "В каждой команде нужно хотя бы двое.")
        # Give each team as many turns as the largest team.
        offset = self.round % self.teams
        groups = groups[offset:] + groups[:offset]
        self.queue = [g[(i + self.round // self.teams) % len(g)] for i in range(max(map(len, groups))) for g in groups]
        self.round += 1
        self.scores = [0] * (len(self.players) if self.teams == 1 else self.teams)
        self.turn = self.hits = self.skips = 0
        self.phase = "ready"
        self.deck = []
        self.word = self.proxy = self.result = None

    def refill(self):
        packs = self.packs()
        unique = {}
        for source in self.selected:
            for word in packs[source]["words"]:
                unique.setdefault(word_key(word), (source, word))
        # Unseen cards first. Randomize older cards in age groups to avoid
        # replaying the previous order even after exhausting a small deck.
        fresh, used = [], []
        for key, card in unique.items():
            identity = hash(key)
            stamp = max(h.get(identity, 0) for h in self.histories.values())
            if stamp:
                used.append((stamp, card))
            else:
                fresh.append(card)
        rng = secrets.SystemRandom()
        rng.shuffle(fresh)
        used.sort(key=lambda pair: pair[0])
        batch = max(2, len(used) // 4)
        for i in range(0, len(used), batch):
            group = [card for _, card in used[i:i + batch]]
            rng.shuffle(group)
            fresh.extend(group)
        self.deck = fresh[::-1]

    def draw(self):
        if not self.deck:
            self.refill()
        self.source, self.word = self.deck.pop()
        # Retain no text from other players' private packs in account history.
        key, stamp = hash(word_key(self.word)), time.monotonic_ns()
        for history in self.histories.values():
            history.pop(key, None)
            history[key] = stamp
            if len(history) > 16000:
                del history[next(iter(history))]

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
        elif action == "team_name":
            team = body.get("team")
            check(type(team) is int and 0 <= team < self.teams)
            check(host or self.players[seat].team == team)
            name = clean(body.get("name"), 24)
            for i, other in enumerate(self.names):
                if i != team and name.casefold() == other.casefold():
                    check(i >= self.teams, "Такое название уже занято.")
                    self.names[i] = self.names[team]
            self.names[team] = name
        elif action == "goal":
            goal = body.get("goal")
            check(host and type(goal) is int and 0 <= goal <= 999)
            self.goal = goal
        elif action == "shuffle":
            check(host)
            self.shuffle_teams()
        elif action == "teams":
            count = body.get("count")
            check(host and type(count) is int and 1 <= count <= 4)
            self.teams = count
            for i, p in enumerate(self.players.values()):
                p.team = i % count
        elif action == "offer":
            check(isinstance(target, str) and target in library)
            self.offers[seat] = {**library[target], "author": self.players[seat].name}
            if host and f"offer-{seat}" not in self.selected:
                self.selected.append(f"offer-{seat}")
        elif action == "withdraw":
            self.withdraw(seat)
        elif action == "pick":
            check(host)
            self.selected = selection(body.get("selected"), self.packs())
        elif action == "start":
            check(host)
            self.start()
        else:
            raise GameError("Действие недоступно в лобби.")

    def score_index(self):
        speaker = self.queue[self.turn]
        return list(self.players).index(speaker) if self.teams == 1 else self.players[speaker].team

    def finish_turn(self, cards, team):
        self.hits = sum(card["hit"] for card in cards)
        self.skips = len(cards) - self.hits
        delta = [0] * len(self.scores)
        index = self.score_index()
        delta[index] = self.hits if self.teams == 1 else self.hits - self.skips
        if team >= 0:
            delta[index if self.teams == 1 else team] += 1
        self.scores = [score + change for score, change in zip(self.before_turn, delta)]
        self.result = dict(word=self.word, team=team, cards=cards, delta=delta,
                           hits=self.hits, skips=self.skips)
        finished = self.turn + 1 == len(self.queue)
        if self.goal:
            best = max(self.scores)
            finished = ((self.turn + 1) % len(self.scores) == 0 and best >= self.goal
                        and self.scores.count(best) == 1)
        self.phase = "end" if finished else "summary"

    def play(self, seat, body, library, now):
        action = body.get("action")
        check(body.get("stage") == self.stage, "Игра уже изменилась. Проверьте экран.")
        if action == "claim":
            check(now - self.seen[self.host] > 20)
            self.host = seat
        elif self.phase == "lobby":
            self.configure(seat, action, body, library, now)
        elif action == "rematch":
            check(seat == self.host and self.phase == "end")
            self.start()
        elif action == "reset":
            check(seat == self.host)
            for owner in list(self.offers):
                if owner not in self.seen:
                    self.withdraw(owner)
            self.phase = "lobby"
            self.queue = []
            self.cards = []
            self.scores = []
            self.word = self.proxy = self.result = None
        elif action == "take":
            check(seat == self.host and self.phase in ("ready", "play", "last"))
            check(now - self.seen[self.device] > 12)
            self.proxy = seat
        elif self.phase == "ready" and action == "begin":
            check(seat == self.device)
            self.phase = "play"
            self.before_turn = self.scores.copy()
            self.cards = []
            self.deadline = now + 60
            self.draw()
        elif self.phase == "play" and action in ("hit", "skip"):
            check(seat == self.device)
            team = self.score_index()
            self.cards.append(dict(word=self.word, hit=action == "hit"))
            self.scores[team] += 1 if action == "hit" else (0 if self.teams == 1 else -1)
            if action == "hit":
                self.hits += 1
            else:
                self.skips += 1
            self.draw()
        elif self.phase == "last" and action == "award":
            check(seat == self.device)
            team = body.get("team")
            check(type(team) is int and -1 <= team < self.teams)
            self.finish_turn(self.cards, team)
            self.cards = []
        elif self.phase in ("summary", "end") and action in ("correct", "correct_last"):
            check(seat in (self.host, self.device))
            cards, team = self.result["cards"], self.result["team"]
            if action == "correct":
                index, hit = body.get("index"), body.get("hit")
                check(type(index) is int and 0 <= index < len(cards) and type(hit) is bool)
                cards = cards.copy()
                cards[index] = dict(word=cards[index]["word"], hit=hit)
            else:
                team = body.get("team")
                check(type(team) is int and -1 <= team < self.teams)
            self.finish_turn(cards, team)
        elif self.phase == "summary" and action == "next":
            check(seat in (self.host, self.device))
            self.turn = (self.turn + 1) % len(self.queue)
            self.hits = self.skips = 0
            self.proxy = self.result = None
            self.phase = "ready"
        else:
            raise GameError("Этап игры уже сменился.")
        self.stage += 1

    def view(self, seat, now):
        players = [dict(id=i, name=p.name, team=p.team, device=p.device,
                        offline=now - self.seen[p.device] > 12) for i, p in self.players.items()]
        offers = {f"offer-{k}": dict(title=v["title"], author=v["author"])
                  for k, v in self.offers.items()}
        state = dict(code=self.code, me=seat, host=self.host, phase=self.phase, stage=self.stage,
                     players=players, teams=self.teams, names=self.names[:self.teams],
                     selected=self.selected.copy(), offers=offers, game=self.round, goal=self.goal,
                     claim=now - self.seen[self.host] > 20)
        if self.queue:
            state.update(scores=self.scores.copy(), turn=self.turn, queue=self.queue,
                         control=self.device == seat, hits=self.hits, skips=self.skips, result=self.result,
                         take=seat == self.host and now - self.seen[self.device] > 12,
                         remaining=max(0, self.deadline - now) if self.phase == "play" else 0)
            if seat == self.device and self.phase in ("play", "last"):
                state.update(word=self.word, source=self.source)
        return state
