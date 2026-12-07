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
