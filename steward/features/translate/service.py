"""Call the translation provider used by the bot and Mini App."""
from aiohttp import ClientSession


async def request_translation(text: str, source: str | None, target: str, key: str | None) -> dict:
    async with ClientSession() as session:
        async with session.post(
            "https://translate.api.cloud.yandex.net/translate/v2/translate",
            json={"texts": [text], "targetLanguageCode": target, "sourceLanguageCode": source},
            headers={"Content-Type": "application/json", "Authorization": f"Api-Key {key}"},
        ) as response:
            return await response.json()
