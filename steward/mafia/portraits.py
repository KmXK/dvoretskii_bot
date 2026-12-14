"""Small private portrait collections in the bot's persistent data volume."""
import asyncio
import base64
import io
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageOps

from .roles import ART, LIMIT
from .room import RoomError, check, clean


def portrait(value):
    check(isinstance(value, str) and len(value) <= 700_000, "Слишком большой портрет.")
    try:
        raw = base64.b64decode(value, validate=True)
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as img:
            check(max(img.size) <= 1200, "Слишком большой портрет.")
            cropped = ImageOps.fit(img.convert("RGB"), (360, 540))
            output = io.BytesIO()
            cropped.save(output, "WEBP", quality=86, exif=b"", icc_profile=b"")
            return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode()
    except RoomError:
        raise
    except (ValueError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise RoomError("Не удалось прочитать портрет.") from exc


class Collections:
    def __init__(self, path=Path("data/mafia")):
        self.path = path
        self.lock = asyncio.Lock()

    def read(self, uid):
        path = self.path / f"{uid}.json"
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return {}

    def write(self, uid, name, image):
        cards = self.read(uid)
        if image:
            cards[name] = image
            check(len(cards) <= len(ART) + LIMIT, "Удалите один из старых портретов.")
        else:
            cards.pop(name, None)
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.path / f"{uid}.json"
        with NamedTemporaryFile(dir=self.path, mode="w", delete=False) as tmp:
            json.dump(cards, tmp)
        Path(tmp.name).replace(path)
        return cards

    async def update(self, uid, body):
        name = clean(body.get("name"), 32)
        check(name and "image" in body)
        image = None if body["image"] is None else await asyncio.to_thread(portrait, body["image"])
        async with self.lock:
            return await asyncio.to_thread(self.write, uid, name, image)
