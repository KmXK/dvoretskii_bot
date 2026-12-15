"""Telegram typing, delayed progress and streamed replies in a single message."""

from __future__ import annotations

import asyncio
import html
import inspect
import logging
from contextlib import asynccontextmanager
from time import monotonic
from typing import Any, Awaitable, Callable, TypeVar

from telegram import InputMediaPhoto, Message
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, RetryAfter, TelegramError

from steward.framework.text import markdown as md_to_html
from steward.helpers.thinking import random_phrase

T = TypeVar("T")

logger = logging.getLogger(__name__)

_DEFAULT_MIN_INTERVAL = 1.5  # seconds between edits during streaming
_TYPING_REFRESH = 4.0  # seconds between chat-action pings (TG expires after ~5s)
_TG_TEXT_LIMIT = 4096
_PLACEHOLDER_SUFFIX = "…"


def _retry_seconds(error: RetryAfter) -> float:
    delay = error.retry_after
    return delay.total_seconds() if hasattr(delay, "total_seconds") else float(delay)


def _strip_trailing_dots(text: str) -> str:
    return text.rstrip("…").rstrip(".").rstrip()


async def send_thinking_placeholder(target: Message, placeholder: str | None = None) -> Message:
    if placeholder is None:
        placeholder = random_phrase()
    base = _strip_trailing_dots(placeholder) or placeholder
    return await target.reply_text(
        f"<i>{html.escape(base + _PLACEHOLDER_SUFFIX)}</i>",
        parse_mode=ParseMode.HTML,
    )


async def _typing_progress(bot_message: Message, stop: asyncio.Event) -> None:
    """Keep a 'typing…' chat action alive until `stop` is set.

    Telegram's chat-action API is the canonical way to signal a long-running
    operation: each call expires after ~5s, so we refresh every 4s. Unlike
    `editMessageText`, it's not subject to per-message flood limits.
    """
    bot = bot_message.get_bot()
    chat_id = bot_message.chat_id
    while not stop.is_set():
        try:
            await bot.send_chat_action(
                chat_id=chat_id, action=ChatAction.TYPING,
                message_thread_id=bot_message.message_thread_id if bot_message.is_topic_message else None,
            )
        except RetryAfter as e:
            try:
                await asyncio.wait_for(stop.wait(), timeout=_retry_seconds(e))
                return
            except asyncio.TimeoutError:
                continue
        except Exception as e:
            logger.debug("typing chat action failed: %s", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=_TYPING_REFRESH)
            return
        except asyncio.TimeoutError:
            pass


@asynccontextmanager
async def typing_status(message: Message):
    stop = asyncio.Event()
    task = asyncio.create_task(_typing_progress(message, stop))
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


_STATUS_DELAY = 1.5
_FIRST_TEXT_DELAY = 0.3


