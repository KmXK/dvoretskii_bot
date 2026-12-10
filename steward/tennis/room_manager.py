"""WebSocket-комнаты и live-сессии настольного тенниса.

Сессия — single source of truth, лежит в repository.db.tennis_sessions.
Комната — лёгкая обёртка с активными подключениями. При полном disconnect
комната сохраняется, но без подключений; новые WS-клиенты находят сессию
по user_id и переподключаются. TTL: 1 час неактивности → автозакрытие.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta
from os import environ
from time import monotonic
from typing import Callable
from urllib.parse import parse_qsl

from aiohttp import web

from steward.data.models.tennis import TennisMatch, TennisSession
from steward.data.repository import Repository
from steward.metrics.base import MetricsEngine
from steward.tennis.engine import (
    SIDE_A,
    SIDE_B,
    SPORT_TABLE_TENNIS,
    current_point_server,
    is_padel,
    is_party_complete,
    is_valid_party_score,
    next_first_server,
    padel_server_side,
    padel_state,
    party_point_to_side,
    session_wins,
    sport_meta,
)
from steward.tennis.commentator import generate_match_commentary, should_generate_commentary
from steward.tennis.tts import (
    match_announcement_text,
    session_end_announcement_text,
    synthesize,
)

logger = logging.getLogger(__name__)

TTL_SECONDS = 60 * 60                # 1 час неактивности → закрываем
TTL_CHECK_INTERVAL = 60              # пробуждаемся раз в минуту
MATCH_EDIT_WINDOW_SEC = 60 * 60       # 1 час после закрытия — можно ещё редактировать партии
SIDES = (SIDE_A, SIDE_B)


def can_edit_matches(session: TennisSession, *, now: datetime | None = None) -> bool:
    """Открыта ли возможность редактировать/удалять партии сессии.

    Активная сессия → да. Закрытая → да в течение часа после ended_at.
    """
    if session.ended_at is None:
        return True
    cur = now or datetime.now()
    return (cur - session.ended_at).total_seconds() < MATCH_EDIT_WINDOW_SEC


def _iso_utc(dt: datetime | None) -> str | None:
    """Серверные timestamps — naive UTC (Docker UTC). Добавляем Z, чтобы браузер
    не парсил ISO-строку как локальное время (что давало бы офсет в часах)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.isoformat() + "Z"
    return dt.isoformat()


def _validate_telegram_init_data(init_data_raw: str) -> dict | None:
    bot_token = environ.get("TELEGRAM_BOT_TOKEN", "")
    if not init_data_raw or not bot_token:
        return None
    try:
        params = dict(parse_qsl(init_data_raw, keep_blank_values=True))
        received_hash = params.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        computed = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(computed, received_hash):
            return None
        user_str = params.get("user")
        return json.loads(user_str) if user_str else None
    except Exception:
        logger.exception("tennis initData validation error")
        return None


# ── Room (light wrapper over a persisted TennisSession) ───────────────────────

