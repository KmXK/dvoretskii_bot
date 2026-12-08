from datetime import datetime, timedelta, timezone

from telegram import Message

from steward.data.models.download_preview import DownloadPreview

MOSCOW = timezone(timedelta(hours=3))


def thumbnail_id(sent: Message | dict | None) -> str | None:
    data = sent.to_dict() if isinstance(sent, Message) else sent
    if not isinstance(data, dict):
        return None
    for media in ("video", "audio", "animation", "document"):
        thumb = (data.get(media) or {}).get("thumbnail")
        if thumb:
            return thumb["file_id"]
    photos = data.get("photo", [])
    if not photos:
        for block in (data.get("rich_message") or {}).get("blocks", []):
            if block.get("type") == "slideshow":
                photos = next((slide["photo"] for slide in block.get("blocks", []) if slide.get("photo")), [])
                break
    if photos:
        # A Telegram rendition close to the printed dimensions, never the source video.
        return min(photos, key=lambda p: abs(max(p["width"], p["height"]) - 360))["file_id"]
    return None


def remember_preview(records: list[DownloadPreview], preview: DownloadPreview) -> None:
    start = datetime.now(MOSCOW).replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    records[:] = [item for item in records if item.created_at >= start]
    if preview.created_at < start:
        return
    key = (preview.user_id, preview.chat_id)
    same = [item for item in records if (item.user_id, item.chat_id) == key]
    # Concurrent requests can finish out of order. Keep the latest request for each thumbnail.
    latest = {item.file_id: item for item in sorted([*same, preview], key=lambda item: item.created_at)}
    kept = sorted(latest.values(), key=lambda item: item.created_at, reverse=True)[:6]
    records[:] = [item for item in records if (item.user_id, item.chat_id) != key] + kept


def recent_previews(records, user_id, chat_id, now):
    start = now.astimezone(MOSCOW).replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    eligible = (item for item in records if item.user_id == user_id and
                (chat_id is None or item.chat_id == chat_id) and start <= item.created_at <= now)
    seen = set()
    result = []
    for item in sorted(eligible, key=lambda item: item.created_at, reverse=True):
        if item.file_id not in seen:
            result.append(item)
            seen.add(item.file_id)
    return result
