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


MONITORS = (
    Entry("alias.AliasFeature", "alias"),
    Entry("miniapp.MiniAppFeature", "miniapp", always_on=True),
    Entry("chat_collect.ChatCollectFeature", "chatcollect", always_on=True),
    Entry("curse_metric.CurseMetricFeature", "cursemetric", shares="curse"),
    Entry("silence.SilenceFeature", "silence", "moderation", 2),
    Entry("silence.SilenceEnforcerFeature", "silenceenforcer", shares="silence"),
    Entry("ban.BanFeature", "ban", "moderation", 1),
    Entry("ban.BanEnforcerFeature", "banenforcer", shares="ban"),
    Entry("admin_stats.AdminStatsFeature", "adminstats"),
    Entry("ai_related.AiRelatedFeature", "airelated", "ai", 3),
    Entry("reaction_counter.ReactionCounterFeature", "reactioncounter", always_on=True),
    Entry("user_memory.UserMemoryFeature", "usermemory", always_on=True),
    Entry("highcast_cleanup.HighcastCleanupFeature", "highcastcleanup", always_on=True),
)

COMMANDS = (
    Entry("settings.SettingsFeature", "settings", always_on=True, http="steward.features.settings.http", web=("pages/SettingsPage.jsx",)),
    Entry("admin.AdminFeature", "admin", always_on=True),
    Entry("ai_model.AiModelFeature", "aimodel", always_on=True),
    Entry("lang.LangFeature", "lang", "chat_meta", 13),
    Entry("army.ArmyFeature", "army", "trackers", 2, http="steward.features.army.http", web=("pages/ArmyPage.jsx",)),
    Entry("ava_watch.AvaWatchFeature", "avawatch", "trackers", 1),
    Entry("ava_watch.StoriesTestFeature", "storiestest", shares="avawatch"),
    Entry("bills.BillsFeature", "bills", "trackers", 3, http="steward.features.bills.http", web=("bills", "pages/BillsPage.jsx")),
    Entry("birthday.BirthdayFeature", "birthday", "trackers", 4, http="steward.features.birthday.http", web=("pages/BirthdaysPage.jsx",)),
    Entry("db.DbFeature", "db", always_on=True),
    Entry("feature_request.FeatureRequestFeature", "featurerequest", "trackers", 12, http="steward.features.feature_request.http", web=("pages/FeaturesPage.jsx",)),
    Entry("me.MeFeature", "me", "trackers", 8, http="steward.features.me.http", web=("pages/ProfilePage.jsx",)),
    Entry("stands.StandsFeature", "stands", "trackers", 10),
    Entry("reward.RewardFeature", "reward", "trackers", 9),
    Entry("todo.TodoFeature", "todo", "trackers", 5, http="steward.features.todo.http", web=("pages/TodoPage.jsx",)),
    Entry("incident.IncidentFeature", "incident", "trackers", 6, http="steward.features.incident.http", web=("pages/IncidentsPage.jsx",)),
    Entry("curse.CurseFeature", "curse", "stats", 3),
    Entry("id.IdFeature", "id", "chat_meta", 1),
    Entry("pretty_time.PrettyTimeFeature", "prettytime", "chat_meta", 4),
    Entry("message_info.MessageInfoFeature", "messageinfo", "chat_meta", 2),
    Entry("screenshot.ScreenshotFeature", "screenshot", "chat_meta", 3),
    Entry("newtext.NewTextFeature", "newtext", "chat_meta", 12),
    Entry("news_video.NewsVideoFeature", "newsvideo"),
    Entry("subscribe.SubscribeFeature", "subscribe", "trackers", 11),
    Entry("translate.TranslateFeature", "translate", "ai", 6, http="steward.features.translate.http", web=("pages/ToolsPage.jsx",)),
    Entry("layout.LayoutFeature", "layout", "chat_meta", 11),
    Entry("tarot.TarotFeature", "tarot", "fun", 2),
    Entry("tennis.TennisFeature", "tennis", "fun", 8, http="steward.tennis.http", web=("tennis", "pages/TennisPage.jsx")),
    Entry("pets.PetsFeature", "pets", "fun", 10, http="steward.features.pets.http", web=("pets",)),
    Entry("belarus.BelarusFeature", "belarus", "fun", 9, http="steward.belarus.http", web=("belarus",)),
    Entry("exchange_rates.ExchangeRateFeature", "exchangerate", "chat_meta", 7, http="steward.features.exchange_rates.http", web=("pages/ToolsPage.jsx",)),
    Entry("crypto.CryptoFeature", "crypto", "chat_meta", 8, http="steward.features.crypto.http", web=("crypto",)),
    Entry("link.LinkFeature", "link", "chat_meta", 9, http="steward.features.link.http"),
    Entry("tunnel.TunnelFeature", "tunnel", "chat_meta", 10),
    Entry("remind.RemindFeature", "remind", "trackers", 7, http="steward.features.remind.http", web=("pages/RemindersPage.jsx",)),
    Entry("remind.RemindersFeature", "reminders", shares="remind"),
    Entry("timezone.TimezoneFeature", "timezone", "chat_meta", 5, http="steward.features.timezone.http", web=("pages/ToolsPage.jsx",)),
    Entry("holidays.HolidaysFeature", "holidays", "chat_meta", 6),
    Entry("joke.JokeFeature", "joke", "fun", 1),
    Entry("everyone.EveryoneFeature", "everyone", "fun", 7),
    Entry("pasha.PashaFeature", "pasha", "ai", 4),
    Entry("diana.DianaFeature", "diana", "ai", 5),
    Entry("broadcast.BroadcastFeature", "broadcast", always_on=True),
    Entry("ai.AIFeature", "ai", "ai", 1),
    Entry("summarize.SummarizeFeature", "summarize", "ai", 2),
    Entry("voice_video.VoiceVideoFeature", "voicevideo", "transcribe", 5),
    Entry("transcribe.TranscribeFeature", "transcribe", "transcribe", 1),
    Entry("shazam.ShazamFeature", "shazam", "transcribe", 3),
    Entry("tts.TtsTestFeature", "ttstest"),
    Entry("multiply.MultiplyFeature", "multiply", "transcribe", 4),
    Entry("fuck.FuckFeature", "fuck", "fun", 3, http="steward.features.fuck.http", web=("fuck",)),
    Entry("fuck.SexFeature", "sex", "fun", 4),
    Entry("watch.WatchFeature", "watch", "fun", 6, http="steward.features.watch.http", web=("watch",)),
    Entry("download.DownloadFeature", "download", "downloads", 1),
    Entry("google_drive.GoogleDriveFeature", "googledrive", "downloads", 2),
    Entry("stats.StatsFeature", "stats", "stats", 1, http="steward.features.stats.http", web=("pages/StatsPage.jsx",)),
    Entry("recap.RecapFeature", "recap", "stats", 2),
    Entry("react.ReactFeature", "react", "fun", 5),
    Entry("rule.RuleFeature", "rule", "rules", 1),
)

