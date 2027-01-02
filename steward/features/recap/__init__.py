import asyncio
from datetime import datetime
from html import escape

from telegram import InputMediaPhoto

from steward.delayed_action.recap import MSK, RecapNotice, recap_is_open
from steward.features.db import DbFeature
from steward.features.recap.gallery import load_prints
from steward.features.recap.render import render_cards
from steward.features.recap.activity import Activity, Ideas, load_activity, load_rank
from steward.features.recap.stories import build_stories
from steward.framework import CommandInput, Feature, FeatureContext, Keyboard, initiator_only, on_callback, on_init, on_message, subcommand
from steward.helpers.download_previews import recent_previews
from steward.helpers.photo_slideshow import try_send_photo_slideshow
from steward.metrics.base import MetricQueryError


CLOSED_MESSAGE = "Следующий /recap откроется 1 декабря в 09:00 МСК."


class RecapFeature(Feature):
    command = "recap"
    description = "Твои итоги года в картинках"
    help_examples = ["«мои итоги года» → /recap"]

    @on_init
    async def schedule_notices(self):
        actions = self.repository.db.delayed_actions
        if not any(isinstance(action, RecapNotice) for action in actions):
            actions.append(RecapNotice.schedule(DbFeature.TARGET_CHAT_ID, datetime.now(MSK)))
            await self.repository.save()

    @on_message
    async def on_recap_word(self, ctx: FeatureContext) -> bool:
        if (ctx.message.text or ctx.message.caption or "").strip().casefold() not in {"рекап", "/рекап"}:
            return False
        await self.show(ctx)
        return True

    @subcommand("", description="Посмотреть личный рекап")
    async def show_command(self, ctx: FeatureContext, _content: CommandInput):
        await self.show(ctx)

    async def show(self, ctx: FeatureContext):
        message = ctx.message
        if message.from_user is None or message.sender_chat or message.from_user.is_bot:
            await ctx.reply("Для личного рекапа отправь команду от своего имени.")
            return
        now = datetime.now(MSK)
        if not recap_is_open(now) and not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply(CLOSED_MESSAGE)
            return
        chat_id = None if message.chat.type == "private" else ctx.chat_id
        scope = "Все твои чаты" if chat_id is None else "В этом чате"
        ideas = Ideas.from_requests(ctx.repository.db.feature_requests, ctx.user_id, chat_id, now)
        metrics_note = ""
        try:
            async with asyncio.timeout(30):
                activity = await load_activity(ctx.metrics, ctx.user_id, chat_id, now)
        except (MetricQueryError, TimeoutError):
            if not ideas.days:
                await ctx.reply("Статистика сейчас недоступна. Попробуй вызвать /recap позже.")
                return
            activity = Activity()
            metrics_note = "\nПока доступны только итоги по предложениям."
        people = {user.id for user in ctx.repository.db.users if not user.is_bot}
        try:
            async with asyncio.timeout(6):
                rank = await load_rank(ctx.metrics, activity, ctx.user_id, chat_id, people, now)
        except (MetricQueryError, TimeoutError):
            rank = None
        stories = build_stories(activity, ideas, rank, group=chat_id is not None, user_id=ctx.user_id)
        if not stories:
            place = "в твоих чатах" if chat_id is None else "в этом чате"
            await ctx.reply(f"За {now.year} год {place} пока нет данных для твоего рекапа.")
            return
        name = message.from_user.first_name or message.from_user.username or "Твои итоги"
        active_days = activity.days.keys() | activity.download_days.keys() | ideas.days.keys()
        month_counts = [0] * 12
        for day in active_days:
            month_counts[day.month - 1] += 1
        entries = recent_previews(ctx.repository.db.download_previews, ctx.user_id, chat_id, now)
        prints = await load_prints(ctx.bot, entries, stories)
        images = await asyncio.to_thread(
            render_cards, stories, user_id=ctx.user_id, name=name, as_of=now.date(), scope=scope,
            chat_title=message.chat.title if chat_id is not None else None, monthly_activity=tuple(month_counts), prints=prints,
        )
        caption = f"{name} · Итоги {now.year} · {scope}\n1 января — {now:%d.%m.%Y}{metrics_note}"
        media = [
            InputMediaPhoto(image, filename=f"recap-{i + 1}.jpg", caption=caption if i == 0 else None)
            for i, image in enumerate(images)
        ]
        keyboard = Keyboard.row(self.cb("recap:share").button("Получить открытку", user_id=ctx.user_id))
        if not await try_send_photo_slideshow(message, media, escape(caption), keyboard=keyboard.to_markup()):
            await message.reply_media_group(media, allow_sending_without_reply=True)

    @on_callback("recap:share", schema="<user_id:int>", access=initiator_only(field="user_id"))
    async def share(self, ctx: FeatureContext, user_id: int):
        if not recap_is_open(datetime.now(MSK)) and not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast(CLOSED_MESSAGE, alert=True)
            return
        message = ctx.callback_query.message
        blocks = message.to_dict().get("rich_message", {}).get("blocks", []) if message else []
        for block in blocks:
            slides = block.get("blocks", [])
            if block.get("type") == "slideshow" and slides and slides[-1].get("photo"):
                sizes = slides[-1]["photo"]
                photo = max(sizes, key=lambda size: size["width"] * size["height"])
                await message.reply_photo(photo["file_id"], protect_content=message.has_protected_content)
                return
        await ctx.toast("Открытка недоступна. Собери новый /recap.", alert=True)
