"""Кэш url -> file_id скачанных медиа. Общий для чатового и inline-флоу:
ссылка, уже скачанная в чате, отвечает на inline-запрос мгновенно
(и наоборот)."""

from dataclasses import dataclass
from typing import Literal

from telegram import Animation

_CACHE_MAX = 200

MediaKind = Literal["video", "photo", "audio", "animation", "document", "mpeg4_gif"]


@dataclass
class CachedMedia:
    file_id: str
    caption: str | None = None
    kind: MediaKind = "video"
    duration: float | None = None
    thumbnail_id: str | None = None


def cached_animation(
    animation: Animation, caption: str | None, thumbnail_id: str | None, suffix: str,
) -> CachedMedia:
    # Telegram distinguishes cached GIF and MPEG-4 animation file IDs inline.
    is_mp4 = animation.mime_type == "video/mp4" or (not animation.mime_type and suffix == ".mp4")
    kind: MediaKind = "mpeg4_gif" if is_mp4 else "animation"
    return CachedMedia(animation.file_id, caption=caption, kind=kind, thumbnail_id=thumbnail_id)


_cache: dict[str, list[CachedMedia]] = {}


def get(url: str) -> list[CachedMedia] | None:
    return _cache.get(url)


def put(url: str, medias: list[CachedMedia]) -> None:
    if url not in _cache and len(_cache) >= _CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[url] = medias
