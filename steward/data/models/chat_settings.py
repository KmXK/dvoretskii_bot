from dataclasses import dataclass, field


@dataclass(frozen=True)
class CryptoPreferences:
    symbol: str = "BTC"
    period: str = "1d"
    style: str = "line"
    comparisons: list[str] = field(default_factory=list)
    date_from: str = ""
    date_to: str = ""
    quote: str = "USDT"


@dataclass
class ChatSettings:
    chat_id: int
    enabled_capabilities: set[str] = field(default_factory=set)
    disabled_features: set[str] = field(default_factory=set)
    chat_admins: set[int] = field(default_factory=set)
    onboarded: bool = False
    curse_daily_chart_enabled: bool = False
    # Message ID to opaque Mini App reference (w = widget, p = photo).
    crypto_cards: dict[str, str] = field(default_factory=dict)
    crypto: CryptoPreferences = field(default_factory=CryptoPreferences)
    news_subscribers: set[int] = field(default_factory=set)
    # Legacy subscriptions stored a single prompt, or only membership for the default.
    news_prompts: dict[str, str | dict[str, str]] = field(default_factory=dict)

    def video_downloads_enabled(self) -> bool:
        return (
            ("downloads" in self.enabled_capabilities and "download" not in self.disabled_features)
            or ("trackers" in self.enabled_capabilities and "subscribe" not in self.disabled_features)
        )

    def news_for(self, user_id: int) -> dict[str, str]:
        if user_id not in self.news_subscribers:
            return {}
        value = self.news_prompts.get(str(user_id), "")
        return {"base": value} if isinstance(value, str) else value.copy()

    def set_news(self, user_id: int, subscriptions: dict[str, str]):
        if not subscriptions:
            self.unsubscribe_news(user_id)
            return
        self.news_subscribers.add(user_id)
        self.news_prompts[str(user_id)] = subscriptions

    def unsubscribe_news(self, user_id: int):
        self.news_subscribers.discard(user_id)
        self.news_prompts.pop(str(user_id), None)
