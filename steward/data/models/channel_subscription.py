from dataclasses import dataclass
from datetime import time


@dataclass
class ChannelSubscription:
    channel_id: int
    channel_username: str
    chat_id: int  # Куда отправлять сообщения
    times: list[time]  # Время отправки постов
    last_post_id: int  # ID последнего отправленного поста
    id: int = 0  # Будет установлен при создании
    source: str = "telegram"

    @property
    def display_name(self) -> str:
        if self.source == "tiktok":
            return f"TikTok @{self.channel_username}"
        return f"@{self.channel_username}" if self.channel_username else f"ID {self.channel_id}"
