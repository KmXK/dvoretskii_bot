import json
import os
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from aiohttp import ClientSession, ClientTimeout
from aiohttp_socks import ProxyConnector
from bs4 import BeautifulSoup


POLL_MINUTES = 15
_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}
_USERNAME = r"[A-Za-z0-9._]{1,24}"
_AUTHOR_PATH = re.compile(rf"/@({_USERNAME})(?:/(?:video|photo)/[0-9]+)?/?")
_SHORT_PATH = re.compile(r"/(?:t/)?[a-zA-Z0-9_-]+/?")
_LINK = re.compile(r"(?<![\w./-])(?:https?://)?(?:(?:www|m|vm|vt)\.)?tiktok\.com/[^\s<>]+", re.I)


@dataclass
class TikTokProfile:
    author_id: int
    username: str
    videos: dict[int, str]


def find_tiktok_link(text: str) -> str | None:
    match = _LINK.search(text)
    if not match:
        return None
    url = match.group().rstrip(".,!?)")
    return url if "://" in url else f"https://{url}"


def tiktok_session() -> ClientSession:
    proxy = os.getenv("DOWNLOAD_PROXY")
    return ClientSession(
        connector=ProxyConnector.from_url(proxy) if proxy else None,
        trust_env=not proxy,
        timeout=ClientTimeout(total=30),
    )


async def resolve_username(session: ClientSession, url: str) -> str:
    for _ in range(5):
        parts = urlsplit(url)
        if parts.scheme not in {"https", "http"} or parts.netloc.lower() not in _HOSTS:
            break
        if match := _AUTHOR_PATH.fullmatch(parts.path):
            return match[1]
        if not _SHORT_PATH.fullmatch(parts.path):
            break
        if parts.hostname not in {"vm.tiktok.com", "vt.tiktok.com"} and not parts.path.startswith("/t/"):
            break
        async with session.get(url, allow_redirects=False) as response:
            if response.status not in {301, 302, 303, 307, 308} or not response.headers.get("Location"):
                break
            url = urljoin(url, response.headers["Location"])
    raise ValueError("Пришлите ссылку на профиль TikTok или на один из роликов автора.")


async def fetch_profile(session: ClientSession, username: str) -> TikTokProfile:
    path = f"/embed/@{username}"
    async with session.get(f"https://www.tiktok.com{path}") as response:
        response.raise_for_status()
        soup = BeautifulSoup(await response.text(), "html.parser")
    script = soup.find("script", id="__FRONTITY_CONNECT_STATE__")
    if script is None:
        raise ValueError("TikTok не вернул публичный профиль.")
    profile = json.loads(script.get_text())["source"]["data"][path]
    user = profile["userInfo"]
    if profile.get("isError") or user.get("privateAccount") or not user.get("id"):
        raise ValueError("Профиль закрыт или недоступен.")
    handle = user["uniqueId"]
    if not re.fullmatch(_USERNAME, handle) or handle.lower() != username.lower():
        raise ValueError("TikTok вернул другой профиль.")
    videos = {
        int(item["id"]): item["playAddr"]
        for item in profile["videoList"]
        if item.get("playAddr") and not item.get("privateItem")
        and item.get("authorUniqueId", handle).lower() == handle.lower()
    }
    return TikTokProfile(int(user["id"]), handle, videos)
