from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.bot import Bot
from steward.bot.context import CallbackBotContext
from steward.data.models.chat import Chat
from steward.data.models.user import User
from steward.features.catalog import SECTIONS
from steward.features.registry import ALL_CAPABILITIES, application_handlers
from steward.features.settings import SettingsFeature, service
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, make_context, make_repository
from tests.telegram_markup import visible_text


class Menu:
    def __init__(self, admin=False):
        self.repo = make_repository()
        self.name = "Чат <QA> & друзья_бота"
        self.repo.db.chats.append(Chat(CHAT_ID, self.name))
        self.repo.db.users.append(User(DEFAULT_USER_ID, chat_ids=[CHAT_ID]))
        if admin:
            self.repo.chat_settings_for(CHAT_ID).chat_admins.add(DEFAULT_USER_ID)
        self.handlers = application_handlers(None)
        self.bot = Bot(self.handlers, self.repo, MagicMock())

    def read(self, message):
        self.text = visible_text(message["text"], message["parse_mode"])
        self.buttons = [b for row in message["reply_markup"].inline_keyboard for b in row]
        assert len(self.text) < 4096
        assert all(not b.callback_data or len(b.callback_data.encode()) <= 64 for b in self.buttons)

    async def open(self, command, args=""):
        self.chat = chat = make_context(command, args, repo=self.repo)
        chat.bot.username = "testbot"
        chat.update.effective_chat.type = "supergroup"
        chat.update.effective_chat.title = self.name
        handler = next(h for h in self.handlers if h.command == command)
        assert await handler.chat(chat)
        self.read(chat.message.reply_text.await_args.kwargs)
        self.query = q = MagicMock()
        q.message = chat.message
        q.from_user = chat.message.from_user
        q.edit_message_text = AsyncMock()
        q.answer = AsyncMock()
        chat.update.message = None
        chat.update.callback_query = q
        self.callback = CallbackBotContext(self.repo, chat.bot, chat.client, chat.update, chat.tg_context, chat.metrics, q)

    def button(self, label):
        return next(b for b in self.buttons if label in b.text)

    async def click(self, button):
        self.query.data = (self.button(button) if isinstance(button, str) else button).callback_data
        self.query.edit_message_text.reset_mock()
        for h in self.handlers:
            if h.command in ("settings", "help") and await h.callback(self.callback):
                break
        self.query.edit_message_text.assert_awaited_once()
        self.read(self.query.edit_message_text.await_args.kwargs)


@pytest.mark.parametrize("admin", [False, True])
async def test_functions_button_opens_overview_and_each_category(admin):
    menu = Menu(admin)
    await menu.open("settings")
    assert menu.name in menu.text
    await menu.click("Функции чата")
    assert len(menu.buttons) == len(SECTIONS)
    visited = set()
    for section, label in SECTIONS.items():
        if section == "system":
            continue
        await menu.click(label)
        assert label in menu.text
        for button in list(menu.buttons):
            if not button.callback_data.startswith("settings:card"):
                continue
            key = button.callback_data.split("|")[1]
            visited.add(key)
            await menu.click(button)
            assert service.FEATURES[key].title in menu.text
            assert any(b.text == "Включить" for b in menu.buttons) == admin
            await menu.click("Как пользоваться")
            assert menu.text
            await menu.click("Назад")
            await menu.click("Назад")
        await menu.click("Назад")
    assert visited == {e.key for e in service.FEATURES.values() if e.section != "system"}
    assert not menu.repo.chat_settings_for(CHAT_ID).enabled_capabilities


async def test_joke_settings_and_automatic_actions_share_state():
    menu = Menu(True)
    await menu.open("settings", "joke")
    await menu.click("Включить")
    await menu.click("Анекдот после")
    await menu.click("12 ч")
    assert "12ч" in menu.button("Анекдот после").text
    await menu.click("Назад")
    await menu.click("Автоматические")
    assert "🟢" in menu.button("Анекдоты").text
    await menu.click("Анекдоты")
    await menu.click("Выключить")
    await menu.click("Назад")
    assert "⚪" in menu.button("Анекдоты").text


