import logging
import random
import re

from telegram import ReactionTypeEmoji

from steward.data.models.rule import Rule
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
            if ctx.chat_id not in rule.chats:
                return False
            if not re.search(
                rule.pattern.regex,
                ctx.message.text,
                re.IGNORECASE if rule.pattern.ignore_case_flag == 1 else 0,
            ):
                return False
            # from_users пуст => не от кого; {0} => от всех.
            return ctx.user_id in rule.from_users or 0 in rule.from_users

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
        while idx < len(rule.responses) and lower_bound + rule.responses[idx].probability <= probability_choice:
            lower_bound += rule.responses[idx].probability
            idx += 1
        if idx >= len(rule.responses):
            return False
        response = rule.responses[idx]
        if response.reaction_emoji is not None:
            await ctx.message.set_reaction([ReactionTypeEmoji(emoji=response.reaction_emoji)])
        elif response.text is not None:
            await ctx.message.reply_text(response.text)
        else:
            await ctx.message.reply_copy(response.from_chat_id, response.message_id)
        return True
