from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class DownloadPreview:
    user_id: int
    chat_id: int | None
    source: str
    file_id: str
    created_at: datetime
