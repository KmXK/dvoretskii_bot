"""TikWM fallback for TikTok videos that show a content advisory."""

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from httpx import AsyncClient
from pyrate_limiter import BucketFullException

from steward.features.download.callbacks import REMOTE_MEDIA_FILE_LIMIT
from steward.helpers.limiter import Duration, check_limit

logger = logging.getLogger("download_controller")

_BASE = "https://www.tikwm.com/"
_SOURCE_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vt.tiktok.com", "vm.tiktok.com"}
_MEDIA_DOMAINS = ("tikwm.com", "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com")
_REDIRECTS = {301, 302, 303, 307, 308}
_JSON_LIMIT = 128 * 1024
_ADVISORY = re.compile(
    r"\[TikTok\]\s+(\d+):\s+This post may not be comfortable for some audiences",
    re.IGNORECASE,
)


class TikWMError(RuntimeError):
    pass


def advisory_video_id(url: str, error: Exception) -> str | None:
    parts = urlsplit(url)
    if parts.scheme in {"http", "https"} and parts.netloc.lower() in _SOURCE_HOSTS:
        if match := _ADVISORY.search(str(error)):
            return match[1]
    return None


def _media_url(base: str, value: str) -> str:
    url = urljoin(base, value)
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username is not None or parts.port not in (None, 443)
            or not any(host == domain or host.endswith("." + domain) for domain in _MEDIA_DOMAINS)):
        raise ValueError("unexpected TikWM media host")
    return url


async def _lookup(client: httpx.AsyncClient, url: str, video_id: str) -> dict:
    content = bytearray()
    async with client.stream("POST", _BASE + "api/", data={"url": url, "web": 1, "hd": 1}) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(chunk_size=4096):
            content.extend(chunk)
            if len(content) > _JSON_LIMIT:
                raise ValueError("TikWM response too large")
    result = json.loads(content)
    if not isinstance(result, dict) or result.get("code") != 0:
        raise ValueError("TikWM did not resolve the video")
    data = result.get("data")
    if not isinstance(data, dict) or str(data.get("id")) != video_id or data.get("privateItem") is True:
        raise ValueError("TikWM returned an unexpected video")
    return data


async def _save_mp4(client: httpx.AsyncClient, url: str, target: Path) -> None:
    for _ in range(5):
        async with client.stream("GET", url, headers={"Referer": "https://www.tiktok.com/"}) as response:
            if response.status_code in _REDIRECTS and (location := response.headers.get("location")):
                url = _media_url(url, location)
                continue
            response.raise_for_status()
            if response.status_code != 200 or int(response.headers.get("content-length", "0")) > REMOTE_MEDIA_FILE_LIMIT:
                raise ValueError("invalid TikWM media size or status")
            total = 0
            with target.open("wb") as file:
                async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                    if total == 0 and chunk[4:8] not in {b"ftyp", b"free", b"wide"}:
                        raise ValueError("TikWM did not send an MP4")
                    total += len(chunk)
                    if total > REMOTE_MEDIA_FILE_LIMIT:
                        raise ValueError("TikWM media too large")
                    file.write(chunk)
            if total < 8:
                raise ValueError("empty TikWM video")
            return
    raise ValueError("too many TikWM media redirects")


async def download_tikwm(url: str, video_id: str, directory: Path) -> tuple[dict, str]:
    try:
        allowed = check_limit("tikwm_api", 1, Duration.SECOND)
    except BucketFullException:
        allowed = False
    if not allowed:
        raise TikWMError("Резервный загрузчик TikTok занят. Попробуй ещё раз через секунду.")

    target = directory / "file.mp4"
    completed = False
    try:
        async with asyncio.timeout(90), AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False,
            proxy=os.environ.get("DOWNLOAD_PROXY") or None, headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            data = await _lookup(client, url, video_id)
            seen = set()
            for field in ("hdplay", "play", "wmplay"):
                value = data.get(field)
                if not isinstance(value, str) or not value or value in seen:
                    continue
                seen.add(value)
                try:
                    await _save_mp4(client, _media_url(_BASE, value), target)
                except (httpx.HTTPError, ValueError) as error:
                    logger.debug("TikWM %s failed (%s)", field, type(error).__name__)
                    continue
                completed = True
                duration = data.get("duration")
                info = {"id": video_id, "format_id": f"tikwm_{field}", "width": None, "height": None}
                if type(duration) in (int, float) and 0 < duration <= 86400:
                    info["duration"] = duration
                if isinstance(data.get("title"), str):
                    info["description"] = data["title"]
                return info, str(target)
    except (httpx.HTTPError, OSError, TimeoutError, ValueError) as error:
        logger.warning("TikWM fallback failed (%s)", type(error).__name__)
    finally:
        if not completed:
            target.unlink(missing_ok=True)
    raise TikWMError("TikTok просит войти для просмотра. Резервный загрузчик не смог получить видео.")
