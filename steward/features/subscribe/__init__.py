import logging
from datetime import datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo
from typing import Literal

from telegram import ForceReply

from steward.data.models.channel_subscription import ChannelSubscription
from steward.delayed_action.channel_subscription import (
    ChannelSubscriptionDelayedAction,
    get_posts_from_html,
)
from steward.delayed_action.generators.constant_generator import ConstantGenerator
from steward.features.subscribe.add_session import (
    CollectChannelPostStep,
    CollectTimesStep,
    VerifyChannelStep,
)
from steward.framework import (
    CommandInput,
    Feature,
    FeatureContext,
    collection,
    on_message,
    paginated,
    step,
    subcommand,
    tool,
    wizard,
)
from steward.helpers.formats import format_lined_list
from steward.helpers.tg_update_helpers import get_message
from steward.helpers.tiktok import (
    POLL_MINUTES, fetch_profile, find_tiktok_link, resolve_username, tiktok_session,
)


logger = logging.getLogger(__name__)
_TIMEZONE = ZoneInfo("Europe/Minsk")


class SubscribeFeature(Feature):
    command = "subscribe"
    description = "Подписки на Telegram-каналы и авторов TikTok"
    help_examples = [
        "«покажи подписки» → /subscribe",
        "«добавь подписку» → /subscribe add",
        "«удали подписку 3» → /subscribe remove 3",
    ]

    channel_subscriptions = collection("channel_subscriptions")
    delayed_actions = collection("delayed_actions")

    def __init__(self):
        super().__init__()
        self._awaiting_link: dict[tuple[int, int], float] = {}

    @tool
    async def chat_subscriptions(self, ctx, source: Literal["all", "telegram", "tiktok"] = "all"):
        """Публичные имена источников и расписания подписок текущего чата по Минску."""
        return [
            {"source": s.source, "username": s.channel_username or None,
             "schedule": f"каждые {POLL_MINUTES} минут" if s.source == "tiktok"
             else [t.strftime("%H:%M") for t in s.times]}
            for s in self.channel_subscriptions.filter(chat_id=ctx.chat_id)
            if source == "all" or s.source == source
        ]

    @subcommand("", description="Показать подписки и прислать ссылку на TikTok")
    async def list_subscriptions(self, ctx: FeatureContext, _content: CommandInput):
        now = monotonic()
        self._awaiting_link = {
            key: expiry for key, expiry in self._awaiting_link.items() if expiry > now
        }
        self._awaiting_link[ctx.chat_id, ctx.user_id] = now + 300
        prompt = "Пришлите следующим сообщением ссылку на ролик или профиль TikTok."
        if self.channel_subscriptions.filter(chat_id=ctx.chat_id):
            await self.paginate(ctx, "subs", metadata=str(ctx.chat_id))
        else:
            prompt = f"В этом чате пока нет подписок. {prompt}"
        if ctx.chat_id == ctx.user_id:
            prompt += "\nНовости из групп и планы встреч — /news."
        await ctx.message.reply_text(
            prompt, reply_markup=ForceReply(selective=True),
            reply_to_message_id=ctx.message.message_id,
        )

    @on_message
    async def receive_link(self, ctx: FeatureContext):
        if not ctx.message or not ctx.message.from_user:
            return False
        expiry = self._awaiting_link.pop((ctx.chat_id, ctx.user_id), 0)
        if expiry <= monotonic():
            return False
        url = find_tiktok_link(ctx.message.text or ctx.message.caption or "")
        if not url:
            return False
        await self.subscribe_tiktok(ctx, url)
        return True

    @subcommand("<url:str>", description="Подписаться по ссылке на ролик или профиль TikTok")
    async def subscribe_tiktok_command(self, ctx: FeatureContext, _content: CommandInput, url: str):
        await self.subscribe_tiktok(ctx, url)

    async def subscribe_tiktok(self, ctx: FeatureContext, url: str):
        self._awaiting_link.pop((ctx.chat_id, ctx.user_id), None)
        link = find_tiktok_link(url)
        if not link:
            await ctx.reply("Пришлите ссылку на ролик или профиль TikTok.", markdown=False)
            return
        try:
            async with tiktok_session() as session:
                username = await resolve_username(session, link)
                profile = await fetch_profile(session, username)
        except Exception:
            logger.warning("Could not read TikTok subscription profile", exc_info=True)
            await ctx.reply(
                "Не удалось открыть профиль TikTok. Проверьте ссылку и доступность "
                "профиля, затем попробуйте /subscribe ещё раз.",
                markdown=False,
            )
            return

        existing = self.channel_subscriptions.find_by(
            source="tiktok", chat_id=ctx.chat_id, channel_id=profile.author_id
        )
        if existing:
            if existing.channel_username != profile.username:
                existing.channel_username = profile.username
                await self.channel_subscriptions.save()
            await ctx.reply(
                f"Этот чат уже подписан на TikTok @{profile.username} (ID {existing.id}).",
                markdown=False,
            )
            return

        sub = self.channel_subscriptions.add(ChannelSubscription(
            channel_id=profile.author_id, channel_username=profile.username,
            source="tiktok", chat_id=ctx.chat_id, times=[],
            last_post_id=max(profile.videos, default=0),
        ))
        period = timedelta(minutes=POLL_MINUTES)
        self.delayed_actions.add(ChannelSubscriptionDelayedAction(
            subscription_id=sub.id,
            generator=ConstantGenerator(start=datetime.now(_TIMEZONE) + period, period=period),
        ))
        await self.channel_subscriptions.save()
        await ctx.reply(
            f"Подписка на TikTok @{profile.username} создана. "
            f"Буду проверять новые ролики каждые {POLL_MINUTES} минут. "
            f"Отписаться — /subscribe remove {sub.id}",
            markdown=False,
        )

    @subcommand("add", description="Добавить подписку (запускает сессию)")
    async def add(self, ctx: FeatureContext, _content: CommandInput):
        self._awaiting_link.pop((ctx.chat_id, ctx.user_id), None)
        await self.start_wizard("subscribe:add", ctx)

    @subcommand("remove <id:int>", description="Удалить подписку по ID")
    async def remove(self, ctx: FeatureContext, _content: CommandInput, id: int):
        self._awaiting_link.pop((ctx.chat_id, ctx.user_id), None)
        chat_id = ctx.chat_id
        subscription = self.channel_subscriptions.find_by(id=id, chat_id=chat_id)
        if subscription is None:
            await ctx.reply("Подписка с таким ID не найдена в этом чате")
            return

        self.channel_subscriptions.remove(subscription)
        actions_to_remove = [
            action
            for action in self.delayed_actions
            if isinstance(action, ChannelSubscriptionDelayedAction)
            and action.subscription_id == id
        ]
        for action in actions_to_remove:
            self.delayed_actions.remove(action)

        await self.channel_subscriptions.save()

        await ctx.reply(f"Подписка на {subscription.display_name} (ID {id}) удалена", markdown=False)

    @paginated("subs", per_page=15, header="Подписки чата", parse_mode="HTML")
    def subs_page(self, ctx: FeatureContext, metadata: str):
        chat_id = int(metadata)
        if chat_id != ctx.chat_id:
            return [], (lambda batch: "Нет доступа к подпискам другого чата"), None

        items = self.channel_subscriptions.filter(chat_id=chat_id)

        def render(batch):
            def fmt(sub: ChannelSubscription) -> str:
                schedule = (
                    f"каждые {POLL_MINUTES} минут"
                    if sub.source == "tiktok"
                    else ", ".join(t.strftime("%H:%M") for t in sub.times)
                )
                return f"{sub.display_name} ({sub.id}) - {schedule}"

            return format_lined_list(
                items=[(sub.id, fmt(sub)) for sub in batch],
                delimiter=". ",
            )

        return items, render

    @wizard(
        "subscribe:add",
        step("channel_info", CollectChannelPostStep()),
        step("channel_verified", VerifyChannelStep()),
        step("times", CollectTimesStep()),
    )
    async def on_add_done(
        self, ctx: FeatureContext, channel_info, channel_verified=None, times=None, **state
    ):
        message = get_message(ctx.update)
        if not state.get("channel_confirmed", False):
            await message.chat.send_message("Подписка отменена")
            return

        chat_id = message.chat_id
        channel_id = channel_info["channel_id"]
        channel_username = channel_info["channel_username"]

        if not times:
            await message.chat.send_message(
                "Необходимо указать хотя бы одно время отправки постов"
            )
            return

        existing = self.channel_subscriptions.find_by(
            source="telegram", channel_id=channel_id, chat_id=chat_id
        )
        if existing is not None:
            await message.chat.send_message(
                "Подписка на этот канал в этом чате уже существует"
            )
            return

        posts = await get_posts_from_html(channel_username)
        last_post_id = max(post["id"] for post in posts) if posts else 0

        subscription = self.channel_subscriptions.add(
            ChannelSubscription(
                id=0,
                channel_id=channel_id,
                channel_username=channel_username,
                chat_id=chat_id,
                times=times,
                last_post_id=last_post_id,
            )
        )

        now = datetime.now(_TIMEZONE)
        for t in times:
            today = now.date()
            start = datetime.combine(today, t).replace(tzinfo=_TIMEZONE)
            if start <= now:
                start = start + timedelta(days=1)

            self.delayed_actions.add(
                ChannelSubscriptionDelayedAction(
                    subscription_id=subscription.id,
                    generator=ConstantGenerator(
                        start=start,
                        period=timedelta(days=1),
                    ),
                )
            )

        await self.channel_subscriptions.save()

        channel_display = channel_info.get(
            "channel_username", f"ID {channel_info['channel_id']}"
        )
        await message.chat.send_message(
            f"Подписка на канал @{channel_display} успешно создана! "
            f"ID подписки: {subscription.id}\n"
            f"Посты будут отправляться в "
            f"{', '.join([t.strftime('%H:%M') for t in times])}"
        )
