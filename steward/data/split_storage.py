"""Store the repository's logical database in two crash-recoverable JSON files."""

import asyncio
import json
import os
from pathlib import Path
from threading import Lock

from steward.data.repository import JsonEncoder, Storage


SYSTEM_FIELDS = {
    "ai_messages", "bill_diff_snapshots", "data_offsets", "holiday_caches",
    "joke_last_channel", "joke_sent_post_ids", "last_joke_sent_at",
    "last_message_at", "saved_links", "tunnel_messages",
}
SYSTEM_ACTIONS = {
    "delayed_action/channel_subscription",
    "delayed_action/curse_interest",
    "delayed_action/curse_interest_forecast",
    "delayed_action/curse_punishment_digest",
    "delayed_action/holiday_fetch",
    "delayed_action/recap_notice",
}


def database_directory() -> Path:
    if directory := os.environ.get("BOT_DATABASE_DIR"):
        return Path(directory)
    compose_directory = Path("data/database")
    return compose_directory if compose_directory.is_dir() else Path(".")


def split_database(data: dict) -> tuple[dict, dict]:
    primary = {key: value for key, value in data.items() if key not in SYSTEM_FIELDS}
    system = {key: data[key] for key in SYSTEM_FIELDS}
    primary["storage_format"] = 1

    primary["delayed_actions"] = []
    system["delayed_actions"] = []
    for index, action in enumerate(data["delayed_actions"]):
        if action.get("__class_mark__") in SYSTEM_ACTIONS:
            system["delayed_actions"].append({"index": index, "action": action})
        else:
            primary["delayed_actions"].append(action)

    primary["chat_settings"] = []
    cards_by_chat = {}
    for chat in data["chat_settings"]:
        settings = chat.copy()
        cards = settings.pop("crypto_cards", {})
        if cards:
            cards_by_chat[str(settings["chat_id"])] = cards
        primary["chat_settings"].append(settings)
    system["crypto_cards"] = cards_by_chat

    primary["channel_subscriptions"] = []
    cursors = {}
    for subscription in data["channel_subscriptions"]:
        settings = subscription.copy()
        cursors[str(settings["id"])] = settings.pop("last_post_id")
        primary["channel_subscriptions"].append(settings)
    system["subscription_last_post_ids"] = cursors
    return primary, system


def join_database(primary: dict, system: dict) -> dict:
    data = primary.copy()
    del data["storage_format"]
    for key in SYSTEM_FIELDS:
        data[key] = system[key]

    actions = list(data["delayed_actions"])
    for entry in system["delayed_actions"]:
        actions.insert(entry["index"], entry["action"])
    data["delayed_actions"] = actions

    # Earlier split files can still carry card references inside chat_settings.
    if "crypto_cards" in system:
        cards_by_chat = system["crypto_cards"]
        data["chat_settings"] = [
            {**chat, "crypto_cards": cards_by_chat.get(str(chat["chat_id"]), {})}
            for chat in data["chat_settings"]
        ]

    cursors = system["subscription_last_post_ids"]
    data["channel_subscriptions"] = [
        {**subscription, "last_post_id": cursors[str(subscription["id"])]}
        for subscription in data["channel_subscriptions"]
    ]
    return data


def _write_synced(path: Path, content: bytes):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())


class SplitJsonStorage(Storage):
    def __init__(self, directory: Path, legacy: Path | None = None):
        self.directory = directory
        self.primary = directory / "db.json"
        self.system = directory / "db2.json"
        self.legacy = legacy
        self.pending_primary = directory / "db.json.pending"
        self.pending_system = directory / "db2.json.pending"
        self.temp = directory / "db.json.tmp"
        self._contents: dict[Path, bytes] = {}
        self._lock = Lock()

    @property
    def path(self) -> str:
        # The repository's v13 migration also backs up the source it just read.
        return str(self.primary if self.primary.exists() or not self.legacy else self.legacy)

    def _sync_directory(self):
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _recover(self):
        # Publishing pending_primary commits both staged files. Finish the
        # system rename durably before removing this last recovery marker.
        if self.pending_primary.exists():
            self._contents.clear()
            if self.pending_system.exists():
                self.pending_system.replace(self.system)
                self._sync_directory()
            self.pending_primary.replace(self.primary)
            self._sync_directory()
        else:
            # A crash before the commit marker leaves only disposable staging files.
            self.pending_system.unlink(missing_ok=True)
            self.temp.unlink(missing_ok=True)

    async def export_files(self) -> dict[str, bytes]:
        return await asyncio.to_thread(self._export_files)

    def _export_files(self) -> dict[str, bytes]:
        with self._lock:
            self._recover()
            return {path.name: path.read_bytes() for path in (self.primary, self.system)}

    async def read_dict(self):
        return await asyncio.to_thread(self._read)

    def _read(self):
        with self._lock:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._recover()
            self._contents.clear()
            if self.primary.exists():
                content = self.primary.read_bytes()
                self._contents[self.primary] = content
            elif self.legacy and self.legacy.is_file():
                content = self.legacy.read_bytes()
            else:
                content = b""
            primary = json.loads(content) if content.strip() else {}
            if "storage_format" not in primary:
                if self.system.exists():
                    raise ValueError("db2.json exists without its split db.json")
                return primary
            if primary["storage_format"] != 1:
                raise ValueError("Unsupported db.json storage_format")
            content = self.system.read_bytes()
            self._contents[self.system] = content
            return join_database(primary, json.loads(content))

    async def write_dict(self, data):
        await asyncio.to_thread(self._write, data)

    def _write(self, data):
        with self._lock:
            self._recover()
            primary, system = split_database(data)
            changed = {}
            for path, part in ((self.primary, primary), (self.system, system)):
                encoded = json.dumps(
                    part, sort_keys=True, indent=4, ensure_ascii=False, cls=JsonEncoder,
                ).encode("utf-8")
                if encoded != self._contents.get(path):
                    changed[path] = encoded

            if len(changed) == 2:
                _write_synced(self.pending_system, changed[self.system])
                _write_synced(self.temp, changed[self.primary])
                self._sync_directory()
                self.temp.replace(self.pending_primary)
                self._sync_directory()
                self._recover()
            elif changed:
                path, content = next(iter(changed.items()))
                _write_synced(self.temp, content)
                self.temp.replace(path)
                self._contents.pop(path, None)
                self._sync_directory()
            self._contents.update(changed)
