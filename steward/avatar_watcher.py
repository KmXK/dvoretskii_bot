import asyncio
import hashlib
import logging
import secrets
from io import BytesIO

from PIL import Image
from telegram import ChatMember, PhotoSize
from telegram.error import RetryAfter
from telegram.ext import ExtBot

from steward.data.models.avatar_watch import AvatarWatch
from steward.data.repository import Repository
from steward.group_stories import GroupStories, StoryUnavailable
from steward.helpers.avatar_story import avatar_announcement, render_avatar_story
from steward.helpers.avatars import make_letter_avatar
from steward.helpers.media import fetch_tg_file_bytes

logger = logging.getLogger(__name__)
CHECK_INTERVAL = 300


class AvatarWatcher:
    def __init__(self, repository: Repository, bot: ExtBot):
        self.repository = repository
        self.bot = bot
        self.stories = GroupStories()

    async def _photo(self, user_id: int) -> PhotoSize | None:
        result = await self.bot.get_user_profile_photos(user_id, limit=1)
        return max(result.photos[0], key=lambda p: p.width * p.height) if result.photos else None

    async def _member(self, chat_id: int, user_id: int):
        member = await self.bot.get_chat_member(chat_id, user_id)
        if member.status in (ChatMember.LEFT, ChatMember.BANNED):
            return None
        if member.status == ChatMember.RESTRICTED and not member.is_member:
            return None
        return member.user

    async def subscribe(self, chat_id: int, user_id: int):
        if not await self._member(chat_id, user_id):
            raise StoryUnavailable("Этот участник уже вышел из группы.")
        await self.stories.check(chat_id)
        photo = await self._photo(user_id)
        watches = self.repository.db.avatar_watches
        if any(w.chat_id == chat_id and w.user_id == user_id for w in watches):
            return
        watch = AvatarWatch(chat_id, user_id, photo.file_unique_id if photo else None)
        watches.append(watch)
        try:
            await self.repository.save()
        except Exception:
            watches.remove(watch)
            raise

    async def _publish(self, chat_id: int, user_id: int, name: str, photo: PhotoSize | None,
                       random_id: int, *, test: bool = False):
        raw = await fetch_tg_file_bytes(self.bot, photo.file_id) if photo else None

        announcement = avatar_announcement(name)

        def render():
            source = Image.open(BytesIO(raw)) if raw else make_letter_avatar(user_id, name)
            with source as image:
                return render_avatar_story(image, announcement)

        jpeg = await asyncio.to_thread(render)
        caption = ("Тест · " if test else "") + f"🎉 {announcement} 🥳"
        await self.stories.publish(chat_id, jpeg, caption, random_id)

    async def test_story(self, chat_id: int, user):
        await self._publish(chat_id, user.id, user.first_name, await self._photo(user.id),
                            secrets.randbits(63), test=True)

    async def check_watch(self, watch: AvatarWatch):
        from steward.features.ava_watch import AvaWatchFeature

        if not self.repository.is_capability_enabled(watch.chat_id, AvaWatchFeature):
            return
        photo = await self._photo(watch.user_id)
        if not photo or photo.file_unique_id == watch.photo_id:
            return
        user = await self._member(watch.chat_id, watch.user_id)
        if not user:
            self.repository.db.avatar_watches.remove(watch)
        else:
            # Retry a lost response with the same MTProto ID, even after restart.
            change = f"{watch.chat_id}/{watch.user_id}/{watch.generation}/{photo.file_unique_id}"
            random_id = int.from_bytes(hashlib.blake2b(change.encode(), digest_size=8).digest(),
                                       "big", signed=True)
            await self._publish(watch.chat_id, watch.user_id, user.first_name, photo, random_id)
            watch.photo_id = photo.file_unique_id
            watch.generation += 1
        await self.repository.save()

    async def run(self):
        while True:
            for watch in list(self.repository.db.avatar_watches):
                try:
                    await self.check_watch(watch)
                except RetryAfter as exc:
                    wait = exc.retry_after
                    await asyncio.sleep(wait.total_seconds() if hasattr(wait, "total_seconds") else wait)
                except Exception:
                    logger.exception("Avatar check failed for user %s in %s", watch.user_id, watch.chat_id)
            await asyncio.sleep(CHECK_INTERVAL)
