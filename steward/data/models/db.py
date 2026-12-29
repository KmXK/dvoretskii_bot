import logging
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Sized

from dacite import Config, from_dict

from steward.data.models.ai_message import AiMessage
from steward.data.models.saved_links import SavedLinks
from steward.delayed_action.base import DelayedAction
from steward.delayed_action.reminder import CompletedReminder
# Import delayed action modules so their @class_mark decorators register at startup
import steward.delayed_action.bill_payment_reminder  # noqa: F401
import steward.delayed_action.bill_suggestion_lifecycle  # noqa: F401
import steward.delayed_action.bill_draft_expire  # noqa: F401
import steward.delayed_action.bill_incomplete_nudge  # noqa: F401
import steward.delayed_action.curse_punishment_digest  # noqa: F401
from steward.helpers.class_mark import try_get_class_by_mark
import steward.delayed_action.holiday_fetch  # noqa: F401
import steward.delayed_action.assistant  # noqa: F401
import steward.delayed_action.recap  # noqa: F401

from .army import Army
from .avatar_watch import AvatarWatch
from .banned_user import BannedUser
from .bill import Bill, DetailsInfo, Payment
from .bill_v2 import (
    BillActivityEvent,
    BillDiffSnapshot,
    BillDraftEdit,
    BillItemSuggestion,
    BillNotificationPrefs,
    BillPaymentV2,
    BillPerson,
    BillV2,
    ChatNickname,
)
from .belarus import BelarusDay, BelarusHistory, BelarusMatch
from .birthday import Birthday
from .channel_subscription import ChannelSubscription
from .chat import Chat
from .chat_tunnel import ChatTunnel, TunnelMessage
from .command_alias import CommandAlias
from .curse import (
    CurseParticipant,
    CursePunishment,
    CursePunishmentDay,
    CursePunishmentDebt,
    CurseStreak,
)
from .download_preview import DownloadPreview
from .feature_request import FeatureRequest
from .fuck_asset import FuckAsset
from .holiday_cache import HolidayCache
from .incident import Incident
from .pets import PetHome
from .paired_device import PairedDevice
from .chat_settings import ChatSettings
from .reward import Reward
from .role import Role, UserRole
from .rule import Rule
from .tennis import TennisMatch, TennisSession
from .todo_item import TodoItem
from .user import User
from .user_fact import UserFact
from .memory import Memory


