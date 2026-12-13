import asyncio
from dataclasses import dataclass
from datetime import date
from io import BytesIO

from PIL import Image, ImageOps

from steward.features.recap.activity import MSK
from steward.helpers.media import fetch_tg_file_bytes
from steward.metrics.catalog import DOWNLOAD_SOURCES


@dataclass
class Print:
    source: str
    day: date
    image: Image.Image


def _square(data):
    with Image.open(BytesIO(data)) as photo:
        if max(photo.size) > 2048:
            return None
        return ImageOps.fit(ImageOps.exif_transpose(photo).convert("RGB"), (480, 480))


async def load_prints(bot, entries, stories):
    collection = any(s.kind == "downloads" for s in stories)
    source = next((s.fact.value for s in stories if s.kind == "source"), None)
    if not collection and not source:
        return []

    def source_of(item):
        return DOWNLOAD_SOURCES.get(item.source.removesuffix("_inline"), "Другие источники")

    selected = entries[:6] if collection else []
    if source:
        selected += [item for item in entries if source_of(item) == source][:3]

    async def load(item):
        try:
            async with asyncio.timeout(4):
                data = await fetch_tg_file_bytes(bot, item.file_id)
                picture = await asyncio.to_thread(_square, data)
        except Exception:
            return None  # An expired Telegram thumbnail should not interrupt the recap.
        if picture is not None:
            return Print(source_of(item), item.created_at.astimezone(MSK).date(), picture)
        return None

    images = await asyncio.gather(*(load(item) for item in dict.fromkeys(selected)))
    return [picture for picture in images if picture is not None]
