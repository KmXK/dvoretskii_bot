from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RulePattern:
    regex: str = ""
    ignore_case_flag: int = 1
    mode: str = "regex"
    phrase: str = ""


@dataclass
class Response:
    from_chat_id: int
    message_id: int
    probability: int

    text: Optional[str] = None
    reaction_emoji: Optional[str] = None
    media_type: str = ""
    file_id: str = ""
    caption: str = ""


@dataclass
class Rule:
    from_users: set[int]
    pattern: RulePattern
    responses: list[Response]
    tags: list[str]
    id: int = 0
    # Чаты, в которых правило срабатывает. Пустой набор => правило молчит везде.
    # Распространение правила = добавление чатов сюда (см. чат-пикер в rule.py).
    chats: set[int] = field(default_factory=set)
    paused_chats: set[int] = field(default_factory=set)
    owner_id: int = 0
    # String keys survive JSON storage. Linking a chat does not grant global edit rights.
    shared_by: dict[str, int] = field(default_factory=dict)
