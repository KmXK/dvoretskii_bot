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