class TennisRoom:
    """Связывает сессию из БД с активными WS-подключениями.

    Все мутации идут через TennisRoom.* — они обновляют сессию, сохраняют БД,
    обновляют last_activity_at и рассылают новое состояние.
    """

    def __init__(self, session: TennisSession, repository: Repository, manager: "TennisRoomManager"):
        self.session = session
        self.repository = repository
        self.manager = manager
        self.connections: dict[int, web.WebSocketResponse] = {}
        self._point_times: list[float] = []
        # Текст последней озвучки/коммента — фронт играет его через speak()
        # вместо стандартной «Партия! Победил X. Счёт 11:7». In-memory, не
        # сохраняется в БД.
        self.last_commentary: str = ""
        self.last_commentary_seq: int = 0  # счётчик для фронта чтобы не повторять

    # ── permissions ──────────────────────────────────────────────────────────

    def can_edit(self, user_id: int) -> bool:
        """Кто может закрыть сессию / делать административные действия."""
        return user_id in (
            self.session.player_a_id,
            self.session.player_b_id,
            self.session.initiator_id,
        )

    def is_player(self, user_id: int) -> bool:
        """Кто может писать/править счёт партий — только участники игры."""
        return user_id in (self.session.player_a_id, self.session.player_b_id)

    # ── state serialization for frontend ─────────────────────────────────────

    def _padel_state(self):
        return padel_state(
            list(self.session.points_log),
            golden_point=self.session.golden_point,
            sets_to_win=max(1, self.session.sets_to_win or 2),
        )

    def to_state(self, viewer_id: int | None = None) -> dict:
        wins_a, wins_b = session_wins(self.session)
        padel = is_padel(self.session.sport)
        if padel:
            st = self._padel_state()
            current_score = [st.sets_a, st.sets_b]
            current_server = padel_server_side(
                list(self.session.points_log),
                self.session.first_server,
                golden_point=self.session.golden_point,
                sets_to_win=max(1, self.session.sets_to_win or 2),
            )
            padel_block = {
                "sets": [st.sets_a, st.sets_b],
                "games": [st.games_a, st.games_b],
                "points": [st.point_label_a, st.point_label_b],
                "in_tiebreak": st.in_tiebreak,
                "completed_sets": [list(s) for s in st.completed_sets],
                "match_complete": st.match_complete,
                "golden_point": self.session.golden_point,
                "sets_to_win": max(1, self.session.sets_to_win or 2),
            }
        else:
            current_score = [self.session.current_score_a, self.session.current_score_b]
            current_server = current_point_server(
                self.session.sport,
                self.session.current_score_a,
                self.session.current_score_b,
                party_first_server=self.session.first_server,
            )
            padel_block = None
        return {
            "id": self.session.id,
            "chat_id": self.session.chat_id,
            "sport": self.session.sport,
            "player_a_id": self.session.player_a_id,
            "player_b_id": self.session.player_b_id,
            "player_a_name": self.manager._spoken_name(self.session.player_a_id, "игрок А"),
            "player_b_name": self.manager._spoken_name(self.session.player_b_id, "игрок Б"),
            "started_at": _iso_utc(self.session.started_at),
            "ended_at": _iso_utc(self.session.ended_at),
            "last_activity_at": _iso_utc(self.session.last_activity_at),
            "is_aggregate_only": self.session.is_aggregate_only,
            "closed_reason": self.session.closed_reason,
            "note": self.session.note,
            "wins": [wins_a, wins_b],
            "first_server": self.session.first_server,
            "serve_streak": self.session.serve_streak,
            # Лайв-счёт текущей (ещё не записанной) партии — для point-by-point
            # ввода (тап = очко) на табло и часах. Для падела current_score —
            # это сеты, а полная раскладка очки/геймы лежит в "padel".
            "current_score": current_score,
            "points_log": list(self.session.points_log),
            "current_server": current_server,
            "padel": padel_block,
            "last_commentary": self.last_commentary,
            "last_commentary_seq": self.last_commentary_seq,
            "matches": [
                {
                    "started_at": _iso_utc(m.started_at),
                    "ended_at": _iso_utc(m.ended_at),
                    "winner": m.winner,
                    "score_a": m.score_a,
                    "score_b": m.score_b,
                }
                for m in self.session.matches
            ],
            "permissions": {
                "can_edit": self.can_edit(viewer_id) if viewer_id is not None else False,
            },
        }

    # ── mutations ────────────────────────────────────────────────────────────

    def _append_completed_party(self, score_a: int, score_b: int) -> TennisMatch:
        """Добавить завершённую партию в сессию и пересчитать подачу.

        Общий код для записи готовым счётом и для финала point-by-point партии.
        Без I/O — вызывающий сам сохраняет/бродкастит/анонсирует.
        """
        now = datetime.now()
        prev_end = self._latest_match_end() or self.session.started_at
        winner = SIDE_A if score_a > score_b else SIDE_B
        match = TennisMatch(
            started_at=prev_end,
            ended_at=now,
            winner=winner,
            score_a=score_a,
            score_b=score_b,
        )
        self.session.matches.append(match)
        # Подачу пересчитываем по правилам спорта (наст. теннис — каждые
        # serve_streak партий; сквош — подаёт победитель предыдущей).
        self.session.first_server = next_first_server(
            self.session.sport,
            self.session.matches,
            initial_server=self.session.initial_server,
            serve_streak=self.session.serve_streak,
        )
        return match

    def _reset_current_party(self) -> None:
        self.session.current_score_a = 0
        self.session.current_score_b = 0
        self.session.points_log = []
        self._point_times.clear()

    async def record_match_with_score(
        self, score_a: int, score_b: int
    ) -> tuple[bool, str, dict]:
        """Записать партию готовым счётом (быстрый финиш без point-by-point)."""
        if self.session.ended_at is not None:
            return False, "Сессия уже закрыта", {}
        if is_padel(self.session.sport):
            return False, "В паделе счёт ведётся только по очкам", {}
        if not is_valid_party_score(score_a, score_b):
            return False, "Невалидный счёт партии (11 + разница ≥2)", {}

        match = self._append_completed_party(score_a, score_b)
        # Готовый счёт перебивает любой незаконченный point-by-point ввод.
        self._reset_current_party()

        info = {"match_completed": True}
        self.session.last_activity_at = datetime.now()
        await self.repository.save()

        # Сразу бродкастим: счёт появляется на табло, стандартная озвучка играет
        self.last_commentary = ""
        await self.broadcast()

        # AI-комментарий — отдельный таск, придёт позже как late-broadcast
        asyncio.create_task(self.manager._announce_match(self.session, match))
        return True, "", info

    def _sync_live_score(self) -> None:
        """Пересчитать current_score_a/b из points_log по правилам спорта.

        Наст. теннис/сквош — сырые очки текущей партии. Падел — счёт по сетам
        (полная раскладка считается в to_state)."""
        if is_padel(self.session.sport):
            st = self._padel_state()
            self.session.current_score_a = st.sets_a
            self.session.current_score_b = st.sets_b
        else:
            a, b = party_point_to_side(self.session.points_log)
            self.session.current_score_a = a
            self.session.current_score_b = b

    async def add_point(
        self, side: str, *, metrics: MetricsEngine | None = None
    ) -> tuple[bool, str, dict]:
        """Начислить одно очко стороне (тап = очко). Когда «партия» добирается до
        конца — она автоматически финализируется как TennisMatch, а лайв-счёт
        обнуляется под следующую.

        Что считать «партией» зависит от спорта: наст. теннис/сквош — гейм до 11;
        падел — целый матч best-of-N сетов (записывается счётом по сетам)."""
        if self.session.ended_at is not None:
            return False, "Сессия уже закрыта", {}
        if side not in (SIDE_A, SIDE_B):
            return False, "Неизвестная сторона", {}

        self.session.points_log.append(side)
        self.session.last_activity_at = datetime.now()

        if is_padel(self.session.sport):
            st = self._padel_state()
            self.session.current_score_a = st.sets_a
            self.session.current_score_b = st.sets_b
            if not st.match_complete:
                await self.repository.save()
                await self.broadcast()
                return True, "", {"match_completed": False}
            match = self._append_completed_party(st.sets_a, st.sets_b)
            self._reset_current_party()
            await self.repository.save()
            self.last_commentary = ""
            await self.broadcast()
            asyncio.create_task(self.manager._announce_match(self.session, match))
            return True, "", {"match_completed": True, "winner": match.winner}

        a, b = party_point_to_side(self.session.points_log)
        self.session.current_score_a = a
        self.session.current_score_b = b

        table_tennis = self.session.sport == SPORT_TABLE_TENNIS
        interval = None
        if table_tennis:
            now = monotonic()
            if self._point_times:
                interval = now - self._point_times[-1]
            self._point_times.append(now)

        match = None
        if is_party_complete(a, b):
            match = self._append_completed_party(a, b)
            self._reset_current_party()
        await self.repository.save()

        if table_tennis and metrics is not None:
            labels = {"chat_id": str(self.session.chat_id)}
            metrics.inc("tennis_points_total", labels)
            if interval is not None:
                metrics.observe("tennis_point_interval_seconds", labels, interval)

        if match is None:
            await self.broadcast()
            return True, "", {"match_completed": False, "current_score": [a, b]}

        self.last_commentary = ""
        await self.broadcast()
        asyncio.create_task(self.manager._announce_match(self.session, match))
        return True, "", {"match_completed": True, "winner": match.winner}

    async def undo_point(self) -> tuple[bool, str]:
        """Откатить последнее очко в текущей (незаконченной) партии.

        Откат уже записанной (финализированной) партии — это undo_last_match.
        """
        if self.session.ended_at is not None:
            return False, "Сессия уже закрыта"
        if not self.session.points_log:
            return False, "В текущей партии нет очков"
        self.session.points_log.pop()
        if self._point_times:
            self._point_times.pop()
        self._sync_live_score()
        self.session.last_activity_at = datetime.now()
        await self.repository.save()
        await self.broadcast()
        return True, ""

    async def reset_current_party(self) -> tuple[bool, str]:
        """Сбросить очки текущей незаконченной партии в 0:0."""
        if self.session.ended_at is not None:
            return False, "Сессия уже закрыта"
        if not self.session.points_log:
            return False, "Нечего сбрасывать"
        self._reset_current_party()
        self.session.last_activity_at = datetime.now()
        await self.repository.save()
        await self.broadcast()
        return True, ""

    async def update_match(
        self, idx: int, score_a: int, score_b: int
    ) -> tuple[bool, str]:
        """Поменять счёт уже записанной партии. Победитель меняется автоматом
        если этого требует новый счёт.
        """
        if is_padel(self.session.sport):
            return False, "Счёт падела не редактируется вручную"
        if not can_edit_matches(self.session):
            return False, "Окно редактирования закрыто (1 час после конца сессии)"
        if idx < 0 or idx >= len(self.session.matches):
            return False, "Неверный индекс партии"
        if not is_valid_party_score(score_a, score_b):
            return False, "Невалидный счёт партии (11 + разница ≥2)"
        m = self.session.matches[idx]
        m.score_a = score_a
        m.score_b = score_b
        m.winner = SIDE_A if score_a > score_b else SIDE_B
        self.session.last_activity_at = datetime.now()
        await self.repository.save()
        return True, ""

    async def undo_last_match(self) -> tuple[bool, str]:
        """Откат последней записанной партии. Возвращает first_server обратно
        если по правилу serve_streak подача переключилась после неё."""
        if self.session.ended_at is not None:
            return False, "Сессия уже закрыта"
        if not self.session.matches:
            return False, "Нечего отменять"
        self.session.matches.pop()
        # Подача — чистый пересчёт из оставшихся партий (см. next_first_server),
        # поэтому откат к любому состоянию, включая пустое, корректен.
        self.session.first_server = next_first_server(
            self.session.sport,
            self.session.matches,
            initial_server=self.session.initial_server,
            serve_streak=self.session.serve_streak,
        )
        self.session.last_activity_at = datetime.now()
        await self.repository.save()
        return True, ""

    async def close(self, reason: str = "manual") -> None:
        if self.session.ended_at is not None:
            return
        now = datetime.now()
        self.session.ended_at = now
        self.session.last_activity_at = now
        self.session.closed_reason = reason
        await self.repository.save()
        asyncio.create_task(self.manager._announce_session_end(self.session, reason))

    def _latest_match_end(self) -> datetime | None:
        latest: datetime | None = None
        for m in self.session.matches:
            ts = m.ended_at or m.started_at
            if latest is None or ts > latest:
                latest = ts
        return latest

    # ── broadcast ────────────────────────────────────────────────────────────

    async def broadcast(self, type_: str = "state", **extra) -> None:
        for uid, ws in list(self.connections.items()):
            payload = {"type": type_, "state": self.to_state(uid), **extra}
            try:
                await ws.send_str(json.dumps(payload, ensure_ascii=False))
            except Exception:
                logger.exception("tennis broadcast failed uid=%s", uid)


