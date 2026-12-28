import logging
import random

import regex
from telegram import ReactionTypeEmoji
from telegram.error import TelegramError

from steward.data.models.rule import Rule
from steward.features.rule_media import send_media
from steward.framework import Feature, FeatureContext, collection, on_message
from steward.helpers.ai_address import BUTLER_ADDRESS

logger = logging.getLogger(__name__)


class RuleAnswerFeature(Feature):
    """Проверяет оставшиеся сообщения на совпадение с правилами чата."""

    rules = collection("rules")

    @on_message
    async def answer(self, ctx: FeatureContext) -> bool:
        if ctx.message is None or not isinstance(ctx.message.text, str):
            return False
        if BUTLER_ADDRESS.match(ctx.message.text):
            return False
        rules_list = list(self.rules)

        def matches(rule: Rule) -> bool:
            # Правило срабатывает только в чатах из своего скоупа.
            if ctx.chat_id not in rule.chats or ctx.chat_id in rule.paused_chats:
                return False
            if ctx.user_id not in rule.from_users and 0 not in rule.from_users:
                return False
            try:
                return bool(
                    regex.search(
                        rule.pattern.regex,
                        ctx.message.text,
                        regex.IGNORECASE if rule.pattern.ignore_case_flag else 0,
                        timeout=0.02,
                    )
                )
            except (regex.error, TimeoutError, OverflowError):
                logger.warning("Skipped invalid or slow rule %s", rule.id)
                return False

        available = [r for r in rules_list if matches(r)]
        if not available:
            return False
        rule = random.choice(available)
        probability_sum = sum(r.probability for r in rule.responses)
        probability_choice = random.randint(0, 999)
        if probability_choice >= probability_sum:
            return False

        lower_bound = 0
        idx = 0
        while (
            idx < len(rule.responses) and lower_bound + rule.responses[idx].probability <= probability_choice
        ):
            lower_bound += rule.responses[idx].probability
            idx += 1
        if idx >= len(rule.responses):
            return False
        response = rule.responses[idx]
        try:
            if response.reaction_emoji is not None:
                await ctx.message.set_reaction([ReactionTypeEmoji(emoji=response.reaction_emoji)])
            elif response.text is not None:
                await ctx.message.reply_text(response.text)
            elif response.file_id:
                await send_media(ctx.bot, ctx.chat_id, response, ctx.message.message_id)
            else:
                await ctx.message.reply_copy(response.from_chat_id, response.message_id)
        except TelegramError:
            logger.warning("Cannot send response for rule %s", rule.id, exc_info=True)
            return False
        return True
