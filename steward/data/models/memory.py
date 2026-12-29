from dataclasses import dataclass
from datetime import datetime


@dataclass
class Memory:
    id: int
    chat_id: int
    topic: int | None
    author: int
    text: str
    kind: str
    status: str
    source: int
    created: datetime
    expires: datetime | None = None
    event: datetime | None = None
