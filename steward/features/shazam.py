import logging
import tempfile
from pathlib import Path

from steward.framework import CommandInput, Feature, FeatureContext, subcommand, text as tg
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.media import fetch_tg_file_to, run_ffmpeg

logger = logging.getLogger(__name__)

_RATE_LIMIT = "SHAZAM_REQUESTS"


def _format_track(track: dict) -> str:
    title = track.get("title") or "?"
    artist = track.get("subtitle") or "?"
    shazam_url = track.get("url", "")

    lines = [tg.join("🎵 ", tg.bold(title), " — ", artist)]

    hub = track.get("hub", {})
    providers = hub.get("providers", [])
    links = []
    for provider in providers:
        caption = provider.get("caption", "")
        actions = provider.get("actions", [])
        uri = next((a.get("uri", "") for a in actions if a.get("uri")), "")
        if uri and caption:
            links.append(tg.link(caption, uri))
    if links:
        lines.append(tg.join(*links, sep=" | "))
    elif shazam_url:
        lines.append(tg.link("Shazam", shazam_url))

    return tg.join(*lines, sep="\n")


def _file_id_from_message(message) -> str | None:
    if audio := message.voice or message.audio or message.video_note:
        return audio.file_id
    if message.document and (message.document.mime_type or "").startswith("audio/"):
        return message.document.file_id
    return None


class ShazamFeature(Feature):
    command = "shazam"
    description = "Распознать песню по аудио"
    help_examples = [
        "/shazam ответом на голосовое или аудио — распознать песню",
    ]

    @subcommand("", description="Напиши команду в подписи к записи или в ответе на неё")
    async def recognize_cmd(self, ctx: FeatureContext, content: CommandInput):
        for part in content.sources:
            if file_id := _file_id_from_message(part.message):
                break
        else:
            await ctx.reply(
                "Ответь этой командой на голосовое или аудиосообщение либо напиши /shazam в подписи к записи.",
                markdown=False,
            )
            return

        check_limit(_RATE_LIMIT, 10, Duration.MINUTE)
        placeholder = await ctx.reply("Слушаю…", markdown=False)
        try:
            track = await self._recognize(ctx, file_id)
            if not track:
                await placeholder.edit_text("Не удалось распознать песню 🤷")
                return
            await placeholder.edit_text(_format_track(track), parse_mode="HTML")
        except Exception as e:
            logger.exception("shazam audio recognition failed: %s", e)
            await placeholder.edit_text("Не удалось распознать песню")

    async def _recognize(self, ctx: FeatureContext, file_id: str) -> dict | None:
        from shazamio import Shazam
        with tempfile.TemporaryDirectory(prefix="shazam_") as tmp_dir:
            raw_path = Path(tmp_dir) / "input"
            mp3_path = Path(tmp_dir) / "audio.mp3"
            await fetch_tg_file_to(ctx.bot, file_id, raw_path)
            await run_ffmpeg("-i", str(raw_path), "-ac", "1", "-ar", "44100", str(mp3_path))
            result = await Shazam().recognize(str(mp3_path))
            return result.get("track")
