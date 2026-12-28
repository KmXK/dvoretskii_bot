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
            # Enabling a sibling (e.g. Shazam) must not opt out of video summaries.
            settings.disabled_features.update(keys - {"autovideo"})
        settings.disabled_features.discard(feature)
    elif category in settings.enabled_capabilities or (feature == "autovideo" and settings.video_downloads_enabled()):
        settings.disabled_features.add(feature)


FEATURES = {e.key: e for e in ENTRIES if e.category}


def initialize_group(repo, chat_id: int) -> bool:
    if chat_id >= 0 or any(s.chat_id == chat_id for s in repo.db.chat_settings):
        return False
    settings = repo.chat_settings_for(chat_id)
    for entry in FEATURES.values():
        if entry.default:
            set_enabled(settings, entry.category, True, entry.key)
    settings.onboarded = True
    return True


def enabled(repo, chat_id, key):
    from steward.features.registry import feature_class
    return repo.is_capability_enabled(chat_id, feature_class(key))


def change_feature(repo, chat_id, key, value, *, confirmed=False, global_admin=False):
    entry = FEATURES.get(key)
    if entry is None or type(value) is not bool:
        raise ValueError("Неизвестная функция или состояние")
    if entry.section == "system" and not global_admin:
        raise PermissionError("Только администратор бота")
    if value and entry.confirm and confirmed is not True:
        raise ValueError("Нужно отдельное подтверждение")
    set_enabled(repo.chat_settings_for(chat_id), entry.category, value, key)
    if key == "diana" and chat_id < 0:
        if value:
            repo.db.diana_allowed_chats.add(chat_id)
        else:
            repo.db.diana_allowed_chats.discard(chat_id)


def change_group(repo, chat_id, name, value, *, section=True):
    entries = [e for e in FEATURES.values() if (e.section if section else e.category) == name]
    if not entries or name == "system" or type(value) is not bool:
        raise ValueError("Неизвестная группа или состояние")
    for entry in entries:
        if entry.section == "system" or (entry.confirm and value):
            continue
        change_feature(repo, chat_id, entry.key, value)


def schedule_for(repo, chat_id):
    from steward.delayed_action.pretty_time import PrettyTimeDelayedAction
    return next((a for a in repo.db.delayed_actions if isinstance(a, PrettyTimeDelayedAction)
                 and a.chat_id == chat_id), None)


def change_option(repo, chat_id, key, option, value):
    from datetime import timedelta
    from steward.delayed_action.pretty_time import PrettyTimeDelayedAction

    if key not in FEATURES or option not in FEATURES[key].options:
        raise ValueError("Неизвестная настройка")
    if option == "interval" and type(value) is int and 0 <= value <= 31536000:
        if value:
            repo.db.joke_settings[chat_id] = timedelta(seconds=value)
        else:
            repo.db.joke_settings.pop(chat_id, None)
    elif option == "chart" and type(value) is bool:
        repo.chat_settings_for(chat_id).curse_daily_chart_enabled = value
    elif option == "schedule" and type(value) is bool:
        schedule = schedule_for(repo, chat_id)
        if value and not schedule:
            repo.db.delayed_actions.append(PrettyTimeDelayedAction(chat_id=chat_id))
        elif not value and schedule:
            repo.db.delayed_actions.remove(schedule)
    else:
        raise ValueError("Неверное значение настройки")


