"""Chat capability transitions shared by Telegram callbacks and the Mini App."""
from steward.data.models.chat_settings import ChatSettings
from steward.features.catalog import ENTRIES


def feature_keys(category: str) -> set[str]:
    return {entry.key for entry in ENTRIES if entry.category == category}


def set_enabled(settings: ChatSettings, category: str, enabled: bool, feature: str | None = None):
    keys = feature_keys(category)
    if not keys or (feature is not None and feature not in keys):
        raise ValueError("Неизвестная группа или функция")
    if feature is None:
        if enabled:
            settings.enabled_capabilities.add(category)
        else:
            settings.enabled_capabilities.discard(category)
        settings.disabled_features.difference_update(keys)
        return
    if enabled:
        if category not in settings.enabled_capabilities:
            settings.enabled_capabilities.add(category)
            settings.disabled_features.update(keys)
        settings.disabled_features.discard(feature)
    elif category in settings.enabled_capabilities:
        settings.disabled_features.add(feature)
