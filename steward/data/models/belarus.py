from dataclasses import dataclass, field


@dataclass
class BelarusLocation:
    lat: float
    lon: float
    settlement: str
    region: str
    panorama_url: str


@dataclass
class BelarusGuess:
    lat: float
    lon: float
    distance_m: int
    points: int


@dataclass
class BelarusAttempt:
    guesses: list[BelarusGuess] = field(default_factory=list)
    reward: int = 0
    share_code: str = ""


@dataclass
class BelarusDay:
    rounds: list[BelarusLocation]
    attempts: dict[str, BelarusAttempt] = field(default_factory=dict)


@dataclass
class BelarusRotation:
    seen: str = "0"
    last: list[int] = field(default_factory=list)


@dataclass
class BelarusHistory:
    # Permanent catalogue IDs acquire a shared bit position on first use.
    slots: dict[str, int] = field(default_factory=dict)
    rotations: dict[str, BelarusRotation] = field(default_factory=dict)


@dataclass
class DuelPin:
    lat: float
    lon: float
    revision: int


@dataclass
class BelarusDuel:
    phase: str = "lobby"
    number: int = 0
    deadline: float = 0.0
    host_hp: int = 6000
    guest_hp: int = 6000
    guesses: dict[str, BelarusGuess] = field(default_factory=dict)
    pins: dict[str, DuelPin] = field(default_factory=dict)
    damage: int = 0
    hit: int | None = None
    empty_rounds: int = 0


@dataclass
class BelarusMatch:
    mode: str
    created: str
    host: int
    board: BelarusDay
    guest: int | None = None
    duel: BelarusDuel | None = None
