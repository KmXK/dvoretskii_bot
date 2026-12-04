"""Publish stories with a separately authorized group administrator session."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from telethon import TelegramClient, errors, functions, types

logger = logging.getLogger(__name__)


class StoryUnavailable(Exception):
    """An explanation that can be shown to the command sender."""


def session_file() -> Path:
    configured = os.environ.get("STORIES_SESSION_PATH")
    if not configured:
        raise StoryUnavailable("Для историй нужно настроить пользовательскую сессию STORIES_SESSION_PATH.")
    path = Path(configured).resolve()
    bot_path = os.environ.get("TELETHON_SESSION_PATH", ".steward_session")
    bot_file = bot_path if bot_path.endswith(".session") else bot_path + ".session"
    if path.suffix != ".session" or path == Path(bot_file).resolve():
        raise StoryUnavailable("Для историй нужен отдельный файл с расширением .session.")
    return path


def session_client(path: Path) -> TelegramClient:
    from steward.bot.bot import _telethon_proxy

    options = {}
    if proxy := _telethon_proxy():
        options["proxy"] = proxy[0]
        if proxy[1]:
            options["connection"] = proxy[1]
    return TelegramClient(str(path), int(os.environ["TELEGRAM_API_ID"]),
                          os.environ["TELEGRAM_API_HASH"], receive_updates=False, **options)


class GroupStories:
    def __init__(self):
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def destination(self, chat_id: int):
        """Check rights and resolve the private group's access hash on this account."""
        path = session_file()
        if not path.is_file():
            raise StoryUnavailable("Сессия для историй ещё не создана. Выполни вход по инструкции в Readme.")
        async with self.lock:
            client = session_client(path)
            try:
                await client.connect()
                account = await client.get_me()
                if not account or account.bot:
                    raise StoryUnavailable("Для историй нужен вход под аккаунтом администратора группы.")
                try:
                    peer = await client.get_input_entity(chat_id)
                except ValueError:
                    peer = None
                    async for dialog in client.iter_dialogs():
                        if dialog.id == chat_id:
                            peer = dialog.input_entity
                            break
                if not isinstance(peer, types.InputPeerChannel):
                    raise StoryUnavailable("Аккаунт для историй должен быть участником этой супергруппы.")
                slots = await client(functions.stories.CanSendStoryRequest(peer))
                if slots is False or getattr(slots, "count_remains", None) == 0:
                    raise StoryUnavailable("Лимит историй группы исчерпан. Попробуй позже.")
                yield client, peer
            except errors.RPCError as exc:
                code = exc.message
                if code == "BOOSTS_REQUIRED":
                    reason = "Группе не хватает бустов для публикации историй."
                elif isinstance(exc, (errors.ChatAdminRequiredError, errors.ChatWriteForbiddenError,
                                      errors.ChannelPrivateError)):
                    reason = "Проверь, что у аккаунта администратора есть право публиковать истории этой группы."
                elif isinstance(exc, errors.PremiumAccountRequiredError):
                    reason = "Telegram требует Premium у аккаунта, публикующего историю."
                elif isinstance(exc, errors.FloodWaitError):
                    reason = f"Telegram просит повторить через {exc.seconds} с."
                else:
                    reason = f"Telegram отклонил запрос истории ({type(exc).__name__}, {code})."
                raise StoryUnavailable(reason) from exc
            finally:
                await client.disconnect()

    async def check(self, chat_id: int):
        async with self.destination(chat_id):
            pass

    async def publish(self, chat_id: int, jpeg: bytes, caption: str, random_id: int):
        async with self.destination(chat_id) as (client, peer):
            upload = await client.upload_file(jpeg, file_name="avatar.jpg")
            try:
                await client(functions.stories.SendStoryRequest(
                    peer=peer, media=types.InputMediaUploadedPhoto(upload),
                    caption=caption, privacy_rules=[types.InputPrivacyValueAllowAll()],
                    random_id=random_id, period=86400,
                ))
            except errors.RandomIdDuplicateError:
                # The same persisted change was already accepted before a lost response.
                logger.info("Story request %s already accepted in %s", random_id, chat_id)


async def login():
    os.umask(0o077)
    client = session_client(session_file())
    try:
        await client.start()
        account = await client.get_me()
        if not account or account.bot:
            raise SystemExit("Нужен пользовательский аккаунт администратора группы.")
        print("Пользовательская сессия для историй готова.")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(login())