def option_info(repo, chat_id, key):
    from steward.helpers.duration import format_timedelta
    db = repo.db
    if key == "interval":
        delta = db.joke_settings.get(chat_id)
        return dict(label="Анекдот после тишины", kind="interval",
                    value=int(delta.total_seconds()) if delta else 0,
                    summary=format_timedelta(delta) if delta else "Выкл")
    if key == "chart":
        return dict(label="Ежедневный график матов", kind="switch",
                    value=repo.chat_settings_for(chat_id).curse_daily_chart_enabled)
    if key == "schedule":
        return dict(label="Публикации по расписанию", kind="switch", value=bool(schedule_for(repo, chat_id)),
                    hint="00:00, 11:11, 12:34, 15:28 и 22:22 по Минску")
    if key == "autovideo":
        return dict(label=FEATURES[key].title, kind="link", value=enabled(repo, chat_id, key))
    if key in ("bills", "fr", "quiet", "details"):
        label = dict(bills="Уведомления о платежах", fr="Уведомления о предложениях",
                     quiet="Тихие часы", details="Платёжные реквизиты")[key]
        return dict(label=label, kind="personal")
    labels = {
        "words": ("Словарь матов", "/curse word_list"),
        "ignore": ("Исключения", "/curse ignore_list"),
        "punishment": ("Наказания", "/curse punishment"),
        "percent": ("Проценты по долгам", "/curse percent"),
        "watch": ("Наблюдение за участниками", "/ava_watch @username"),
        "sources": ("Источники и расписания", "/subscribe"),
        "dates": ("Календарь", "/birthday"),
        "rules": ("Правила", "/rules"),
    }
    label, command = labels[key]
    return dict(label=label, kind="command", command=command)


def option_detail(repo, chat_id, key, user_id):
    from steward.helpers.curse_debt import build_curse_interest_status
    db = repo.db
    info = option_info(repo, chat_id, key)
    lines = [info["command"]]
    if key in ("words", "ignore", "punishment", "percent"):
        lines.append("Общие для всех чатов. Для изменения нужно право curse.manage.")
        if repo.has_permission(user_id, "curse.manage"):
            lines.extend({
                "words": ["/curse word_list add <слова>", "/curse word_list remove <слова>"],
                "ignore": ["/curse ignore_list add <слова>", "/curse ignore_list remove <слова>"],
                "punishment": ["/curse punishment add", "/curse punishment edit <номер>"],
                "percent": ["/curse percent on @username", "/curse percent off @username"],
            }[key])
    if key in ("words", "ignore"):
        lines.append(", ".join(sorted(db.curse_words if key == "words" else db.curse_ignore_words)) or "Пусто")
    if key == "punishment":
        lines.extend(f"#{p.id} · {p.title} × {p.coeff}" for p in db.curse_punishments)
    if key == "percent":
        lines.append(build_curse_interest_status(repo, chat_id))
    if key == "sources":
        for sub in db.channel_subscriptions:
            if sub.chat_id == chat_id:
                times = ", ".join(t.strftime("%H:%M") for t in sub.times)
                lines.append(f"{sub.channel_username} · {times or sub.source}")
    if key == "rules":
        if repo.has_permission(user_id, "rules.manage"):
            lines.extend(f"#{r.id} · {r.pattern.regex}" for r in db.rules if chat_id in r.chats)
        else:
            lines.append("Управление правилами доступно с правом rules.manage.")
    if key == "watch":
        watched = {w.user_id for w in db.avatar_watches if w.chat_id == chat_id}
        lines.extend(u.first_name or u.username or str(u.id) for u in repo.users_in_chat(chat_id) if u.id in watched)
    if key == "dates":
        lines.extend(f"{b.day:02}.{b.month:02} · {b.name}" for b in db.birthdays if b.chat_id == chat_id)
    return "\n".join(lines)


