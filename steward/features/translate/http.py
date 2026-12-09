"""HTTP endpoints for translate."""
from os import environ

from aiohttp import web

from steward.features.translate.service import request_translation


async def handle_translate(request: web.Request):
    body = await request.json()
    text = str(body.get("text", "")).strip()
    to_lang = str(body.get("to", "")).strip().lower()
    from_lang = str(body.get("from", "")).strip().lower() or None

    if not text:
        return web.json_response({"error": "text is required"}, status=400)
    if not to_lang:
        return web.json_response({"error": "target language is required"}, status=400)

    translate_key = environ.get("TRANSLATE_KEY_SECRET", "")
    if not translate_key:
        return web.json_response({"error": "translation service not configured"}, status=503)

    data = await request_translation(text, from_lang, to_lang, translate_key)
    if "message" in data and "unsupported" in data.get("message", ""):
        return web.json_response({"error": f"Язык «{to_lang}» не поддерживается"}, status=400)
    try:
        translated = data["translations"][0]["text"]
        detected = data["translations"][0].get("detectedLanguageCode", from_lang)
        return web.json_response({"text": translated, "detectedLanguage": detected})
    except (KeyError, IndexError):
        return web.json_response({"error": "translation failed"}, status=500)


def register_routes(app):
    app.router.add_post("/api/translate", handle_translate)
