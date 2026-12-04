from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from math import isfinite

from steward.data.models.feature_request import FeatureRequest, FeatureRequestStatus
from steward.delayed_action.recap import MSK
from steward.metrics.base import ContextMetrics

ACTION_FORMS = {
    "chat": ("сообщение", "сообщения", "сообщений"),
    "reaction": ("реакция", "реакции", "реакций"),
    "callback": ("нажатие на кнопку", "нажатия на кнопки", "нажатий на кнопки"),
    "message_edited": ("правка", "правки", "правок"),
}
SOURCES = {
    "reels": "Instagram", "instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube",
    "music": "Яндекс Музыка", "yandex_music": "Яндекс Музыка", "threads": "Threads",
    "pinterest": "Pinterest", "instagram.com": "Instagram", "music.yandex": "Яндекс Музыка",
    "pinterest.com": "Pinterest", "pin.it": "Pinterest", "threads.net": "Threads",
    "threads.com": "Threads", "youtube.com": "YouTube", "youtu.be": "YouTube",
}


@dataclass
class Ideas:
    days: Counter[date] = field(default_factory=Counter)
    votes: int = 0
    statuses: Counter[FeatureRequestStatus] = field(default_factory=Counter)

    @classmethod
    def from_requests(cls, requests: list[FeatureRequest], user_id: int, chat_id: int | None, now: datetime):
        result = cls()
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        end = now.timestamp()
        for item in requests:
            if item.author_id != user_id or (chat_id is not None and item.chat_id != chat_id):
                continue
            if item.creation_timestamp is None or not start <= item.creation_timestamp <= end:
                continue
            result.days[datetime.fromtimestamp(item.creation_timestamp, MSK).date()] += 1
            result.statuses[item.status] += 1
            result.votes += len(item.votes - {user_id})
        return result


@dataclass
class Activity:
    actions: Counter[str] = field(default_factory=Counter)
    days: Counter[date] = field(default_factory=Counter)
    downloads: Counter[str] = field(default_factory=Counter)
    download_days: Counter[date] = field(default_factory=Counter)

    def add_sample(self, day: date, labels: dict[str, str], value: float):
        if not isfinite(value) or (count := round(value)) <= 0:
            return
        kind = labels.get("action_type", "")
        if kind in ACTION_FORMS:
            self.actions[kind] += count
            self.days[day] += count
        elif source := labels.get("download_type"):
            self.downloads[SOURCES.get(source.removesuffix("_inline"), "Другие источники")] += count
            self.download_days[day] += count


async def load_activity(metrics: ContextMetrics, user_id: int, chat_id: int | None, now: datetime) -> Activity:
    """Full Moscow calendar days plus the fraction of today at one fixed cutoff."""
    now = now.astimezone(MSK)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight.replace(month=1, day=1)
    selector = f'__name__=~"bot_messages_total|bot_downloads_total",user_id="{user_id}"'
    if chat_id is not None:
        selector += f',chat_id="{chat_id}"'

    def counts(window: str, modifier: str) -> str:
        return f"sum by (action_type, download_type) (increase({{{selector}}}[{window}] {modifier}))"

    result = Activity()
    if midnight > start:
        # VM aligns long range queries to UTC step boundaries. The offset
        # closes each daily bucket at midnight Moscow time.
        utc_shift = timedelta(hours=3)
        series = await metrics.query_range(
            counts("1d", "offset 3h"), (start + timedelta(days=1) + utc_shift).timestamp(),
            (midnight + utc_shift).timestamp(), 86400, strict=True,
        )
        for item in series:
            for stamp, value in item.points:
                day = datetime.fromtimestamp(stamp, MSK).date() - timedelta(days=1)
                result.add_sample(day, item.labels, value)

    cutoff = int(now.timestamp())
    seconds = cutoff - int(midnight.timestamp())
    if seconds:
        for item in await metrics.query(counts(f"{seconds}s", f"@ {cutoff}"), strict=True):
            result.add_sample(now.date(), item.labels, item.value)
    return result


@dataclass(frozen=True)
class PeerRank:
    place: int
    people: int
    category: str
    tied: int = 1


async def load_rank(metrics: ContextMetrics, activity: Activity, user_id: int, chat_id: int | None,
                    people: set[int], now: datetime) -> PeerRank | None:
    if user_id not in people or len(people) < 3 or not (activity.actions or activity.downloads):
        return None
    metric = "bot_downloads_total"
    category = "download"
    filters = ['user_id=~"[1-9][0-9]*"']
    if activity.actions and activity.downloads.total() < max(activity.actions.values()):
        category = max(ACTION_FORMS, key=activity.actions.__getitem__)
        filters.append(f'action_type="{category}"')
        metric = "bot_messages_total"
    if chat_id is not None:
        filters.append(f'chat_id="{chat_id}"')
    cutoff = int(now.timestamp())
    start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    seconds = cutoff - int(start.timestamp())
    if seconds <= 0:
        return None
    query = f"sum by (user_id) (increase({metric}{{{','.join(filters)}}}[{seconds}s] @ {cutoff})) > 0"
    counts = {}
    for item in await metrics.query(query, strict=True):
        uid = item.labels.get("user_id", "")
        if uid.isdecimal() and int(uid) in people and isfinite(item.value) and round(item.value) > 0:
            counts[int(uid)] = round(item.value)
    if user_id not in counts or len(counts) < 3:
        return None
    place = 1 + sum(count > counts[user_id] for count in counts.values())
    tied = sum(count == counts[user_id] for count in counts.values())
    if tied == len(counts):
        return None
    return PeerRank(place, len(counts), category, tied)
