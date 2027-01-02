import logging
import re
from os import environ

from steward.features.translate.service import request_translation
from steward.framework import CommandInput, Feature, FeatureContext, on_message, subcommand
from steward.helpers.command_validation import validate_arguments
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.tg_update_helpers import local_reply, message_text

logger = logging.getLogger(__name__)


_LANG = r"[a-zA-Z]{2,3}"
_LANG_PAIR = rf"((?P<from_lang>{_LANG}) )?(?P<to_lang>{_LANG})"
_LANG_REGEX = (
    rf"((?P<from_lang>{_LANG}) (?={_LANG}(\s|$)))?"
    rf"(?P<to_lang>{_LANG})"
)
_COMMAND_RE = re.compile(_LANG_REGEX + r"(\s+(?P<text>.+))?", re.DOTALL)
_BRACKET_RE = re.compile(r"\[" + _LANG_PAIR + r"\]( (?P<text>.+))?")


class TranslateFeature(Feature):
    command = "translate"
    description = "Перевод текста"
    help_examples = [
        "«переведи на английский привет мир» → /translate en привет мир",
        "«переведи с немецкого на русский Guten Tag» → /translate de ru Guten Tag",
        "«переведи на японский доброе утро» → /translate ja доброе утро",
    ]

    @subcommand(_COMMAND_RE, description="[<из>] <в> [<текст>]")
    async def translate_cmd(self, ctx: FeatureContext, content: CommandInput, **kw):
        await self._dispatch(ctx, kw, content.reply.full_text if content.reply else "")

    @on_message
    async def bracket_form(self, ctx: FeatureContext) -> bool:
        if ctx.message is None or not ctx.message.text:
            return False
        parsed = validate_arguments(ctx.message.text, _BRACKET_RE)
        if not parsed:
            return False
        reply = local_reply(ctx.message)
        await self._dispatch(ctx, parsed, message_text(reply) if reply else "")
        return True

    async def _dispatch(self, ctx: FeatureContext, parsed: dict, reply_text: str):
        text = parsed.get("text") or reply_text
        if not text:
            await ctx.reply(
                "Нужно указать текст для перевода или ответить на сообщение, "
                "которое надо перевести."
            )
            return

        from_lang = (parsed.get("from_lang") or "").lower() or None
        lang = parsed["to_lang"].lower()

        check_limit(self, 20, Duration.MINUTE, name=str(ctx.user_id))

        data = await request_translation(text, from_lang, lang, environ.get("TRANSLATE_KEY_SECRET"))
        if (
            "message" in data
            and "unsupported target_language_code" in data["message"]
        ):
            await ctx.reply(f"Язык {lang} не поддерживается для перевода", markdown=False)
            return
        translated = data["translations"][0]["text"]
        await ctx.reply(translated, markdown=False)
