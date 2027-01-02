"""Фича настольного тенниса: live-сессии, импорт истории, статистика.

Архитектурно опирается на steward.tennis.room_manager — там же лежит
WebSocket-хендлер и фоновая корутина TTL. Сама фича — тонкий слой команд
бота, который умеет создавать/закрывать сессии и импортировать прошедшие.
"""
from __future__ import annotations

import os
import html as html_lib
import logging
from datetime import datetime
from typing import Any

import telegram

from steward.data.models.tennis import TennisMatch, TennisSession
from steward.framework import (
    CommandInput,
    Button,
    Feature,
    FeatureContext,
    Keyboard,
    ask,
    choice,
    collection,
    confirm,
    on_init,
    on_callback,
    resource_author,
    subcommand,
    wizard,
)
from steward.helpers.validation import Error, try_get, validate_message_text
from steward.helpers.webapp import _get_direct_url, get_webapp_deep_link
from steward.tennis.engine import (
    SIDE_A,
    SIDE_B,
    SPORT_SQUASH,
    SPORT_TABLE_TENNIS,
    aggregate_session_matches,
    is_valid_party_score,
    normalize_sport,
    player_stats,
    session_wins,
    sport_meta,
)
from steward.tennis.room_manager import get_manager

logger = logging.getLogger(__name__)


def _parse_aggregate_score(text: str) -> tuple[int, int]:
    parts = text.strip().replace("-", ":").replace(" ", ":").split(":")
    parts = [p for p in parts if p != ""]
    if len(parts) != 2:
        raise ValueError("Формат: «5:3»")
    a, b = int(parts[0]), int(parts[1])
    if a < 0 or b < 0:
        raise ValueError("Счёт не может быть отрицательным")
    if a == 0 and b == 0:
        raise ValueError("Нужна хотя бы одна победа")
    return a, b


