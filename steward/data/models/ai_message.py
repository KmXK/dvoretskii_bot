from dataclasses import dataclass


@dataclass
class AiMessage:
    timestamp: float
    message_id: int
    handler: str = ""
    explicit_dialogue: bool = False
    history_source_id: int | None = None
    web_search: bool = False
    topic_id: int | None = None
