"""Ordered feature declarations. Runtime, settings and developer tools share this catalog."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    target: str  # module.Class relative to steward.features
    key: str  # persistent settings key for a primary feature
    category: str | None = None
    menu_order: int = 0
    shares: str | None = None
    always_on: bool = False
    http: str | None = None
    web: tuple[str, ...] = ()
    # Presentation is independent of the historical category stored in ChatSettings.
    section: str = ""
    title: str = ""
    default: bool = False
    automatic: bool = False
    confirm: str = ""
    options: tuple[str, ...] = ()
    introduced: str = ""


SECTIONS = {
    "ai": "ИИ и общение",
    "media": "Голос и медиа",
    "tools": "Инструменты",
    "plans": "Организация",
    "money": "Финансы",
    "stats": "Статистика",
    "fun": "Развлечения",
    "people": "Участники",
    "manage": "Управление чатом",
    "system": "Служебные команды",
}


MONITORS = (
    Entry("alias.AliasFeature", "alias"),
    Entry("miniapp.MiniAppFeature", "miniapp", always_on=True),
    Entry("chat_collect.ChatCollectFeature", "chatcollect", always_on=True),
    Entry("curse_metric.CurseMetricFeature", "cursemetric", shares="curse"),
    Entry("silence.SilenceFeature", "silence", "moderation", 2,
          section="manage", title="Режим тишины"),
    Entry("silence.SilenceEnforcerFeature", "silenceenforcer", shares="silence"),
    Entry("ban.BanFeature", "ban", "moderation", 1,
          section="manage", title="Блокировка участников"),
    Entry("ban.BanEnforcerFeature", "banenforcer", shares="ban"),
    Entry("news.NewsFeature", "news", "ai", 8,
          section="ai", title="Новости беседы в личке", automatic=True),
    Entry("admin_stats.AdminStatsFeature", "adminstats"),
    Entry("ai_related.AiRelatedFeature", "airelated", "ai", 3,
          section="ai", title="Продолжение диалога с ИИ", automatic=True),
    Entry("reaction_counter.ReactionCounterFeature", "reactioncounter", always_on=True),
    Entry("user_memory.UserMemoryFeature", "usermemory", always_on=True),
    Entry("highcast_cleanup.HighcastCleanupFeature", "highcastcleanup", always_on=True),
)

COMMANDS = (
    Entry("settings.SettingsFeature", "settings", always_on=True, http="steward.features.settings.http", web=("pages/SettingsPage.jsx",)),
    Entry("admin.AdminFeature", "admin", always_on=True),
    Entry("ai_model.AiModelFeature", "aimodel", always_on=True),
    Entry("lang.LangFeature", "lang", "chat_meta", 13,
          section="system", title="Язык ответов для пользователей"),
    Entry("army.ArmyFeature", "army", "trackers", 2, http="steward.features.army.http", web=("pages/ArmyPage.jsx",),
          section="plans", title="Служба в армии"),
    Entry("ava_watch.AvaWatchFeature", "avawatch", "trackers", 1,
          section="people", title="Истории об аватарках", introduced="2026-12-04", automatic=True, options=("watch",)),
    Entry("ava_watch.StoriesTestFeature", "storiestest", shares="avawatch"),
    Entry("bills.BillsFeature", "bills", "trackers", 3, http="steward.features.bills.http", web=("bills", "pages/BillsPage.jsx"),
          section="money", title="Общие расходы", options=("bills", "details", "quiet")),
    Entry("birthday.BirthdayFeature", "birthday", "trackers", 4, http="steward.features.birthday.http", web=("pages/BirthdaysPage.jsx",),
          section="plans", title="Дни рождения", automatic=True, options=("dates",)),
    Entry("db.DbFeature", "db", always_on=True),
    Entry("feature_request.FeatureRequestFeature", "featurerequest", "trackers", 12, http="steward.features.feature_request.http", web=("pages/FeaturesPage.jsx",),
          section="plans", title="Предложения для бота", options=("fr",)),
    Entry("me.MeFeature", "me", "trackers", 8, http="steward.features.me.http", web=("pages/ProfilePage.jsx",),
          section="people", title="Мой профиль"),
    Entry("stands.StandsFeature", "stands", "trackers", 10,
          section="people", title="Стенды"),
    Entry("reward.RewardFeature", "reward", "trackers", 9,
          section="people", title="Достижения"),
    Entry("todo.TodoFeature", "todo", "trackers", 5, http="steward.features.todo.http", web=("pages/TodoPage.jsx",),
          section="plans", title="Задачи и события"),
    Entry("incident.IncidentFeature", "incident", "trackers", 6, http="steward.features.incident.http", web=("pages/IncidentsPage.jsx",),
          section="plans", title="Инциденты"),
    Entry("curse.CurseFeature", "curse", "stats", 3,
          section="stats", title="Счётчик матов", automatic=True, options=("chart", "words", "ignore", "punishment", "percent")),
    Entry("id.IdFeature", "id", "chat_meta", 1,
          section="tools", title="ID пользователя", default=True),
    Entry("pretty_time.PrettyTimeFeature", "prettytime", "chat_meta", 4,
          section="fun", title="Красивое время", automatic=True, options=("schedule",)),
    Entry("message_info.MessageInfoFeature", "messageinfo", "chat_meta", 2,
          section="tools", title="Данные сообщения"),
    Entry("gif.GifFeature", "gif", "chat_meta", 14,
          section="media", title="GIF из сообщения", introduced="2026-12-26", default=True),
    Entry("screenshot.ScreenshotFeature", "screenshot", "chat_meta", 3,
          section="media", title="Снимок сообщения", introduced="2026-11-28", default=True),
    Entry("newtext.NewTextFeature", "newtext", "chat_meta", 12,
          section="tools", title="Текст с картинки", default=True),
    Entry("news_video.NewsVideoFeature", "newsvideo"),
    Entry("announce.AnnounceFeature", "dmall", "chat_meta", 15,
          section="people", title="Рассылка в личку", default=True),
    Entry("subscribe.SubscribeFeature", "subscribe", "trackers", 11,
          section="plans", title="Подписки", automatic=True, options=("sources",)),
    Entry("translate.TranslateFeature", "translate", "ai", 7, http="steward.features.translate.http", web=("pages/ToolsPage.jsx",),
          section="tools", title="Перевод", default=True),
    Entry("layout.LayoutFeature", "layout", "chat_meta", 11,
          section="tools", title="Раскладка клавиатуры", default=True),
    Entry("tarot.TarotFeature", "tarot", "fun", 2,
          section="fun", title="Таро", default=True),
    Entry("tennis.TennisFeature", "tennis", "fun", 8, http="steward.tennis.http", web=("tennis", "pages/TennisPage.jsx"),
          section="fun", title="Теннис и сквош", default=True),
    Entry("belarus.BelarusFeature", "belarus", "fun", 9, http="steward.belarus.http", web=("belarus",),
          section="fun", title="Угадай Беларусь", introduced="2026-12-07", default=True),
    Entry("pets.PetsFeature", "pets", "fun", 10, http="steward.features.pets.http", web=("pets",),
          section="fun", title="Чистые лапки", introduced="2026-12-15", default=True),
    Entry("exchange_rates.ExchangeRateFeature", "exchangerate", "chat_meta", 7, http="steward.features.exchange_rates.http", web=("pages/ToolsPage.jsx",),
          section="money", title="Курсы валют", default=True),
    Entry("crypto.CryptoFeature", "crypto", "chat_meta", 8, http="steward.features.crypto.http", web=("crypto",),
          section="money", title="Криптовалюты", introduced="2026-12-04", default=True),
    Entry("link.LinkFeature", "link", "chat_meta", 9, http="steward.features.link.http",
          section="tools", title="Короткие ссылки", default=True),
    Entry("tunnel.TunnelFeature", "tunnel", "chat_meta", 10,
          section="manage", title="Туннели между чатами"),
    Entry("remind.RemindFeature", "remind", "trackers", 7, http="steward.features.remind.http", web=("pages/RemindersPage.jsx",),
          section="plans", title="Напоминания"),
    Entry("remind.RemindersFeature", "reminders", shares="remind"),
    Entry("timezone.TimezoneFeature", "timezone", "chat_meta", 5, http="steward.features.timezone.http", web=("pages/ToolsPage.jsx",),
          section="tools", title="Часовые пояса", default=True),
    Entry("holidays.HolidaysFeature", "holidays", "chat_meta", 6,
          section="tools", title="Праздники", default=True),
    Entry("joke.JokeFeature", "joke", "fun", 1,
          section="fun", title="Анекдоты", default=True, automatic=True, options=("interval",)),
    Entry("everyone.EveryoneFeature", "everyone", "fun", 7,
          section="people", title="Упоминание всех"),
    Entry("alice.AliceFeature", "alice", "ai", 6,
          section="ai", title="Алиса"),
    Entry("pasha.PashaFeature", "pasha", "ai", 4,
          section="ai", title="Паша"),
    Entry("diana.DianaFeature", "diana", "ai", 5,
          section="ai", title="Диана · 18+", confirm="Диана (18+) станет доступна всем участникам чата."),
    Entry("broadcast.BroadcastFeature", "broadcast", always_on=True),
    Entry("ai.AIFeature", "ai", "ai", 1, http="steward.features.ai_usage_http", web=("pages/AiUsagePage.jsx",),
          section="ai", title="Помощник"),
    Entry("summarize.SummarizeFeature", "summarize", "ai", 2,
          section="ai", title="Итоги переписки", introduced="2026-12-09"),
    Entry("voice_video.VoiceVideoFeature", "voicevideo", "transcribe", 5,
          section="media", title="Авторасшифровка голосовых и видеоответы", automatic=True),
    Entry("transcribe.TranscribeFeature", "transcribe", "transcribe", 1,
          section="media", title="Расшифровка аудио и видео", default=True, options=("autovideo",)),
    Entry("shazam.ShazamFeature", "shazam", "transcribe", 3,
          section="media", title="Поиск музыки", default=True),
    Entry("tts.TtsTestFeature", "ttstest"),
    Entry("multiply.MultiplyFeature", "multiply", "transcribe", 4,
          section="media", title="Повтор голосового", default=True),
    Entry("fuck.FuckFeature", "fuck", "fun", 3, http="steward.features.fuck.http", web=("fuck",),
          section="fun", title="GIF с участником"),
    Entry("fuck.SexFeature", "sex", "fun", 4,
          section="fun", title="GIF с двумя участниками"),
    Entry("watch.WatchFeature", "watch", "fun", 6, http="steward.features.watch.http", web=("watch",),
          section="fun", title="Часы в закреплённом сообщении", automatic=True),
    Entry("download.DownloadFeature", "download", "downloads", 1,
          section="media", title="Скачивание по ссылке", automatic=True, options=("autovideo",)),
    Entry("google_drive.GoogleDriveFeature", "googledrive", "downloads", 2,
          section="system", title="Google Drive"),
    Entry("stats.StatsFeature", "stats", "stats", 1, http="steward.features.stats.http", web=("pages/StatsPage.jsx",),
          section="stats", title="Статистика чата"),
    Entry("recap.RecapFeature", "recap", "stats", 2,
          section="stats", title="Итоги года", introduced="2026-12-03", automatic=True),
    Entry("react.ReactFeature", "react", "fun", 5,
          section="fun", title="Реакции"),
    Entry("rule.RuleFeature", "rule", "rules", 1, http="steward.features.rules_http", web=("rules",),
          section="manage", title="Правила автоответов", automatic=True, options=("rules",)),
)

FALLBACKS = (
    Entry("rule_answer.RuleAnswerFeature", "ruleanswer", shares="rule"),
)

SETTINGS_ONLY = (
    Entry("transcribe.AutoVideoTranscriptionFeature", "autovideo", "transcribe", 2,
          section="media", title="Авторасшифровка скачанных видео", default=True, automatic=True),
)

APPLICATION = (
    Entry("logs.LogsFeature", "logs", http="steward.features.logs.http"),
    Entry("_special.ai_router.AiRouterHandler", "airouterhandler"),
    Entry("_special.help.HelpFeature", "help"),
)

STAGES = {
    "monitor": MONITORS,
    "command": COMMANDS,
    "fallback": FALLBACKS,
    "setting": SETTINGS_ONLY,
    "application": APPLICATION,
}

ENTRIES = tuple(entry for entries in STAGES.values() for entry in entries)


@dataclass(frozen=True)
class WebGame:
    http: str
    page: str
    description: str
    introduced: str = ""


WEB_GAMES = {
    "crocodile": WebGame("steward.crocodile.http", "crocodile/CrocodilePage.jsx", "Крокодил — покажите слово без звука", introduced="2026-12-26"),
    "alias_game": WebGame("steward.alias_game.http", "alias/AliasPage.jsx", "Алиас — объяснение слов по командам", introduced="2026-12-14"),
    "spy": WebGame("steward.spy.http", "spy/SpyPage.jsx", "Шпион — комнаты по коду, тайные роли и голосование", introduced="2026-12-14"),
    "poker": WebGame("steward.poker.http", "pages/PokerPage.jsx", "Покерные столы, приглашения и статистика игроков"),
    "boardgames": WebGame("steward.boardgames.http", "pages/BoardGamesPage.jsx", "Комнаты шахмат и шашек и приглашения в чат"),
    "durak": WebGame("steward.durak.http", "pages/DurakPage.jsx", "Подкидной и переводной дурак на обезьянки"),
    "blackjack": WebGame("steward.blackjack.http", "pages/BlackjackPage.jsx", "Блэкджек в реальном времени через WebSocket"),
    "mafia": WebGame("steward.mafia.http", "mafia/MafiaPage.jsx", "Мафия — комнаты, тайная раздача ролей и заметки ведущего", introduced="2026-12-14"),
    "casino": WebGame("steward.casino.http", "pages/CasinoPage.jsx", "Игры на манки, бонусы, баланс и достижения"),
}

WEB = {entry.key: entry.web for entry in ENTRIES if entry.web}
WEB.update({key: (game.page,) for key, game in WEB_GAMES.items()})
HTTP_MODULES = tuple(entry.http for entry in ENTRIES if entry.http) + tuple(game.http for game in WEB_GAMES.values())