def _parse_detailed_matches(text: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for raw_line in text.strip().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sep = ":" if ":" in line else "-" if "-" in line else " "
        parts = [p for p in line.replace(sep, " ").split() if p != ""]
        if len(parts) != 2:
            raise ValueError(f"«{raw_line}» — не похоже на счёт партии")
        a, b = int(parts[0]), int(parts[1])
        if not is_valid_party_score(a, b):
            raise ValueError(f"«{raw_line}» — невалидный счёт партии")
        out.append((a, b))
    if not out:
        raise ValueError("Нужна хотя бы одна партия")
    return out


def _parse_date(text: str) -> datetime:
    text = text.strip()
    return datetime.fromisoformat(text)


from steward.tennis.import_parser import (
    BulkEntry as _BulkEntry,
    parse_bulk_history as _parse_bulk_history,
)


def _format_user(users_collection, user_id: int) -> str:
    if hasattr(users_collection, "find_by"):
        user = users_collection.find_by(id=user_id)
    else:
        user = next((item for item in users_collection if item.id == user_id), None)
    if user is None:
        return f"id{user_id}"
    if getattr(user, "username", None):
        return f"@{user.username}"
    name = getattr(user, "name", None) or getattr(user, "first_name", None)
    return name or f"id{user_id}"


def _spoken_user_name(users_collection, user_id: int) -> str:
    """Имя для произношения и отображения на табло.

    Приоритет: stand_name → first_name → username → fallback.
    @-handle не годится — TTS читает «собака» дословно.
    """
    user = users_collection.find_by(id=user_id)
    if user is None:
        return f"id{user_id}"
    if getattr(user, "stand_name", None):
        return user.stand_name
    if getattr(user, "first_name", None):
        return user.first_name
    if getattr(user, "username", None):
        return user.username
    return f"id{user_id}"


def _format_session_line(session: TennisSession, users) -> str:
    wins_a, wins_b = session_wins(session)
    date = session.started_at.strftime("%Y-%m-%d")
    name_a = _format_user(users, session.player_a_id)
    name_b = _format_user(users, session.player_b_id)
    emoji = sport_meta(session.sport)["emoji"]
    tag = " · live" if session.ended_at is None else (
        " · timeout" if session.closed_reason == "timeout" else ""
    )
    parties = "агрегат" if session.is_aggregate_only else f"{len(session.matches)} парт."
    return f"{emoji} #{session.id} {date} · {name_a} {wins_a}:{wins_b} {name_b} · {parties}{tag}"


def _session_stats_text(session: TennisSession, users) -> str:
    wins_a, wins_b = session_wins(session)
    name_a = html_lib.escape(_format_user(users, session.player_a_id))
    name_b = html_lib.escape(_format_user(users, session.player_b_id))
    duration = None
    if session.ended_at is not None:
        duration = max(0, int((session.ended_at - session.started_at).total_seconds()))
    lines = [
        f"<b>Сессия #{session.id}</b>",
        f"{html_lib.escape(sport_meta(session.sport)['label'])} · "
        f"{session.started_at.strftime('%d.%m.%Y %H:%M')}",
        "",
        f"<b>{name_a} {wins_a}:{wins_b} {name_b}</b>",
    ]
    if session.is_aggregate_only:
        lines.append("Сохранён только итоговый счёт — партий нет.")
    elif session.matches:
        lines.extend(["", "<b>Партии:</b>"])
        points_a = points_b = 0
        for index, match in enumerate(session.matches, 1):
            score = "—"
            if match.score_a is not None and match.score_b is not None:
                score = f"{match.score_a}:{match.score_b}"
                points_a += match.score_a
                points_b += match.score_b
            winner = name_a if match.winner == SIDE_A else name_b
            lines.append(f"{index}. <code>{score}</code> · {winner}")
        lines.extend([
            "",
            f"Партий: {len(session.matches)} · очки: {points_a}:{points_b}",
        ])
    if duration is not None:
        minutes, seconds = divmod(duration, 60)
        lines.append(f"Длительность: {minutes}:{seconds:02d}")
    if session.closed_reason == "timeout":
        lines.append("Завершена по таймауту")
    elif session.ended_at is None:
        lines.append("Сессия ещё идёт")
    return "\n".join(lines)


def _build_webapp_keyboard(bot, chat_id: int, is_private: bool) -> Keyboard | None:
    direct_url = _get_direct_url()
    if direct_url and is_private:
        return Keyboard.row(Button("🏓 Открыть табло", webapp=direct_url))
    link = get_webapp_deep_link(bot, chat_id)
    if not link:
        return None
    return Keyboard.row(Button("🏓 Открыть табло", url=link))


class TennisFeature(Feature):
    command = "tennis"
    description = "Настольный теннис и сквош: live-табло, импорт истории, статистика"
    help_examples = [
        "/tennis — список последних сессий",
        "/tennis start — открыть live-табло (выбор спорта: теннис/сквош)",
        "/tennis start @ivan — запустить против конкретного игрока",
        "/tennis serve — переключить первую подачу",
        "/tennis streak 2 — каждые N партий первая подача переходит (по умолчанию 2)",
        "/tennis close — закрыть мою активную сессию",
        "/tennis add — записать прошедший день (агрегат или построчно)",
        "/tennis stats — моя статистика",
        "/tennis stats @ivan — статистика игрока",
        "/tennis history — пагинатор по сессиям чата",
    ]

    sessions = collection("tennis_sessions")
    users = collection("users")

    # ── on_init: фон ─────────────────────────────────────────────────────────

    @on_init
    async def _wire_room_manager(self):
        manager = get_manager()
        manager.configure_notifications(
            self.bot,
            user_display=lambda uid: _spoken_user_name(self.users, uid),
        )
        manager.start_ttl_watcher(self.repository)

    # ── helpers ──────────────────────────────────────────────────────────────

    def resolve_owner(self, field: str, value: Any) -> int | None:
        if field == "session_id":
            session = self.sessions.find_by(id=int(value))
            return session.initiator_id if session else None
        return None

    def _resolve_user(self, identifier: str):
        identifier = identifier.lstrip("@").strip()
        if not identifier:
            return None
        try:
            user = self.users.find_by(id=int(identifier))
            return user if user and not user.is_bot else None
        except ValueError:
            pass
        target = identifier.lower()
        return self.users.find_one(
            lambda u: not u.is_bot and u.username and u.username.lower() == target
        )

    def _active_session_for(self, user_id: int, chat_id: int | None = None) -> TennisSession | None:
        for s in self.sessions:
            if s.ended_at is not None:
                continue
            if chat_id is not None and s.chat_id != chat_id:
                continue
            if user_id in (s.player_a_id, s.player_b_id, s.initiator_id):
                return s
        return None

    async def _open_session(
        self,
        ctx: FeatureContext,
        opponent_id: int,
        *,
        first_server: str = SIDE_A,
        serve_streak: int = 2,
        sport: str = SPORT_TABLE_TENNIS,
    ) -> TennisSession | None:
        existing = self._active_session_for(ctx.user_id, ctx.chat_id)
        if existing is not None:
            await ctx.reply(
                f"У тебя уже есть открытая сессия #{existing.id}. "
                f"Сначала закрой её через /tennis close."
            )
            return None

        sport = normalize_sport(sport)
        now = datetime.now()
        session = self.sessions.add(TennisSession(
            id=0,
            chat_id=ctx.chat_id,
            sport=sport,
            player_a_id=ctx.user_id,
            player_b_id=opponent_id,
            started_at=now,
            last_activity_at=now,
            initiator_id=ctx.user_id,
            first_server=first_server,
            initial_server=first_server,
            serve_streak=max(1, int(serve_streak or 2)),
        ))
        await self.sessions.save()

        is_private = ctx.message is not None and ctx.message.chat.type == "private"
        kb = _build_webapp_keyboard(self.bot, ctx.chat_id, is_private)
        meta = sport_meta(sport)
        name_a = _format_user(self.users, ctx.user_id)
        name_b = _format_user(self.users, opponent_id)
        await ctx.reply(
            f"{meta['emoji']} Сессия #{session.id} ({meta['label']}): {name_a} vs {name_b}\n"
            f"Жми кнопку, чтобы открыть табло.",
            keyboard=kb,
            markdown=False,
        )
        return session

    # ── subcommands ──────────────────────────────────────────────────────────

    @subcommand("", description="Список последних сессий")
    async def list_(self, ctx: FeatureContext, _content: CommandInput):
        recent = self._recent_user_sessions(ctx.user_id)
        if not recent:
            await ctx.reply(
                "Сессий пока нет.\n"
                "Запусти live: /tennis start или импортируй прошедшую: /tennis add."
            )
            return
        keyboard = self._recent_sessions_keyboard(recent)
        rich = self._render_recent_rich(recent)
        try:
            await ctx.bot.do_api_request(
                "sendRichMessage",
                api_kwargs={
                    "chat_id": ctx.chat_id,
                    "rich_message": {"markdown": rich},
                    "reply_markup": keyboard.to_markup().to_dict(),
                },
            )
        except telegram.error.TelegramError as error:
            logger.warning("tennis rich list failed, using HTML fallback: %s", error)
            await ctx.reply(
                "<b>Твои последние сессии</b>\n\n"
                + "\n".join(html_lib.escape(_format_session_line(s, self.users)) for s in recent),
                keyboard=keyboard,
                html=True,
                markdown=False,
            )

    def _recent_user_sessions(self, user_id: int) -> list[TennisSession]:
        sessions = [
            session for session in self.sessions
            if user_id in (
                session.player_a_id,
                session.player_b_id,
                session.player_a2_id,
                session.player_b2_id,
                session.initiator_id,
            )
        ]
        sessions.sort(key=lambda session: session.started_at, reverse=True)
        return sessions[:5]

    def _recent_sessions_keyboard(self, sessions: list[TennisSession]) -> Keyboard:
        return Keyboard([
            [self.cb("tennis:session").button(f"Сессия #{s.id}", session_id=s.id)]
            for s in sessions
        ])

    def _render_recent_rich(self, sessions: list[TennisSession]) -> str:
        lines = [
            "# Твои последние сессии",
            "",
            "| № | Дата | Игроки | Счёт |",
            "|--:|:-----|:-----|:----:|",
        ]
        for session in sessions:
            wins_a, wins_b = session_wins(session)
            name_a = _format_user(self.users, session.player_a_id).replace("|", "\\|")
            name_b = _format_user(self.users, session.player_b_id).replace("|", "\\|")
            date = session.started_at.strftime("%d.%m")
            lines.append(
                f"| {session.id} | {date} | {name_a} - {name_b} | **{wins_a}:{wins_b}** |"
            )
        lines.extend(["", "Нажми кнопку ниже, чтобы посмотреть партии и статистику."])
        return "\n".join(lines)

    @on_callback("tennis:session", schema="<session_id:int>")
    async def view_session_callback(self, ctx: FeatureContext, session_id: int):
        session = self.sessions.find_by(id=session_id)
        if session is None or ctx.user_id not in (
            session.player_a_id,
            session.player_b_id,
            session.player_a2_id,
            session.player_b2_id,
            session.initiator_id,
        ):
            await ctx.toast("Сессия не найдена", show_alert=True)
            return
        await ctx.edit(
            _session_stats_text(session, self.users),
            keyboard=self._recent_sessions_keyboard(
                self._recent_user_sessions(ctx.user_id)
            ),
            html=True,
            markdown=False,
        )
        await ctx.toast()

    @subcommand("start", description="Запустить live-сессию (визард)")
    async def start_wizard_cmd(self, ctx: FeatureContext, _content: CommandInput):
        await self.start_wizard("tennis:start", ctx)

    @subcommand("start <opponent:rest>", description="Запустить сессию против указанного игрока")
    async def start_with_opponent(self, ctx: FeatureContext, _content: CommandInput, opponent: str):
        user = self._resolve_user(opponent)
        if user is None:
            await ctx.reply(f"Не нашёл игрока «{opponent}». Используй @username или id.", markdown=False)
            return
        if user.id == ctx.user_id:
            await ctx.reply("Сам с собой играть не интересно.")
            return
        await self._open_session(ctx, user.id)

    @subcommand("serve", description="Переключить первую подачу в активной сессии")
    async def serve_toggle(self, ctx: FeatureContext, _content: CommandInput):
        session = self._active_session_for(ctx.user_id, ctx.chat_id)
        if session is None:
            await ctx.reply("Нет активной сессии в этом чате.")
            return
        session.first_server = SIDE_B if session.first_server == SIDE_A else SIDE_A
        await self.sessions.save()
        room = get_manager().attach(session, self.repository)
        await room.broadcast()
        server_player_id = (
            session.player_a_id if session.first_server == SIDE_A else session.player_b_id
        )
        await ctx.reply(
            f"🏓 Первую подачу пометил за {_format_user(self.users, server_player_id)}.",
            markdown=False,
        )

    @subcommand("streak <n:int>", description="Сколько партий держится первая подача (по умолчанию 2)")
    async def streak_cmd(self, ctx: FeatureContext, _content: CommandInput, n: int):
        session = self._active_session_for(ctx.user_id, ctx.chat_id)
        if session is None:
            await ctx.reply("Нет активной сессии в этом чате.")
            return
        n = max(1, int(n))
        session.serve_streak = n
        await self.sessions.save()
        room = get_manager().attach(session, self.repository)
        await room.broadcast()
        await ctx.reply(f"Первая подача переходит каждые {n} парт.")

    @subcommand("close", description="Закрыть твою активную сессию")
    async def close_(self, ctx: FeatureContext, _content: CommandInput):
        session = self._active_session_for(ctx.user_id, ctx.chat_id)
        if session is None:
            await ctx.reply("У тебя нет активных сессий в этом чате.")
            return
        room = get_manager().attach(session, self.repository)
        await room.close("manual")
        await room.broadcast("closed", reason="manual")
        wins_a, wins_b = session_wins(session)
        name_a = _format_user(self.users, session.player_a_id)
        name_b = _format_user(self.users, session.player_b_id)
        await ctx.reply(
            f"🏓 Сессия #{session.id} закрыта.\n"
            f"Итог: {name_a} {wins_a} : {wins_b} {name_b}",
            markdown=False,
        )

    @subcommand("add", description="Записать прошедшую сессию (импорт истории)")
    async def add_(self, ctx: FeatureContext, _content: CommandInput):
        await self.start_wizard("tennis:add", ctx)

    @subcommand("bulk", description="Массовый импорт истории одним сообщением")
    async def bulk(self, ctx: FeatureContext, _content: CommandInput):
        await self.start_wizard("tennis:bulk", ctx)

    @subcommand("stats", description="Твоя статистика")
    async def stats_self(self, ctx: FeatureContext, _content: CommandInput):
        await self._render_stats(ctx, ctx.user_id)

    @subcommand("stats <opponent:rest>", description="Статистика игрока")
    async def stats_other(self, ctx: FeatureContext, _content: CommandInput, opponent: str):
        user = self._resolve_user(opponent)
        if user is None:
            await ctx.reply(f"Не нашёл игрока «{opponent}».", markdown=False)
            return
        await self._render_stats(ctx, user.id)

    @subcommand("history", description="История сессий чата (пагинированно)")
    async def history(self, ctx: FeatureContext, _content: CommandInput):
        chat_sessions = self.sessions.filter(chat_id=ctx.chat_id)
        chat_sessions.sort(key=lambda s: s.started_at, reverse=True)
        if not chat_sessions:
            await ctx.reply("История пуста.")
            return
        lines = [_format_session_line(s, self.users) for s in chat_sessions]
        await ctx.reply("📜 История сессий:\n" + "\n".join(lines), markdown=False)

    async def _render_stats(self, ctx: FeatureContext, user_id: int) -> None:
        stats = player_stats(list(self.sessions), user_id)
        name = _format_user(self.users, user_id)
        if stats.matches == 0:
            await ctx.reply(f"У {name} пока нет партий.", markdown=False)
            return

        def _fmt_dur(s: float | None) -> str:
            if s is None:
                return "—"
            if s < 60:
                return f"{int(s)}с"
            if s < 3600:
                return f"{int(s // 60)} мин"
            return f"{s / 3600:.1f} ч"

        lines = [
            f"📊 Статистика игрока {name}:",
            f"Сессий: {stats.sessions}",
            f"Партий: {stats.matches} (W{stats.wins} / L{stats.losses})",
            f"Win-rate: {stats.win_rate * 100:.0f}%",
            f"Серия побед (max): {stats.longest_win_streak}",
        ]
        if stats.median_matches_per_session is not None:
            lines.append(f"Партий за сессию (медиана): {stats.median_matches_per_session:g}")
        if stats.median_point_diff is not None:
            lines.append(f"Разница очков (медиана): {stats.median_point_diff:g}")
        if stats.median_match_duration_s is not None:
            lines.append(f"Длина партии (медиана): {_fmt_dur(stats.median_match_duration_s)}")
        if stats.median_gap_s is not None:
            lines.append(f"Пауза между партиями (медиана): {_fmt_dur(stats.median_gap_s)}")
        await ctx.reply("\n".join(lines), markdown=False)

    # ── wizard: start ────────────────────────────────────────────────────────

    @wizard(
        "tennis:start",
        choice(
            "sport",
            "Какой вид спорта?",
            [
                ("🏓 Настольный теннис", SPORT_TABLE_TENNIS),
                ("🎾 Сквош", SPORT_SQUASH),
            ],
        ),
        ask(
            "opponent_raw",
            "С кем играешь? Пришли @username или id оппонента.",
            validator=validate_message_text([try_get(lambda t: t.strip(), "Пустой ввод")]),
        ),
        choice(
            "first_server",
            "Кто подаёт первым?",
            [
                ("Я", SIDE_A),
                ("Оппонент", SIDE_B),
            ],
        ),
        ask(
            "serve_streak",
            "Сколько партий держится одна подача? (по умолчанию 2)",
            validator=validate_message_text([
                try_get(lambda t: max(1, int(t.strip() or "2")), "Введи число ≥ 1"),
            ]),
            # В сквоше следующую партию подаёт победитель — фикс. правило, спрашивать нечего.
            when=lambda s: s.get("sport") != SPORT_SQUASH,
        ),
        confirm(
            "confirmed",
            lambda state: (
                f"Запустить сессию ({sport_meta(state.get('sport'))['label']}) "
                f"против {state.get('opponent_raw', '?')}? "
                f"Подаёт {'ты' if state.get('first_server') == SIDE_A else 'оппонент'}"
                + (
                    ", победитель партии подаёт следующую."
                    if state.get('sport') == SPORT_SQUASH
                    else f", подача переходит каждые {state.get('serve_streak', 2)} парт."
                )
            ),
        ),
    )
    async def _on_start_done(
        self,
        ctx: FeatureContext,
        opponent_raw: str,
        first_server: str,
        confirmed: bool,
        sport: str = SPORT_TABLE_TENNIS,
        serve_streak: int = 2,
        **_,
    ):
        if not confirmed:
            await ctx.reply("Окей, не запускаем.")
            return
        user = self._resolve_user(opponent_raw)
        if user is None:
            await ctx.reply(f"Не нашёл игрока «{opponent_raw}». Попробуй /tennis start ещё раз.", markdown=False)
            return
        if user.id == ctx.user_id:
            await ctx.reply("Сам с собой играть не интересно.")
            return
        await self._open_session(
            ctx,
            user.id,
            first_server=first_server,
            serve_streak=int(serve_streak or 2),
            sport=normalize_sport(sport),
        )

    # ── wizard: add (история) ────────────────────────────────────────────────

    @wizard(
        "tennis:add",
        ask(
            "opponent_raw",
            "С кем играли? @username или id.",
            validator=validate_message_text([try_get(lambda t: t.strip(), "Пустой ввод")]),
        ),
        ask(
            "date",
            "Когда играли? Дата в формате ГГГГ-ММ-ДД (например, 2024-05-14).",
            validator=validate_message_text([try_get(_parse_date, "Не понимаю дату. Формат: ГГГГ-ММ-ДД")]),
        ),
        choice(
            "mode",
            "Что записываем?",
            [
                ("Только итог за день (5:3)", "aggregate"),
                ("Каждую партию построчно (11:7)", "detailed"),
            ],
        ),
        ask(
            "agg_score",
            "Введи итог как «твои:оппонента», например 5:3.",
            validator=validate_message_text([try_get(_parse_aggregate_score, "Не понял. Формат: 5:3")]),
            when=lambda s: s.get("mode") == "aggregate",
        ),
        ask(
            "detailed_matches",
            "Введи партии построчно, каждая в формате «11:7». Минимум одна.",
            validator=validate_message_text([
                try_get(_parse_detailed_matches, "Не понял. Каждую партию пиши с новой строки как 11:7"),
            ]),
            when=lambda s: s.get("mode") == "detailed",
        ),
    )
    async def _on_add_done(self, ctx: FeatureContext, **state):
        opponent_raw = state.get("opponent_raw", "")
        user = self._resolve_user(opponent_raw)
        if user is None:
            await ctx.reply(f"Не нашёл игрока «{opponent_raw}». Импорт отменён.", markdown=False)
            return
        if user.id == ctx.user_id:
            await ctx.reply("Сам с собой играть не интересно.")
            return

        date: datetime = state["date"]
        mode = state.get("mode")

        if mode == "aggregate":
            wins_a, wins_b = state["agg_score"]
            matches = aggregate_session_matches(date, wins_a, wins_b)
            is_aggregate = True
            ended_at = date
        else:
            score_pairs: list[tuple[int, int]] = state["detailed_matches"]
            cur = date
            matches: list[TennisMatch] = []
            for sa, sb in score_pairs:
                ended = cur
                winner = SIDE_A if sa > sb else SIDE_B
                matches.append(TennisMatch(
                    started_at=cur,
                    ended_at=ended,
                    winner=winner,
                    score_a=sa,
                    score_b=sb,
                ))
                cur = ended
            is_aggregate = False
            ended_at = cur

        session = self.sessions.add(TennisSession(
            id=0,
            chat_id=ctx.chat_id,
            player_a_id=ctx.user_id,
            player_b_id=user.id,
            started_at=date,
            ended_at=ended_at,
            last_activity_at=date,
            matches=matches,
            is_aggregate_only=is_aggregate,
            closed_reason="manual",
            initiator_id=ctx.user_id,
        ))
        await self.sessions.save()

        wins_a, wins_b = session_wins(session)
        name_a = _format_user(self.users, ctx.user_id)
        name_b = _format_user(self.users, user.id)
        await ctx.reply(
            f"✅ Записано: сессия #{session.id} от {date.strftime('%Y-%m-%d')}.\n"
            f"{name_a} {wins_a} : {wins_b} {name_b} · "
            f"{'агрегат' if is_aggregate else f'{len(matches)} парт.'}",
            markdown=False,
        )

    # ── wizard: bulk (массовый импорт) ───────────────────────────────────────

    _BULK_HELP = (
        "Пришли историю одним сообщением. Формат построчный:\n"
        "\n"
        "  ГГГГ-ММ-ДД @оппонент          — день с партиями построчно ниже\n"
        "  ГГГГ-ММ-ДД @оппонент 5:3      — агрегатный день, одной строкой\n"
        "\n"
        "Пример (можешь сразу скопировать):\n"
        "\n"
        "  2024-05-10 @ivan 5:3\n"
        "  2024-05-12 @ivan 7:2\n"
        "  2024-05-15 @ivan\n"
        "  11:7\n"
        "  11:9\n"
        "  9:11\n"
        "  12:10\n"
        "  2024-05-20 @ivan 4:6\n"
        "  2024-05-22 @ivan\n"
        "  11:5\n"
        "  9:11\n"
        "  11:8\n"
        "  2024-05-25 @ivan 3:4\n"
        "\n"
        "Пустые строки игнорятся. Оппонент задаётся отдельно для каждого дня — "
        "удобно если играл с разными людьми."
    )

    @wizard(
        "tennis:bulk",
        ask(
            "payload",
            lambda _: TennisFeature._BULK_HELP,
            validator=validate_message_text([try_get(lambda t: t, "Пустой ввод")]),
        ),
    )
    async def _on_bulk_done(self, ctx: FeatureContext, payload: str, **_):
        try:
            entries = _parse_bulk_history(payload)
        except ValueError as e:
            await ctx.reply(
                f"❌ Не получилось распарсить:\n{e}\n\n"
                f"Пришли /tennis bulk ещё раз с исправленным текстом.",
                markdown=False,
            )
            return

        # 1) Резолвим всех оппонентов заранее — чтобы не создавать половину
        resolved: list[tuple[_BulkEntry, int]] = []
        for entry in entries:
            user = self._resolve_user(entry.opponent_raw)
            if user is None:
                await ctx.reply(
                    f"❌ Строка {entry.line_no}: не нашёл оппонента «{entry.opponent_raw}». "
                    f"Используй @username или числовой id. Импорт отменён.",
                    markdown=False,
                )
                return
            if user.id == ctx.user_id:
                await ctx.reply(
                    f"❌ Строка {entry.line_no}: сам с собой играть не получится. Импорт отменён."
                )
                return
            resolved.append((entry, user.id))

        # 2) Все валидные — создаём сессии и сохраняем одной транзакцией
        created_lines: list[str] = []
        for entry, opp_id in resolved:
            session = self._build_session_from_entry(entry, opp_id, ctx)
            self.sessions.add(session)
            wins_a, wins_b = session_wins(session)
            tag = "агрегат" if session.is_aggregate_only else f"{len(session.matches)} парт."
            created_lines.append(
                f"#{session.id} {entry.date.strftime('%Y-%m-%d')} · "
                f"{wins_a}:{wins_b} · {tag}"
            )
        await self.sessions.save()

        await ctx.reply(
            f"✅ Импортировано {len(resolved)} сессий:\n" + "\n".join(created_lines)
        )

    def _build_session_from_entry(
        self,
        entry: _BulkEntry,
        opponent_id: int,
        ctx: FeatureContext,
    ) -> TennisSession:
        if entry.mode == "aggregate":
            matches = aggregate_session_matches(entry.date, entry.wins_a or 0, entry.wins_b or 0)
            return TennisSession(
                id=0,
                chat_id=ctx.chat_id,
                player_a_id=ctx.user_id,
                player_b_id=opponent_id,
                started_at=entry.date,
                ended_at=entry.date,
                last_activity_at=entry.date,
                matches=matches,
                is_aggregate_only=True,
                closed_reason="manual",
                initiator_id=ctx.user_id,
            )
        # detailed
        cur = entry.date
        matches: list[TennisMatch] = []
        for sa, sb in entry.score_pairs:
            ended = cur
            winner = SIDE_A if sa > sb else SIDE_B
            matches.append(TennisMatch(
                started_at=cur,
                ended_at=ended,
                winner=winner,
                score_a=sa,
                score_b=sb,
            ))
            cur = ended
        return TennisSession(
            id=0,
            chat_id=ctx.chat_id,
            player_a_id=ctx.user_id,
            player_b_id=opponent_id,
            started_at=entry.date,
            ended_at=cur,
            last_activity_at=entry.date,
            matches=matches,
            is_aggregate_only=False,
            closed_reason="manual",
            initiator_id=ctx.user_id,
        )
