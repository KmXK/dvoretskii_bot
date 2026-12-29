"""Two-seat Durak. Cards are encoded as rank followed by suit."""
from random import SystemRandom

RANKS = "6789XJQKA"
CARDS = [r + s for s in "♠♥♦♣" for r in RANKS]


class Game:
    def __init__(self, transfer=False, *, rng=None):
        self.transfer = transfer
        self.deck = CARDS.copy()
        rng = rng or SystemRandom()
        rng.shuffle(self.deck)
        self.trump = self.deck[0][1]
        self.hands = [[], []]
        self.draw(0)
        trumps = [(self.cost(c), i) for i in range(2) for c in self.hands[i] if c[1] == self.trump]
        self.attack = min(trumps)[1] if trumps else rng.randrange(2)
        self.result = None
        self.round = 0
        self.begin()

    def cost(self, card):
        return RANKS.index(card[0]) + 10 * (card[1] == self.trump)

    def draw(self, first):
        for i in (first, 1-first):
            while self.deck and len(self.hands[i]) < 6:
                self.hands[i].append(self.deck.pop())

    def begin(self):
        self.round += 1
        self.table = []
        self.taking = False
        self.limit = min(6, len(self.hands[1-self.attack]))

    @property
    def turn(self):
        return 1-self.attack if not self.taking and any(not b for _, b in self.table) else self.attack

    def beats(self, card, target):
        return (card[1] in (target[1], self.trump) and self.cost(card) > self.cost(target))

    def moves(self):
        if self.result is not None:
            return []
        hand = self.hands[self.turn]
        if self.turn == self.attack:
            ranks = {c[0] for pair in self.table for c in pair if c}
            moves = ["pass"] if ranks else []
            if len(self.table) < self.limit:
                moves.extend(c for c in hand if not ranks or c[0] in ranks)
            return moves
        moves = ["take"]
        for c in hand:
            for i, (target, cover) in enumerate(self.table):
                if not cover and self.beats(c, target):
                    moves.append(f"{c}:{i}")
            if (self.transfer and not any(b for _, b in self.table)
                    and c[0] == self.table[0][0][0]
                    and len(self.table) < min(6, len(self.hands[self.attack]))):
                moves.append(c + ":send")
        return moves

    def play(self, move):
        if move not in self.moves():
            raise ValueError("Недоступный ход")
        if move == "take":
            self.taking = True
        elif move != "pass":
            card, _, action = move.partition(":")
            self.hands[self.turn].remove(card)
            if action == "send":
                self.limit = min(6, len(self.hands[self.attack]))
                self.attack = 1-self.attack
            if action in ("", "send"):
                self.table.append([card, None])
            else:
                self.table[int(action)][1] = card
        if move == "pass":
            self.finish_round()

    def finish_round(self):
        if self.taking:
            self.hands[1-self.attack].extend(c for pair in self.table for c in pair if c)
        self.draw(self.attack)
        if not self.taking:
            self.attack = 1-self.attack
        if not all(self.hands):
            self.result = -1 if not any(self.hands) else int(bool(self.hands[0]))
        self.begin()

    def bot(self):
        # Only use public information and the bot's own legal moves.
        options = [m for m in self.moves() if m not in ("pass", "take")]
        if not options:
            return self.moves()[0]
        best = min(options, key=lambda m: self.cost(m) - 3 * m.endswith(":send"))
        if self.deck and self.cost(best) >= 10:
            if "pass" in self.moves():
                return "pass"
            if "take" in self.moves() and len(self.deck) > 10 and self.cost(best) >= 15:
                return "take"
        return best