# ── RoomManager ──────────────────────────────────────────────────────────────

class TennisRoomManager:
    def __init__(self):
        self.rooms: dict[int, TennisRoom] = {}        # session_id → room
        self._ttl_task: asyncio.Task | None = None
        self._bot = None                              # ExtBot для уведомлений
        self._user_display: Callable[[int], str] | None = None

    def configure_notifications(self, bot, user_display: Callable[[int], str]) -> None:
        """Бот для отправки уведомлений по таймауту + способ отрендерить имя игрока."""
        self._bot = bot
        self._user_display = user_display

    def get_room(self, session_id: int) -> TennisRoom | None:
        return self.rooms.get(session_id)

    def attach(self, session: TennisSession, repository: Repository) -> TennisRoom:
        existing = self.rooms.get(session.id)
        if existing is not None:
            if existing.session is not session:
                existing._point_times.clear()
            existing.session = session  # на случай горячей перезагрузки модели
            return existing
        room = TennisRoom(session, repository, self)
        self.rooms[session.id] = room
        return room

    def detach(self, session_id: int) -> None:
        self.rooms.pop(session_id, None)

    def find_active_for_user(
        self,
        repository: Repository,
        user_id: int,
        chat_id: int | None = None,
    ) -> TennisRoom | None:
        """Самая свежая активная сессия, где пользователь — игрок или инициатор.

        При нескольких одновременно активных (в разных чатах) берём ту, где
        последняя активность — её логичнее всего показать по умолчанию."""
        candidates = [
            s for s in self.active_sessions_for(repository, user_id)
            if chat_id is None or s.chat_id == chat_id
        ]
        if not candidates:
            return None
        return self.attach(candidates[0], repository)

    def active_sessions_for(self, repository: Repository, user_id: int) -> list[TennisSession]:
        """Все активные сессии пользователя, свежие первыми (по last_activity_at)."""
        out = [
            s for s in repository.db.tennis_sessions
            if s.ended_at is None
            and user_id in (s.player_a_id, s.player_b_id, s.initiator_id)
        ]
        out.sort(key=lambda s: s.last_activity_at, reverse=True)
        return out

    # ── TTL watcher ──────────────────────────────────────────────────────────

    def start_ttl_watcher(self, repository: Repository) -> None:
        if self._ttl_task and not self._ttl_task.done():
            return
        self._ttl_task = asyncio.create_task(self._ttl_loop(repository))

    async def _ttl_loop(self, repository: Repository) -> None:
        try:
            while True:
                await asyncio.sleep(TTL_CHECK_INTERVAL)
                await self._sweep_once(repository)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("tennis TTL loop crashed")

    async def _sweep_once(self, repository: Repository) -> None:
        now = datetime.now()
        cutoff = now - timedelta(seconds=TTL_SECONDS)
        for session in list(repository.db.tennis_sessions):
            if session.ended_at is not None:
                continue
            if session.last_activity_at > cutoff:
                continue
            room = self.attach(session, repository)
            await room.close(reason="timeout")
            await room.broadcast("closed", reason="timeout")
            await self._notify_timeout(session)

    async def _notify_timeout(self, session: TennisSession) -> None:
        if self._bot is None:
            return
        wins_a, wins_b = session_wins(session)
        name_a = self._display(session.player_a_id)
        name_b = self._display(session.player_b_id)
        sport_name = sport_meta(session.sport)["genitive"]
        text = (
            f"⏱ Сессия {sport_name} #{session.id} закрыта по таймауту.\n"
            f"Итог: {name_a} {wins_a} : {wins_b} {name_b}"
        )
        try:
            await self._bot.send_message(chat_id=session.chat_id, text=text)
        except Exception:
            logger.exception("tennis timeout notification failed for session=%s", session.id)

    def _display(self, user_id: int) -> str:
        if self._user_display is None:
            return str(user_id)
        try:
            return self._user_display(user_id)
        except Exception:
            return str(user_id)

    def _spoken_name(self, user_id: int, fallback: str) -> str:
        """Имя, пригодное для произношения. Логику диктует feature через
        configure_notifications(user_display=...). По умолчанию — фоллбек."""
        if self._user_display is None:
            return fallback
        try:
            raw = (self._user_display(user_id) or "").strip()
        except Exception:
            return fallback
        if not raw or raw.startswith("id"):
            return fallback
        return raw.lstrip("@")

    def _anyone_in_webapp(self, session: TennisSession) -> bool:
        """Подключён ли кто-то из игроков прямо сейчас к WS-комнате.

        Если да — озвучку в чат не дублируем: они и так услышат её в вебаппе.
        """
        room = self.rooms.get(session.id)
        if room is None or not room.connections:
            return False
        for uid in room.connections:
            if uid in (session.player_a_id, session.player_b_id, session.initiator_id):
                return True
        return False

    async def _announce_match(self, session: TennisSession, match: TennisMatch) -> None:
        """Стандартная озвучка идёт в чат (если игроки не в вебе); AI-комментарий
        отправляется как второй broadcast только для заметных партий."""
        name_a = self._spoken_name(session.player_a_id, "игрок А")
        name_b = self._spoken_name(session.player_b_id, "игрок Б")
        winner_name = name_a if match.winner == SIDE_A else name_b
        standard_text = match_announcement_text(match, winner_name)

        # Голос в чат — стандартная фраза, только если никого нет в вебе
        if self._bot is not None and not self._anyone_in_webapp(session):
            try:
                audio = await synthesize(standard_text)
                if audio:
                    await self._bot.send_voice(
                        chat_id=session.chat_id,
                        voice=audio,
                        caption=standard_text,
                    )
            except Exception:
                logger.exception("tennis match announce failed for session=%s", session.id)

        # AI-комментарий — только для заметных моментов
        if not should_generate_commentary(session, match):
            return

        commentary = await generate_match_commentary(
            session, match, name_a=name_a, name_b=name_b, sport=session.sport
        )
        if not commentary:
            return

        room = self.rooms.get(session.id)
        if room is not None:
            room.last_commentary = commentary
            room.last_commentary_seq += 1
            try:
                await room.broadcast()
            except Exception:
                logger.exception("tennis broadcast after commentary failed")

    async def _announce_session_end(self, session: TennisSession, reason: str) -> None:
        if self._bot is None:
            return
        # Аггрегатные импорты и таймаут без активности — без голоса
        if session.is_aggregate_only or reason == "timeout":
            return
        try:
            name_a = self._spoken_name(session.player_a_id, "игрок А")
            name_b = self._spoken_name(session.player_b_id, "игрок Б")
            text = session_end_announcement_text(session, name_a, name_b)
            audio = await synthesize(text)
            if not audio:
                return
            await self._bot.send_voice(
                chat_id=session.chat_id,
                voice=audio,
                caption=text,
            )
        except Exception:
            logger.exception("tennis session-end announce failed for session=%s", session.id)


