"""A bounded copy of the bot's Python logs for the admin API."""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_PATH = Path("data/logs/bot.log")
TAIL_BYTES = 256 * 1024
MAX_LINES = 500


class _WebLogFormatter(logging.Formatter):
    def __init__(self, token: str):
        super().__init__("%(asctime)s [%(name)s] %(levelname)s %(message)s")
        self.token = token

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if self.token:
            message = message.replace(self.token, "<censored token>")
        if len(message) > 8192:
            message = message[:8192] + "…"
        return message


def enable_web_log(token: str) -> None:
    LOG_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=1, encoding="utf-8")
    handler.setFormatter(_WebLogFormatter(token))
    logging.getLogger().addHandler(handler)


def read_tail(limit: int, *, path: Path | None = None) -> str:
    filename = LOG_PATH if path is None else path
    remaining = TAIL_BYTES
    lines = []
    current_stat = None
    for path in (filename, filename.with_name(filename.name + ".1")):
        try:
            stream = path.open("rb")
        except FileNotFoundError:
            continue
        with stream:
            stat = os.fstat(stream.fileno())
            if current_stat is not None and os.path.samestat(current_stat, stat):
                break  # The current file rotated between the two opens.
            current_stat = stat
            offset = max(0, stat.st_size - remaining)
            partial_line = False
            if offset:
                stream.seek(offset - 1)
                partial_line = stream.read(1) != b"\n"
            data = stream.read(stat.st_size - offset)
        remaining -= len(data)
        if partial_line:
            data = data.partition(b"\n")[2]
        lines = data.splitlines(keepends=True) + lines
        if len(lines) >= limit or not remaining:
            break
    if current_stat is None:
        raise FileNotFoundError(filename)
    return b"".join(lines[-limit:]).decode("utf-8", errors="replace")
