from dataclasses import dataclass, field


@dataclass
class Pet:
    name: str = "Булочка"
    kind: int = 0
    coat: int = 0
    ears: int = 0
    bow: int = 0


@dataclass
class Visit:
    pet: Pet
    day: str
    secret: bool
    daily: bool
    room: int
    rug: int
    toy: int
    invited: bool = False


@dataclass
class PetHome:
    pets: list[Pet] = field(default_factory=list)
    delivery: list[Pet] = field(default_factory=list)
    clean: bool = False
    completed: bool = False
    seen: list[Pet] = field(default_factory=list)
    fed_until: list[int] = field(default_factory=list)
    favorite: int = 0
    room: int = 0
    rug: int = 0
    toy: int = 1
    owned: list[str] = field(default_factory=list)
    album: list[Visit] = field(default_factory=list)
    paid: str = ""
    bonus: str = ""
    revision: int = 0
    foam: int = 0
    sponge: int = 0
    brush: int = 0
