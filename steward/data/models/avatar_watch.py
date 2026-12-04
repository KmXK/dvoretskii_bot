from dataclasses import dataclass


@dataclass
class AvatarWatch:
    chat_id: int
    user_id: int
    photo_id: str | None
    generation: int = 0