@dataclass
class Database:
    admin_ids: set[int] = field(default_factory=set)
    ai_provider: str = "gpt"
    ai_openrouter_models: list[str] = field(default_factory=list)
    ai_messages: dict[str, AiMessage] = field(default_factory=dict)
    guest_mode_initialized_for: int | None = None
    army: list[Army] = field(default_factory=list)
    chats: list[Chat] = field(default_factory=list)
    curse_participants: list[CurseParticipant] = field(default_factory=list)
    curse_punishments: list[CursePunishment] = field(default_factory=list)
    curse_punishment_debts: list[CursePunishmentDebt] = field(default_factory=list)
    curse_punishment_days: list[CursePunishmentDay] = field(default_factory=list)
    curse_streaks: list[CurseStreak] = field(default_factory=list)
    curse_debts_backfilled: bool = False
    curse_words: set[str] = field(default_factory=set)
    curse_ignore_words: set[str] = field(default_factory=set)
    silenced_chats: dict[int, datetime] = field(default_factory=dict)
    rules: list[Rule] = field(default_factory=list)
    feature_requests: list[FeatureRequest] = field(default_factory=list)
    delayed_actions: list[DelayedAction] = field(default_factory=list)
    completed_reminders: list[CompletedReminder] = field(default_factory=list)
    download_previews: list[DownloadPreview] = field(default_factory=list)
    saved_links: SavedLinks = field(default_factory=SavedLinks)
    data_offsets: dict[str, float] = field(default_factory=dict)
    channel_subscriptions: list[ChannelSubscription] = field(default_factory=list)
    bills: list[Bill] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    details_infos: list[DetailsInfo] = field(default_factory=list)
    bill_persons: list[BillPerson] = field(default_factory=list)
    bills_v2: list[BillV2] = field(default_factory=list)
    bill_payments_v2: list[BillPaymentV2] = field(default_factory=list)
    bill_notification_prefs: list[BillNotificationPrefs] = field(default_factory=list)
    bill_diff_snapshots: list[BillDiffSnapshot] = field(default_factory=list)
    bill_activity: list[BillActivityEvent] = field(default_factory=list)
    bill_item_suggestions: list[BillItemSuggestion] = field(default_factory=list)
    bill_draft_edits: list[BillDraftEdit] = field(default_factory=list)
    chat_nicknames: list[ChatNickname] = field(default_factory=list)
    users: list[User] = field(default_factory=list)
    rewards: list[Reward] = field(default_factory=list)
    todo_items: list[TodoItem] = field(default_factory=list)
    avatar_watches: list[AvatarWatch] = field(default_factory=list)
    banned_users: list[BannedUser] = field(default_factory=list)
    birthdays: list[Birthday] = field(default_factory=list)
    memories: list[Memory] = field(default_factory=list)
    next_memory_id: int = 1
    next_schedule_id: int = 1
    history_indexes: dict[str, str] = field(default_factory=dict)
    user_facts: list[UserFact] = field(default_factory=list)
    fuck_assets: list[FuckAsset] = field(default_factory=list)
    pet_homes: dict[str, PetHome] = field(default_factory=dict)
    belarus_matches: dict[str, BelarusMatch] = field(default_factory=dict)
    belarus_days: dict[str, BelarusDay] = field(default_factory=dict)
    belarus_history: BelarusHistory | None = None
    tennis_sessions: list[TennisSession] = field(default_factory=list)
    incidents: list[Incident] = field(default_factory=list)
    user_languages: dict[str, str] = field(default_factory=dict)
    holiday_caches: list[HolidayCache] = field(default_factory=list)
    last_message_at: dict[int, datetime] = field(default_factory=dict)
    last_joke_sent_at: dict[int, datetime] = field(default_factory=dict)
    joke_settings: dict[int, timedelta] = field(default_factory=dict)
    joke_sent_post_ids: dict[int, list[str]] = field(default_factory=dict)
    joke_last_channel: dict[int, str] = field(default_factory=dict)
    diana_allowed_chats: set[int] = field(default_factory=set)
    roles: list[Role] = field(default_factory=list)
    user_roles: list[UserRole] = field(default_factory=list)
    chat_settings: list[ChatSettings] = field(default_factory=list)
    command_aliases: list[CommandAlias] = field(default_factory=list)
    alias_packs: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    chat_tunnels: list[ChatTunnel] = field(default_factory=list)
    tunnel_open_chats: set[int] = field(default_factory=set)
    tunnel_messages: list[TunnelMessage] = field(default_factory=list)
    paired_devices: list[PairedDevice] = field(default_factory=list)

    help_releases: dict[str, str] = field(default_factory=dict)
    version: int = 46


PARSE_CONFIG = Config(
    cast=[
        Enum,
        set,
    ],
    type_hooks={
        datetime: lambda s: (
            datetime.fromisoformat(s)
            if isinstance(s, str)
            else datetime.fromtimestamp(s, tz=timezone.utc)
        ),
        timedelta: lambda s: timedelta(seconds=s),
        time: lambda s: (
            time.fromisoformat(s)
            if isinstance(s, str)
            else time(hour=s // 3600, minute=(s % 3600) // 60, second=s % 60)
        ),
    },
)


def populate_object_with_marked_fields(real_obj: Any, dict_obj: dict[Any, Any]):
    def create_marked_field(field_data: Any):
        def iter_wrap[T: Sized](default: T, add_func: Callable[[T, Any], None]):
            value = default
            for item in field_data:
                x = create_marked_field(item)
                if x is not None:
                    add_func(value, x)
            return value if len(value) > 0 else None

        if isinstance(field_data, list):
            return iter_wrap(list(), lambda l, v: l.append(v))
        elif isinstance(field_data, set):
            return iter_wrap(set(), lambda s, v: s.add(v))

        if not isinstance(field_data, dict):
            return None

        cls = try_get_class_by_mark(field_data)

        if not cls:
            return None

        try:
            value = from_dict(
                data_class=cls,
                data=field_data,
                config=PARSE_CONFIG,
            )

            populate_object_with_marked_fields(
                value,
                field_data,
            )
        except BaseException as e:
            logging.exception(e)
            return None

        return value

    if not is_dataclass(real_obj):
        return {}

    for f in real_obj.__dataclass_fields__.values():
        value = create_marked_field(dict_obj.get(f.name))
        if value is not None:
            setattr(real_obj, f.name, value)


def parse_from_dict(data: dict[str, Any]) -> Database:
    db = from_dict(
        data_class=Database,
        data=data,
        config=PARSE_CONFIG,
    )

    populate_object_with_marked_fields(db, data)
    return db


def serialize_to_dict(db: Database) -> dict[str, Any]:
    return asdict(db)