_manager = TennisRoomManager()


def get_manager() -> TennisRoomManager:
    return _manager


# ── WS handler ───────────────────────────────────────────────────────────────

async def tennis_ws_handler(request: web.Request):
    """Single endpoint: /ws/tennis. Один клиент = одно подключение к одной сессии.

    Протокол:
      client → {"type": "hello", "init_data": "..."}    — авторизация
      client → {"type": "finish_party", "score_a": int, "score_b": int} — записать партию счётом
      client → {"type": "point", "side": "a"|"b"}        — +1 очко (point-by-point)
      client → {"type": "undo_point"}                    — откат очка в текущей партии
      client → {"type": "reset_party"}                   — сброс текущей партии в 0:0
      client → {"type": "edit_match", "idx": int, "score_a": int, "score_b": int} — исправить
      client → {"type": "undo"}                          — откат последней партии
      client → {"type": "close"}
      server → {"type": "state", "state": {...}}        — на любое изменение
      server → {"type": "closed", "reason": "manual"|"timeout", "state": {...}}
      server → {"type": "error", "message": "..."}
      server → {"type": "no_active"}                    — нет активной сессии для юзера
    """
    from steward.api.auth import ws_session_user

    ws = web.WebSocketResponse()
    await ws.prepare(request)

    repository: Repository = request.app["repository"]
    user_id: int | None = None
    current_room: TennisRoom | None = None

    async def _send(payload: dict) -> None:
        try:
            await ws.send_str(json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    async def _attach_for(uid: int) -> None:
        """Связать соединение с активной сессией пользователя (если есть)."""
        nonlocal current_room
        room = _manager.find_active_for_user(repository, uid)
        if room is None:
            await _send({"type": "no_active"})
            return
        current_room = room
        room.connections[uid] = ws
        await _send({"type": "state", "state": room.to_state(uid)})

    # 1) Cookie/header-аутентификация (выставляется AuthContext через /api/auth/webapp).
    #    Работает и в браузере, и в Telegram WebApp после первой инициализации.
    cookie_auth = ws_session_user(request)
    if cookie_auth:
        user_id = cookie_auth[0]
        await _attach_for(user_id)

    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                if msg.type in (web.WSMsgType.ERROR, web.WSMsgType.CLOSE):
                    break
                continue

            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                continue
            t = data.get("type")

            if t == "hello":
                # Если cookie-сессия уже сработала — игнорируем повторную авторизацию
                if user_id is not None:
                    await _send({"type": "ok"})
                    continue
                init_data_raw = str(data.get("init_data", ""))
                tg_user = _validate_telegram_init_data(init_data_raw)
                if not tg_user or not tg_user.get("id"):
                    await _send({"type": "error", "message": "Invalid Telegram auth"})
                    continue
                user_id = int(tg_user["id"])
                await _attach_for(user_id)

            elif t == "finish_party":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Только участники игры могут писать счёт"})
                    continue
                raw_a = data.get("score_a")
                raw_b = data.get("score_b")
                if not isinstance(raw_a, (int, float)) or not isinstance(raw_b, (int, float)):
                    await _send({"type": "error", "message": "Нужны оба числа"})
                    continue
                ok, err, _info = await current_room.record_match_with_score(int(raw_a), int(raw_b))
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue
                await current_room.broadcast()

            elif t == "point":
                # Point-by-point: тап = очко. add_point сам бродкастит и при
                # доборе партии финализирует её + запускает озвучку.
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Только участники игры могут вести счёт"})
                    continue
                side = str(data.get("side", "")).lower()
                ok, err, _info = await current_room.add_point(side, metrics=request.app["metrics"])
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue

            elif t == "undo_point":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Отменять может только участник игры"})
                    continue
                ok, err = await current_room.undo_point()
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue

            elif t == "reset_party":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Сбросить может только участник игры"})
                    continue
                ok, err = await current_room.reset_current_party()
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue

            elif t == "edit_match":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Править счёт могут только участники игры"})
                    continue
                try:
                    idx = int(data.get("idx"))
                    score_a = int(data.get("score_a"))
                    score_b = int(data.get("score_b"))
                except (TypeError, ValueError):
                    await _send({"type": "error", "message": "Параметры edit_match невалидны"})
                    continue
                ok, err = await current_room.update_match(idx, score_a, score_b)
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue
                await current_room.broadcast()

            elif t == "undo":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.is_player(user_id):
                    await _send({"type": "error", "message": "Отменять может только участник игры"})
                    continue
                ok, err = await current_room.undo_last_match()
                if not ok:
                    await _send({"type": "error", "message": err})
                    continue
                await current_room.broadcast()

            elif t == "close":
                if current_room is None or user_id is None:
                    await _send({"type": "error", "message": "Not authed"})
                    continue
                if not current_room.can_edit(user_id):
                    await _send({"type": "error", "message": "Только игроки могут закрыть сессию"})
                    continue
                await current_room.close("manual")
                await current_room.broadcast("closed", reason="manual")

    except Exception:
        logger.exception("tennis ws error uid=%s", user_id)
    finally:
        if current_room is not None and user_id is not None:
            current_room.connections.pop(user_id, None)
            # комнату не удаляем — сессия живёт, пока не закрыта; даём шанс на reconnect

    return ws