async def test_help_navigation_pages_and_disabled_settings():
    menu = Menu()
    menu.repo.chat_settings_for(CHAT_ID).enabled_capabilities.update(ALL_CAPABILITIES)
    await menu.open("help")
    assert len(menu.text) < 200
    assert not any("Служебные" in b.text for b in menu.buttons)
    await menu.click("Финансы")
    await menu.click("/bills")
    assert "/bills" in menu.text
    await menu.click("Далее")
    assert "2 из" in menu.text
    await menu.click("Настройки функции")
    assert menu.button("Платёжные реквизиты")
    await menu.click("К справке")
    assert "/bills" in menu.text
    await menu.open("help", "Диана")
    assert "выключена" in menu.text
    await menu.click("Настройки функции")
    assert not any("Включить" in b.text for b in menu.buttons)
    await menu.open("help", "joke")
    assert "/joke now" in menu.text and "/joke 12h" not in menu.text


async def test_telegram_admin_scoped_to_update_and_demotion(monkeypatch):
    monkeypatch.setattr("steward.session.session_registry.sessions", {})
    monkeypatch.setattr("steward.session.session_registry.session_last_activity", {})
    menu = Menu()
    settings = SettingsFeature()
    dispatcher = Bot([settings], menu.repo, MagicMock())
    user = SimpleNamespace(id=DEFAULT_USER_ID)
    admin = SimpleNamespace(user=user, status="creator")
    for is_admin in (True, False):
        ctx = make_context("settings", repo=menu.repo)
        ctx.update.effective_user = user
        ctx.update.effective_chat.title = menu.name
        ctx.bot.get_chat_administrators = AsyncMock(return_value=[admin] if is_admin else [])
        await dispatcher._action(ctx, "chat", None)
        menu.read(ctx.message.reply_text.await_args.kwargs)
        assert any("Управление доступом" in b.text for b in menu.buttons) == is_admin
        assert not menu.repo.is_chat_admin(DEFAULT_USER_ID, CHAT_ID)


async def test_new_releases_are_discovered_once_and_can_open_settings(monkeypatch):
    from datetime import date
    from steward.features._special import help as help_module

    # Keep unrelated releases from pushing the test command out of the three-item preview.
    monkeypatch.setattr(help_module, "ENTRIES", [entry for entry in help_module.ENTRIES if entry.key == "joke"])
    monkeypatch.setattr(help_module, "WEB_GAMES", {"mafia": help_module.WEB_GAMES["mafia"]})

    menu = Menu()
    handler = next(h for h in menu.handlers if h.command == "help")
    monkeypatch.setattr(help_module, "date", type("Calendar", (date,), {
        "today": staticmethod(lambda: date(2026, 12, 15)),
    }))
    await handler.init()
    releases = menu.repo.db.help_releases
    assert releases["joke"] == ""
    assert releases["mafia"] == "2026-12-14"
    del releases["joke"]
    await handler.init()
    assert releases["joke"] == "2026-12-15"
    await menu.open("help")
    assert "Анекдоты" in menu.text
    assert not any("Найти" in b.text for b in menu.buttons)
    await menu.click("Что нового")
    assert "выключено в чате" in menu.text
    await menu.click("Анекдоты")
    await menu.click("Настройки функции")
    assert "/joke" in menu.text
    monkeypatch.setattr(help_module, "date", type("Calendar", (date,), {
        "today": staticmethod(lambda: date(2027, 2, 15)),
    }))
    await handler.init()
    assert releases["joke"] == "2026-12-15"
    await menu.open("help")
    assert not any("Что нового" in b.text for b in menu.buttons)


