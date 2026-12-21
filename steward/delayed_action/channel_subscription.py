import logging
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from aiohttp import ClientSession, ClientTimeout
from aiohttp_socks import ProxyConnector
from bs4 import BeautifulSoup
from telegram import InputFile
from telegram.error import BadRequest

from steward.delayed_action.base import DelayedAction
from steward.delayed_action.context import DelayedActionContext
from steward.delayed_action.generators.constant_generator import ConstantGenerator
from steward.helpers.class_mark import class_mark
from steward.helpers.tiktok import fetch_profile, tiktok_session

logger = logging.getLogger(__name__)

TELEGRAM_CHANNEL_URL = "https://t.me/s"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


async def get_posts_from_html(channel_username: str) -> list[dict[str, int]]:
    """Получает список постов из HTML страницы Telegram канала с их ID"""
    channel_url = f"{TELEGRAM_CHANNEL_URL}/{channel_username}"
    posts = []

    try:
        connector = None
        proxy_url = os.environ.get("DOWNLOAD_PROXY")
        if proxy_url:
            connector = ProxyConnector.from_url(proxy_url)

        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }

        timeout = ClientTimeout(total=30, connect=10)

        async with ClientSession(
            connector=connector, timeout=timeout, headers=headers
        ) as session:
            async with session.get(channel_url) as response:
                if response.status != 200:
                    logger.warning(f"Failed to fetch HTML: {response.status}")
                    return posts

                content = await response.text()
                soup = BeautifulSoup(content, "html.parser")

                messages = soup.find_all("div", class_="tgme_widget_message")

                for message in messages:
                    data_post = message.get("data-post", "")
                    if not data_post:
                        continue

                    try:
                        parts = data_post.split("/")
                        if len(parts) >= 2:
                            message_id = int(parts[-1])
                            link = f"https://t.me/{data_post}"
                            posts.append({"id": message_id, "link": link})
                    except (ValueError, IndexError):
                        continue

                posts.sort(key=lambda x: x["id"])
    except Exception as e:
        logger.exception(f"Error fetching HTML page: {e}")

    return posts


async def _download_tiktok_mp4(session, url, file) -> bool:
    max_size = 50 * 1024 * 1024
    async with session.get(url, headers={"Referer": "https://www.tiktok.com/"}) as response:
        if response.status in {403, 404, 410}:
            return False
        response.raise_for_status()
        if response.content_length and response.content_length > max_size:
            return False
        async for chunk in response.content.iter_chunked(256 * 1024):
            if file.tell() + len(chunk) > max_size:
                return False
            file.write(chunk)
    size = file.tell()
    file.seek(0)
    return size > 0


@dataclass(kw_only=True)
@class_mark("delayed_action/channel_subscription")
class ChannelSubscriptionDelayedAction(DelayedAction):
    subscription_id: int

    generator: ConstantGenerator

    async def _resolve_channel(self, context: DelayedActionContext, subscription):
        if subscription.channel_username:
            try:
                return await context.client.get_input_entity(
                    subscription.channel_username
                )
            except Exception:
                logger.warning(
                    f"Failed to resolve channel by username @{subscription.channel_username}, "
                    f"falling back to channel_id"
                )
        return subscription.channel_id

    async def _send_tiktok_posts(self, context, subscription):
        from steward.features.download import video_summary

        async with tiktok_session() as session:
            profile = await fetch_profile(session, subscription.channel_username)
            if profile.author_id != subscription.channel_id:
                logger.warning("TikTok username changed owner for subscription %s", subscription.id)
                return
            for video_id in sorted(profile.videos):
                if video_id <= subscription.last_post_id:
                    continue
                permalink = f"https://www.tiktok.com/@{profile.username}/video/{video_id}"
                with NamedTemporaryFile(suffix=".mp4") as file:
                    sent = None
                    ready = await _download_tiktok_mp4(session, profile.videos[video_id], file)
                    if subscription not in context.repository.db.channel_subscriptions:
                        return
                    if ready:
                        try:
                            sent = await context.bot.send_video(
                                chat_id=subscription.chat_id,
                                caption=permalink,
                                supports_streaming=True,
                                video=InputFile(file, filename=f"{video_id}.mp4", read_file_handle=False),
                            )
                        except BadRequest:
                            logger.warning("Telegram rejected TikTok video %s", video_id, exc_info=True)
                            ready = False
                    if not ready:
                        await context.bot.send_message(chat_id=subscription.chat_id, text=permalink)
                    # Record delivery before optional analysis so a timeout cannot repost it.
                    subscription.last_post_id = video_id
                    await context.repository.save()
                    if sent is not None and video_summary.enabled(context.repository, subscription.chat_id):
                        path = Path(file.name)
                        if video_summary.reserve(path):
                            await video_summary.update_video_caption(sent, path, permalink, is_tiktok=True)

    async def execute(self, context: DelayedActionContext):
        try:
            subscription = next(
                (
                    s
                    for s in context.repository.db.channel_subscriptions
                    if s.id == self.subscription_id
                ),
                None,
            )
            if subscription is None:
                logger.error(
                    f"Subscription with id {self.subscription_id} not found in database"
                )
                return

            from steward.features.subscribe import SubscribeFeature
            if not context.repository.is_capability_enabled(subscription.chat_id, SubscribeFeature):
                return
            if subscription.source == "tiktok":
                await self._send_tiktok_posts(context, subscription)
                return

            channel_entity = await self._resolve_channel(context, subscription)

            posts = await get_posts_from_html(subscription.channel_username)

            if not posts:
                logger.warning(
                    f"No posts found in HTML for channel {subscription.channel_username}"
                )
                return

            new_posts = [
                post for post in posts if post["id"] > subscription.last_post_id
            ]

            if not new_posts:
                return

            for post in new_posts:
                try:
                    message = await context.client.get_messages(
                        channel_entity, ids=post["id"]
                    )
                    if message:
                        if message.fwd_from is not None:
                            logger.info(
                                f"Skipping forwarded post {post['id']} in channel "
                                f"{subscription.channel_username}: not the channel's own post"
                            )
                            continue
                        await context.client.forward_messages(
                            subscription.chat_id,
                            message,
                            from_peer=channel_entity,
                        )
                except Exception as e:
                    logger.exception(
                        f"Error forwarding message {post['id']} from channel {subscription.channel_id}: {e}"
                    )

            if new_posts:
                subscription.last_post_id = max(post["id"] for post in new_posts)
                await context.repository.save()

        except IndexError:
            logger.error(
                f"Subscription with id {self.subscription_id} not found in database"
            )
        except Exception as e:
            logger.exception(f"Error executing channel subscription action: {e}")