class ReplyProgress:
    """One writer for waiting, partial output and the final Telegram message."""

    def __init__(self, target):
        self.target = target
        self.message = None
        self.status = None
        self.partial = ""
        self.finished = False
        self.publish_error: Callable[[], str | None] = lambda: None
        self._retry_at = 0.0
        self._stop = asyncio.Event()
        self._first_text = asyncio.Event()
        self._worker = asyncio.create_task(self._updates())

    def preview(self, text):
        self.partial = text[:_TG_TEXT_LIMIT]
        self._first_text.set()

    async def _updates(self):
        # A short answer can finish before we make even one Telegram request.
        try:
            await asyncio.wait_for(self._first_text.wait(), timeout=_STATUS_DELAY)
        except TimeoutError:
            pass
        else:
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=_FIRST_TEXT_DELAY)
                return
            except TimeoutError:
                pass
        previous = None
        generic = random_phrase()
        while not self._stop.is_set():
            phrase = _strip_trailing_dots(self.status or generic)
            text = self.partial or f"<i>{html.escape(phrase)}…</i>"
            mode = None if self.partial else ParseMode.HTML
            delay = _DEFAULT_MIN_INTERVAL
            if (text, mode) != previous:
                try:
                    if self.message is None:
                        self.message = await self.target.reply_text(text, parse_mode=mode)
                    else:
                        await self.message.edit_text(text, parse_mode=mode)
                    previous = (text, mode)
                except RetryAfter as exc:
                    retry = _retry_seconds(exc)
                    self._retry_at = monotonic() + retry
                    delay = max(delay, retry)
                except Exception:
                    logger.debug("Could not update waiting message", exc_info=True)
                    return
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def stop(self):
        # Let any in-flight edit finish before the final edit. Never cancel a send mid-flight.
        self._stop.set()
        self._first_text.set()
        await asyncio.shield(self._worker)

    async def _remove_status(self):
        if self.message is not None and not self.finished:
            try:
                await self.message.delete()
            except Exception:
                logger.debug("Could not remove waiting message", exc_info=True)
            self.message = None

    async def discard(self):
        await self.stop()
        await self._remove_status()
        self.finished = True

    async def _wait_retry(self):
        remaining = self._retry_at - monotonic()
        if remaining > 0:
            await asyncio.sleep(remaining)

    async def finish_photo(self, report):
        return await self.finish_image(report.png, caption=report.text, fallback=report.fallback or report.text)

    async def finish_image(self, image, *, caption=None, fallback):
        """Keep the original reply and topic when replacing a waiting message with a photo."""
        await self.stop()
        if image:
            for _ in range(3):
                await self._wait_retry()
                if error := self.publish_error():
                    return await self.finish(error)
                try:
                    if self.message is None:
                        self.message = await self.target.reply_photo(photo=image, caption=caption)
                    else:
                        await self.message.edit_media(media=InputMediaPhoto(image, caption=caption))
                    self.finished = True
                    return self.message
                except RetryAfter as exc:
                    self._retry_at = monotonic() + _retry_seconds(exc)
                except BadRequest:
                    if self.message is None:
                        break
                    await self._remove_status()
                except TelegramError:
                    logger.debug("Could not send photo", exc_info=True)
                    break
        return await self.finish(fallback)

    async def finish(self, text, *, markdown=False, keyboard=None):
        await self.stop()
        text = text[:_TG_TEXT_LIMIT]
        markup = keyboard.to_markup() if keyboard else None

        async def write(body, mode):
            if self.message is None:
                self.message = await self.target.reply_text(body, parse_mode=mode, reply_markup=markup)
            else:
                await self.message.edit_text(body, parse_mode=mode, reply_markup=markup)

        for attempt in range(3):
            await self._wait_retry()
            # Access may change while a status edit or Telegram retry is pending.
            if error := self.publish_error():
                text, markdown, markup = error, False, None
            try:
                await write(md_to_html(text) if markdown else text, ParseMode.HTML if markdown else None)
                break
            except RetryAfter as exc:
                if attempt == 2:
                    raise
                self._retry_at = monotonic() + _retry_seconds(exc)
            except BadRequest as exc:
                if "not modified" in str(exc).lower():
                    break
                if attempt == 2:
                    raise
                if markdown:
                    markdown = False
                elif self.message is not None:
                    self.message = None  # The placeholder may have been deleted.
                else:
                    raise
        self.finished = True
        return self.message


@asynccontextmanager
async def reply_progress(target):
    async with typing_status(target):
        progress = ReplyProgress(target)
        try:
            yield progress
        finally:
            if not progress.finished:
                await progress.discard()


async def stream_reply(target, chunks, *, progress=None) -> Message:
    """Stream standalone or continue the agent's existing waiting message."""
    if progress is None:
        async with reply_progress(target) as reply:
            return await stream_reply(target, chunks, progress=reply)
    text = ""
    try:
        if inspect.isawaitable(chunks):
            chunks = await chunks
        async for chunk in chunks:
            if chunk:
                text += chunk
                progress.preview(text)
    except Exception:
        await progress.finish(text or "⚠️ Что-то пошло не так, попробуй ещё раз")
        raise
    return await progress.finish(text or "(пусто)", markdown=True)


async def edit_with_animated_status(
    target: Message,
    work: Awaitable[T],
    renderer: Callable[[T | Exception], tuple[str, Any, bool]],
    *,
    placeholder: str | None = None,
) -> Message:
    """Send a placeholder reply with animated dots while `work` runs, then
    edit that same message in place with whatever `renderer(result)` returns.

    `renderer` is invoked with either the awaited value or the raised
    Exception, and must return `(text, keyboard, is_html)`. `keyboard` may be
    None or any object exposing `.to_markup()` (e.g. framework `Keyboard`).
    """
    bot_message = await send_thinking_placeholder(target, placeholder)

    result: T | Exception
    async with typing_status(bot_message):
        try:
            result = await work
        except Exception as e:
            result = e

    text, keyboard, is_html = renderer(result)
    markup = keyboard.to_markup() if keyboard is not None else None
    parse_mode = ParseMode.HTML if is_html else None
    try:
        await bot_message.edit_text(text, reply_markup=markup, parse_mode=parse_mode)
    except RetryAfter as e:
        await asyncio.sleep(_retry_seconds(e))
        try:
            await bot_message.edit_text(text, reply_markup=markup, parse_mode=parse_mode)
        except BadRequest as e2:
            logger.warning("status edit retry failed: %s", e2)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            logger.warning("status edit BadRequest: %s", e)
    return bot_message