async def test_protected_activation_and_revoke_on_old_keyboard():
    menu = Menu(True)
    await menu.open("settings", "diana")
    await menu.click("Включить")
    assert not service.enabled(menu.repo, CHAT_ID, "diana")
    await menu.click("Подтверждаю включение")
    assert service.enabled(menu.repo, CHAT_ID, "diana")
    menu.repo.chat_settings_for(CHAT_ID).chat_admins.clear()
    menu.query.data = menu.button("Выключить").callback_data
    await next(h for h in menu.handlers if h.command == "settings").callback(menu.callback)
    menu.query.answer.assert_awaited()
    assert service.enabled(menu.repo, CHAT_ID, "diana")


def test_safe_first_contact_preserves_existing_groups():
    repo = make_repository()
    assert service.initialize_group(repo, CHAT_ID)
    assert service.enabled(repo, CHAT_ID, "layout")
    assert service.enabled(repo, CHAT_ID, "joke")
    assert service.enabled(repo, CHAT_ID, "autovideo")
    summary = next(card for card in service.cards(repo, CHAT_ID, DEFAULT_USER_ID) if card["key"] == "autovideo")
    assert not summary["running"]
    assert not any(service.enabled(repo, CHAT_ID, key) for key in
                   ("ban", "diana", "download", "voicevideo", "avawatch", "googledrive"))
    service.change_feature(repo, CHAT_ID, "joke", False)
    assert not service.initialize_group(repo, CHAT_ID)
    assert not service.enabled(repo, CHAT_ID, "joke")
    repo.chat_settings_for(-1)
    assert not service.initialize_group(repo, -1)
    assert not service.enabled(repo, -1, "layout")


async def test_disabled_background_jobs_keep_prefs_without_sending(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from steward import joke_checker
    from steward.delayed_action.pretty_time import PrettyTimeDelayedAction

    repo = make_repository()
    bot = AsyncMock()
    checker = joke_checker.JokeChecker(repo, bot, MagicMock())
    now = datetime.now(timezone.utc)
    repo.db.last_message_at[CHAT_ID] = now - timedelta(hours=4)
    repo.db.joke_settings[CHAT_ID] = timedelta(hours=1)
    fetch = AsyncMock(return_value=("channel", 123, "Привет"))
    monkeypatch.setattr(joke_checker, "get_joke", fetch)
    await checker._check()
    fetch.assert_not_awaited()
    action = PrettyTimeDelayedAction(chat_id=CHAT_ID)
    await action.execute(SimpleNamespace(repository=repo, bot=bot))
    bot.send_message.assert_not_awaited()
    service.change_feature(repo, CHAT_ID, "joke", True)
    await checker._check()
    bot.send_message.assert_awaited_once_with(CHAT_ID, "Привет")


def test_catalog_metadata_and_no_implicit_sensitive_defaults():
    for entry in service.FEATURES.values():
        assert entry.section in SECTIONS and entry.title
        if entry.default:
            assert entry.section not in ("system", "manage")
            assert not entry.confirm
            assert not entry.automatic or entry.key in {"joke", "autovideo"}


async def test_gif_help_lists_defaults_and_effects():
    menu = Menu()
    menu.repo.chat_settings_for(CHAT_ID).enabled_capabilities.update(ALL_CAPABILITIES)
    await menu.open("help", "gif")
    assert "iMessage" in menu.text
    assert "без эффекта" in menu.text
    assert "/gif rainbow" in menu.text


@pytest.mark.parametrize("admin", [False, True])
async def test_settings_widget_keeps_chat_and_inline_navigation(monkeypatch, admin):
    monkeypatch.setenv("WEB_APP_SHORT_NAME", "testapp")
    menu = Menu(admin)
    await menu.open("settings")
    assert menu.button("Открыть в виджете").url == f"https://t.me/testbot/testapp?startapp=settings_{CHAT_ID}"
    await menu.click("Функции чата")
    await menu.click("Назад")
    assert menu.button("Открыть в виджете").url.endswith(f"settings_{CHAT_ID}")
