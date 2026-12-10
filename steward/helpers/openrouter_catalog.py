from os import environ

import httpx
from async_lru import alru_cache


class CatalogUnavailable(Exception):
    pass


@alru_cache(maxsize=1, ttl=300)
async def text_models() -> dict[str, str]:
    try:
        async with httpx.AsyncClient(proxy=environ.get("DOWNLOAD_PROXY") or None, timeout=12) as client:
            response = await client.get(
                "https://openrouter.ai/api/v1/models",
                params={"input_modalities": "text", "output_modalities": "text"},
            )
            response.raise_for_status()
            rows = response.json()["data"]
            if not isinstance(rows, list):
                raise ValueError("Expected a list of OpenRouter models")
            return {
                row["id"]: row["name"]
                for row in rows
                if "endpoints" not in row or "/api/v1/chat/completions" in row["endpoints"]
            }
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        raise CatalogUnavailable("Каталог OpenRouter сейчас недоступен. Попробуйте ещё раз.") from error
