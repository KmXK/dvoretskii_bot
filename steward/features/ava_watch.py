import asyncio
import logging

from telegram.error import TelegramError

from steward.avatar_watcher import AvatarWatcher
from steward.framework import CommandInput, Feature, FeatureContext, subcommand
from steward.group_stories import StoryUnavailable

logger = logging.getLogger(__name__)


class GroupStoryCommand(Feature):
    watcher: AvatarWatcher
    excluded_from_ai_router = True

    async def in_supergroup(self, ctx: FeatureContext) -> bool:
        if ctx.message and ctx.message.chat.type == "supergroup":
            return True
        await ctx.reply("Эта команда работает в супергруппе.")
        return False


class AvaWatchFeature(GroupStoryCommand):
    command = "ava_watch"
    settings_label = "Истории об аватарках"
    description = "История группы при смене аватарки участника"

    @subcommand("", description="Формат команды")
    async def usage(self, ctx: FeatureContext, _content: CommandInput):
        await ctx.reply("Используй /ava_watch имя или /ava_watch @username.", markdown=False)

    @subcommand("<name:rest>", chat_admin=True, description="Следить за аватаркой участника")
    async def watch(self, ctx: FeatureContext, _content: CommandInput, name: str):
        if not await self.in_supergroup(ctx):
            return
        user = self.repository.find_user_in_chat(name, ctx.chat_id)
        if not name.startswith("@") and not name.isdecimal():
            matches = [u for u in self.repository.users_in_chat(ctx.chat_id)
                       if (u.first_name or "").casefold() == name.casefold()]
            if user and user not in matches:
                matches.append(user)
            if len(matches) > 1:
                await ctx.reply("В группе несколько участников с таким именем. Укажи @username или числовой ID.")
                return
            user = next(iter(matches), None)
        if user is None:
            await ctx.reply("Не нашёл участника в этой группе. Попробуй его @username или имя из Telegram.")
            return
        try:
            await self.watcher.subscribe(ctx.chat_id, user.id)
        except StoryUnavailable as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        except Exception:
            logger.exception("Could not register avatar watch in %s", ctx.chat_id)
            await ctx.reply("Не удалось включить наблюдение. Проверь доступ бота к группе и повтори команду.")
            return

        ack = await ctx.reply("Ок")
        await asyncio.sleep(2)
        try:
            await ctx.message.delete()
        except TelegramError:
            logger.warning("Cannot delete /ava_watch command in %s", ctx.chat_id, exc_info=True)
            await ctx.reply("Наблюдение включено. Для удаления команды дай боту право удалять сообщения.")
        finally:
            if ack:
                try:
                    await ack.delete()
                except TelegramError:
                    logger.warning("Cannot remove avatar watch acknowledgement in %s", ctx.chat_id, exc_info=True)


class StoriesTestFeature(GroupStoryCommand):
    command = "stories_test"
    description = "Опубликовать тестовую историю группы со своей аватаркой"

    @subcommand("", chat_admin=True, description="Опубликовать тестовую историю")
    async def publish_test(self, ctx: FeatureContext, _content: CommandInput):
        if not await self.in_supergroup(ctx):
            return
        try:
            await self.watcher.test_story(ctx.chat_id, ctx.message.from_user)
        except StoryUnavailable as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        except Exception:
            logger.exception("Test story failed in %s", ctx.chat_id)
            await ctx.reply("Не удалось опубликовать тестовую историю. Проверь подключение и повтори команду.")
            return
        await ctx.reply("Тестовая история опубликована. Открой истории группы.")
