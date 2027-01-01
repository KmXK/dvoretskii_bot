"""Use the mixed-device seating and turn order of Alias, with private mime prompts."""
import secrets

from steward.alias_game.game import Room, check, clean, word_key

RNG = secrets.SystemRandom()


class Crocodile(Room):
    def __init__(self, code, selected):
        super().__init__(code, selected)
        self.names = ["Мимы", "Иллюзионисты", "Акробаты", "Жонглёры", "Фокусники", "Клоуны"]
        self.mode = "teams"
        self.goal = 10
        self.options = {}
        self.choices = []

    def configure(self, seat, action, body, library, now):
        if action == "format":
            count, mode = body.get("count"), body.get("mode")
            check(seat == self.host and type(count) is int)
            check((mode == "teams" and 2 <= count <= 6) or
                  (mode in ("solo", "coop") and count == 1))
            self.mode, self.teams = mode, count
            for i, p in enumerate(self.players.values()):
                p.team = i % count
        elif action == "start":
            check(seat == self.host)
            self.load(body)
            self.start()
        else:
            check(action in ("add", "remove", "rename", "team_name", "move", "shuffle"))
            super().configure(seat, action, body, library, now)

    def load(self, body):
        options, deck = body.get("options"), body.get("deck")
        check(isinstance(options, dict) and isinstance(deck, list) and len(deck) == 3)
        check(options.get("seconds") in (30, 45, 60, 90, 120))
        check(options.get("level") in ("risk", "mixed", "easy", "medium", "hard"))
        check(all(type(options.get(k)) is bool for k in ("last", "theatre", "penalty")))
        goal = options.get("goal")
        check(type(goal) is int and 0 <= goal <= 999)
        words = set()
        pools = []
        for group in deck:
            check(isinstance(group, list) and 1 <= len(group) <= 2500)
            pool = [clean(w, 60) for w in group]
            for w in pool:
                check(word_key(w) not in words, "Уберите повторяющиеся слова.")
                words.add(word_key(w))
            pools.append(pool)
        self.pools = pools
        self.options = {k: options[k] for k in ("seconds", "level", "last", "theatre", "penalty", "goal")}
        if self.mode == "solo":
            self.options["penalty"] = True
        self.goal = goal

    def start(self):
        super().start()
        if self.mode == "coop":
            self.scores = [0]
        self.bags = [[], [], []]
        self.choices = []

    def draw(self):
        level = self.options["level"]
        self.challenge = RNG.randrange(6) if self.options["theatre"] else None
        self.choices = []
        self.word = None
        for i, name in enumerate(("easy", "medium", "hard")):
            if level not in (name, "mixed", "risk"):
                continue
            if not self.bags[i]:
                self.bags[i] = self.pools[i].copy()
                RNG.shuffle(self.bags[i])
            if level == "risk":
                self.choices.append(RNG.choice(self.bags[i]))
        if level != "risk":
            i = RNG.randrange(3) if level == "mixed" else ("easy", "medium", "hard").index(level)
            self.word = self.bags[i].pop()
            self.points = 1
            self.choices = []

    def tick(self, now):
        if self.phase == "play" and now >= self.deadline:
            if self.word and self.options["last"]:
                self.phase = "last"
            else:
                self.finish()
            self.stage += 1

    def validate_target(self, target, last):
        index = 0 if self.mode == "coop" else self.score_index()
        check(type(target) is int and -1 <= target < len(self.scores))
        check(target == -1 or self.mode != "solo" or target != index)
        check(last or self.mode == "solo" or target in (-1, index))

    def mark(self, target, last):
        self.validate_target(target, last)
        points = self.points + int(self.options["theatre"])
        cost = (2 if self.options["level"] == "risk" else 1) if self.options["penalty"] else 0
        self.cards.append(dict(word=self.word, target=target, points=points, cost=0 if last else cost, last=last))
        self.recount()

    def recount(self):
        index = 0 if self.mode == "coop" else self.score_index()
        self.scores = self.before_turn.copy()
        for card in self.cards:
            target = card["target"]
            if target == -1:
                self.scores[index] -= card["cost"]
            else:
                self.scores[target] += card["points"]
                if self.mode == "solo":
                    self.scores[index] += card["points"]

    def finish(self):
        self.result = dict(cards=self.cards)
        best = max(self.scores)
        over = (self.turn + 1 == len(self.queue) if not self.goal or self.mode == "coop" else
                (self.turn + 1) % len(self.scores) == 0 and best >= self.goal and self.scores.count(best) == 1)
        self.phase = "end" if over else "summary"

    def play(self, seat, body, library, now):
        action = body.get("action")
        check(body.get("stage") == self.stage, "Игра уже изменилась. Проверьте экран.")
        if self.phase in ("play", "last") and action in ("choose", "mark"):
            check(seat == self.device)
            if action == "choose":
                i = body.get("index")
                check(self.phase == "play" and self.choices and type(i) is int and 0 <= i < 3)
                self.word, self.points = self.choices[i], i + 1
                self.bags[i].remove(self.word)
                self.choices = []
            else:
                check(self.word)
                self.mark(body.get("target"), self.phase == "last")
                if self.phase == "last":
                    self.finish()
                else:
                    self.draw()
        elif self.phase in ("summary", "end") and action == "revise":
            check(seat in (self.host, self.device))
            i, target = body.get("index"), body.get("target")
            check(type(i) is int and 0 <= i < len(self.cards))
            card = self.cards[i]
            self.validate_target(target, card["last"])
            card["target"] = target
            self.recount()
            self.finish()
        else:
            check(action not in ("hit", "skip", "award", "correct", "correct_last"))
            super().play(seat, body, library, now)
            if action == "begin":
                self.deadline = now + self.options["seconds"]
            return
        self.stage += 1

    def view(self, seat, now):
        state = super().view(seat, now)
        state.update(mode=self.mode, options=self.options)
        if self.queue and seat == self.device and self.phase in ("play", "last"):
            state.update(choices=self.choices, points=self.points if self.word else 0, challenge=self.challenge)
        return state
