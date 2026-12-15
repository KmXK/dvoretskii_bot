"""Runtime view of the feature catalog, shared by Telegram, settings and the AI router."""
from importlib import import_module

from steward.features import catalog
from steward.handlers.handler import Handler


def _resolve(entry: catalog.Entry) -> type[Handler]:
    module, _, name = entry.target.rpartition(".")
    return getattr(import_module(f"steward.features.{module}"), name)


_CLASSES = {entry.key: _resolve(entry) for entry in catalog.ENTRIES}
_ENTRIES = {_CLASSES[entry.key]: entry for entry in catalog.ENTRIES}
_PRIMARY = {cls: _CLASSES[entry.shares] if entry.shares else cls for cls, entry in _ENTRIES.items()}

CAPABILITY_LABELS: dict[str, str] = {
    "ai":         "AI-помощник",
    "transcribe": "Транскрибация",
    "rules":      "Правила-ответы",
    "fun":        "Развлечения",
    "trackers":   "Трекеры",
    "chat_meta":  "Утилиты чата",
    "stats":      "Статистика",
    "downloads":  "Скачивание",
    "moderation": "Модерация",
}


CAPABILITIES_GROUPED: dict[str, list[list[type]]] = {}
for category in CAPABILITY_LABELS:
    entries = sorted(
        (entry for entry in catalog.ENTRIES if entry.category == category),
        key=lambda entry: entry.menu_order,
    )
    CAPABILITIES_GROUPED[category] = [
        [_CLASSES[entry.key], *(_CLASSES[e.key] for e in catalog.ENTRIES if e.shares == entry.key)]
        for entry in entries
    ]

CAPABILITIES = {
    cap: {cls for group in groups for cls in group}
    for cap, groups in CAPABILITIES_GROUPED.items()
}
ALL_CAPABILITIES = set(CAPABILITIES)


def all_features() -> list[Handler]:
    return [_CLASSES[e.key]() for e in (*catalog.MONITORS, *catalog.COMMANDS, *catalog.FALLBACKS)]


def application_handlers(log_file: str | None) -> list[Handler]:
    handlers = all_features()
    for entry in catalog.APPLICATION:
        cls = _CLASSES[entry.key]
        if entry.key == "logs":
            if log_file is not None:
                handlers.append(cls(log_file))
        else:
            handlers.append(cls(handlers))
    by_key = {_ENTRIES[type(h)].key: h for h in handlers}
    for key in ("ai", "airelated"):
        by_key[key].agent = by_key["airouterhandler"]
    return handlers


def feature_group_primary(feature_cls: type) -> type:
    return _PRIMARY.get(feature_cls, feature_cls)


def capability_of(feature_cls: type) -> str | None:
    entry = _ENTRIES.get(feature_group_primary(feature_cls))
    return entry.category if entry else None


def feature_slug(feature_cls: type) -> str:
    primary = feature_group_primary(feature_cls)
    if entry := _ENTRIES.get(primary):
        return entry.key
    return getattr(primary, "settings_slug", None) or primary.__name__.removesuffix("Feature").lower()


def features_in_capability(cap: str) -> list[type]:
    return [group[0] for group in CAPABILITIES_GROUPED.get(cap, ())]


def features_in_group(primary: type) -> list[type]:
    owner = feature_group_primary(primary)
    return [owner, *(cls for cls, parent in _PRIMARY.items() if parent is owner and cls is not owner)]


def is_always_on(feature_cls: type) -> bool:
    entry = _ENTRIES.get(feature_cls)
    return bool(entry and entry.always_on)


def feature_class(key: str) -> type[Handler]:
    return _CLASSES[key]