def cards(repo, chat_id, user_id):
    from steward.features.registry import feature_class
    for key, entry in FEATURES.items():
        if entry.section == "system" and not repo.is_admin(user_id):
            continue
        cls = feature_class(key)
        command = "everyone" if key == "everyone" else cls.command
        options = {k: option_info(repo, chat_id, k) for k in entry.options}
        active = enabled(repo, chat_id, key)
        automation = active
        status = ""
        if key in ("prettytime", "joke"):
            opt = next(iter(options.values()))
            automation = active and bool(opt["value"])
            status = opt.get("summary", "")
        if key in ("avawatch", "subscribe", "birthday"):
            collection = {"avawatch": repo.db.avatar_watches, "subscribe": repo.db.channel_subscriptions,
                          "birthday": repo.db.birthdays}[key]
            count = sum(x.chat_id == chat_id for x in collection)
            automation = active and count > 0
            status = f"Записей {count}"
        if key == "news":
            automation = active and any(
                s.news_subscribers and (s.chat_id == chat_id if chat_id < 0 else chat_id in s.news_subscribers)
                for s in repo.db.chat_settings
            )
            status = "Подписки в личке · /news"
        automatic = entry.automatic
        if key == "rule":
            automation = active and any(chat_id in r.chats and chat_id not in r.paused_chats for r in repo.db.rules)
        if key in ("watch", "recap"):
            from steward.delayed_action.recap import RecapNotice
            from steward.delayed_action.watch import WatchDelayedAction
            cls_action = RecapNotice if key == "recap" else WatchDelayedAction
            has_schedule = any(isinstance(a, cls_action) and a.chat_id == chat_id for a in repo.db.delayed_actions)
            automation = active and has_schedule
            if key == "recap":
                automatic = has_schedule
        if key == "autovideo":
            tiktok = enabled(repo, chat_id, "subscribe") and any(
                s.chat_id == chat_id and s.source == "tiktok" for s in repo.db.channel_subscriptions
            )
            automation = active and (enabled(repo, chat_id, "download") or tiktok)
            if active and not automation:
                status = "Требуется скачивание по ссылке или подписка на TikTok"
        if key == "curse":
            status = "График включён" if active and options["chart"]["value"] else "График выключен"
        description = cls.description or {
            "airelated": "Продолжать разговор при ответе на сообщение ИИ",
            "download": "Распознавать ссылки в сообщениях и скачивать медиа",
        }.get(key, "")
        access = "Участники чата"
        if cls.only_for_admin:
            access = "Администратор бота"
        elif cls.only_for_chat_admin:
            access = "Администратор чата"
        elif key == "rule" and not repo.has_permission(user_id, "rules.manage"):
            access = "Требуется право rules.manage"
        yield dict(
            key=key, title=entry.title, section=entry.section, command=command,
            aliases=list(cls.aliases or ()), description=description, active=active,
            automatic=automatic, running=automation, summary=status, options=options,
            confirm=entry.confirm, access=access,
        )


def find_cards(items, query):
    needle = query.strip().lstrip("/").casefold().replace("ё", "е")
    fallback = []
    for item in items:
        names = [item["key"], item["command"] or "", *item["aliases"]]
        if needle and needle in names:
            return [item]
        if needle in " ".join([*names, item["title"], item["description"],
                               *(o["label"] for o in item["options"].values())]).casefold().replace("ё", "е"):
            fallback.append(item)
    return fallback


def usage_pages(handler, repo, chat_id, user_id, description="", *, admin=None):
    """Build short help pages, hiding subcommands unavailable to the reader."""
    from steward.helpers.tg_update_helpers import split_long_message
    from steward.features.registry import feature_slug

    entry = FEATURES.get(feature_slug(type(handler)))
    command = handler.command
    title = entry.title if entry else handler.description
    if command:
        title = f"/{command} · {title}" if title else f"/{command}"
    if admin is None:
        admin = repo.is_chat_admin(user_id, chat_id)
    lines = []
    if description and description != title:
        lines.append(description)
    if handler.custom_help:
        lines.extend(handler.custom_help.splitlines())
    else:
        for sub in handler._subcommands:
            if not sub.description or (sub.admin and not repo.is_admin(user_id)):
                continue
            if sub.chat_admin and not admin:
                continue
            if sub.permission and not repo.has_permission(user_id, sub.permission):
                continue
            if command == "curse" and " " in sub.raw and not repo.has_permission(user_id, "curse.manage"):
                if sub.raw.startswith(("punishment add", "punishment edit", "word_list ", "ignore_list ", "percent ")):
                    continue
            usage = handler._format_usage(sub) if sub.spec else f"/{command}"
            lines.append(f"{usage} — {sub.description}")
    examples = handler.help_examples or []
    if command == "joke" and not admin:
        examples = [s for s in examples if "/joke now" in s]
    if command == "birthday" and not admin:
        examples = [s for s in examples if "/birthday remove" not in s]
    if examples:
        lines[:0] = ["Примеры", *examples[:3], ""]
    pages = []
    for pos in range(0, max(1, len(lines)), 8):
        chunk = "\n".join(lines[pos:pos + 8])
        pages.extend(f"{title}\n\n{part}".strip() for part in split_long_message(chunk, 3100))
    return pages
