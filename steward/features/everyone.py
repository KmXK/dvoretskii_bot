from telegram.constants import MessageLimit

from steward.framework import Feature, FeatureContext, on_message, text as tg_text


_MAX_USERS_PER_REPLY = 25  # Up to 50 mentions, including the letters in "allooo".


def _mention_groups(users):
    letters, tags = [], []
    length = len("\n()")
    for user in users:
        letter = tg_text.mention(user.id, "o")
        tag = (
            f"@{user.username}" if user.username
            else tg_text.mention(user.id, user.first_name or str(user.id))
        )
        # Two mentions per person. Keep complete HTML links in each reply,
        # since the bot's global splitter counts the raw markup as well.
        next_length = length + len(letter) + 1 + len(tag)
        if tags and (len(letters) == _MAX_USERS_PER_REPLY or next_length > MessageLimit.MAX_TEXT_LENGTH):
            yield tg_text.join(*letters), tg_text.join("(", *tags, ")")
            letters, tags = [], []
            length = len("\n()")
        if tags:
            length += 1  # Space between visible tags.
        else:
            letter = tg_text.mention(user.id, "allo")
        length += len(letter) + len(tag)
        letters.append(letter)
        if tags:
            tags.append(" ")
        tags.append(tag)
    if tags:
        yield tg_text.join(*letters), tg_text.join("(", *tags, ")")


class EveryoneFeature(Feature):
    description = "Призвать всех в чате"
    help_examples = [
        "«позови всех» → /everyone",
        "«призови всех на встречу завтра» → /everyone встреча завтра в 18:00",
    ]
    custom_help = "/everyone [текст] - призвать всех в чате"
    custom_prompt = (
        "▶ /everyone [текст] — призвать всех в чате\n"
        "  [текст] — НЕОБЯЗАТЕЛЬНЫЙ. Подставляй его ТОЛЬКО если пользователь явно\n"
        "  передал сообщение для призыва. Если он просто просит позвать/призвать всех\n"
        "  без конкретного текста — верни голую команду /everyone, ничего не дописывай.\n"
        "  Примеры:\n"
        "  - «позови всех» → /everyone\n"
        "  - «собери всех» → /everyone\n"
        "  - «призови всех в чате» → /everyone\n"
        "  - «призови всех на встречу завтра в 18:00» → /everyone встреча завтра в 18:00"
    )

    @on_message
    async def everyone(self, ctx: FeatureContext) -> bool:
        if ctx.message is None or not ctx.message.text:
            return False
        text = ctx.message.text
        extra = ""
        for prefix in ("/everyone", "@everyone"):
            if text.startswith(prefix):
                rest = text[len(prefix):]
                # Команда вида «/everyone@botname» — суффикс-меншн бота сразу за
                # командой (без пробела) не часть текста, отрезаем его.
                if rest.startswith("@"):
                    parts = rest.split(None, 1)
                    rest = parts[1] if len(parts) > 1 else ""
                extra = rest.strip()
                break
        else:
            return False
        users = [
            user
            for user in await ctx.client.get_participants(ctx.message.chat.id)
            if user.id != ctx.user_id and not user.bot
        ]
        for call, tags in _mention_groups(users):
            body = tg_text.join(call, " ", extra, "\n", tags) if extra else tg_text.join(call, "\n", tags)
            if len(body) <= MessageLimit.MAX_TEXT_LENGTH:
                await ctx.reply(body, html=True)
            else:
                # The command text fits by itself but may fill the whole reply.
                await ctx.reply(call, html=True)
                await ctx.reply(extra, markdown=False)
                await ctx.reply(tags, html=True)
            extra = ""
        return True