FALLBACKS = (
    Entry("rule_answer.RuleAnswerFeature", "ruleanswer", shares="rule"),
)

SETTINGS_ONLY = (
    Entry("transcribe.AutoVideoTranscriptionFeature", "autovideo", "transcribe", 2),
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


WEB_GAMES = {
    "alias_game": WebGame("steward.alias_game.http", "alias/AliasPage.jsx", "Алиас — объяснение слов по командам"),
    "spy": WebGame("steward.spy.http", "spy/SpyPage.jsx", "Шпион — комнаты по коду, тайные роли и голосование"),
    "poker": WebGame("steward.poker.http", "pages/PokerPage.jsx", "Покерные столы, приглашения и статистика игроков"),
    "boardgames": WebGame("steward.boardgames.http", "pages/BoardGamesPage.jsx", "Комнаты шахмат и шашек и приглашения в чат"),
    "blackjack": WebGame("steward.blackjack.http", "pages/BlackjackPage.jsx", "Блэкджек в реальном времени через WebSocket"),
    "mafia": WebGame("steward.mafia.http", "mafia/MafiaPage.jsx", "Мафия — комнаты, тайная раздача ролей и заметки ведущего"),
    "casino": WebGame("steward.casino.http", "pages/CasinoPage.jsx", "Игры на манки, бонусы, баланс и достижения"),
}

WEB = {entry.key: entry.web for entry in ENTRIES if entry.web}
WEB.update({key: (game.page,) for key, game in WEB_GAMES.items()})
HTTP_MODULES = tuple(entry.http for entry in ENTRIES if entry.http) + tuple(game.http for game in WEB_GAMES.values())
