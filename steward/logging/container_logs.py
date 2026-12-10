"""Receive this Compose project's container logs and serve bounded snapshots."""

import hashlib
import json
import logging
import re
import socket
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4

from steward.logging import web_log

SERVICES = ("bot", "telegram-api", "caddy", "victoriametrics", "flaresolverr", "fuck-renderer")
LOG_DIRECTORY = Path("container-logs")
SYSLOG_PORT = 1514
_FILE_SIZE = 2 * 1024 * 1024
_MESSAGE_LIMIT = 8192
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SECRETS = re.compile(
    r"(?i)(\b(?:bearer|basic)\s+)[^\s,;\"]+"
    r"|(?:sk-[a-zA-Z0-9_-]{16,}|\d{6,}:[a-zA-Z0-9_-]{25,})"
    r"|([?&](?:access_token|token|key|api_key|password|signature|sig)=)[^\s&#\"]+"
)
_LEGACY_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+")


def clean_message(message: str) -> str:
    message = _ANSI.sub("", message)
    message = _SECRETS.sub(lambda match: (match[1] or match[2] or "") + "<скрыто>", message)
    if len(message) > _MESSAGE_LIMIT:
        return message[:_MESSAGE_LIMIT] + "…"
    return message


def parse_packet(data: bytes) -> dict | None:
    header = data.decode("utf-8", errors="replace").rstrip("\r\n").split(" ", 7)
    if len(header) != 8:
        return None
    priority, timestamp, _, service, _, message_id, structured, message = header
    if (not re.fullmatch(r"<\d{1,3}>1", priority) or service not in SERVICES
            or message_id != service or structured != "-"):
        return None
    try:
        sent = datetime.fromisoformat(timestamp)
        if sent.tzinfo is None:
            return None
    except ValueError:
        return None
    return {
        "id": uuid4().hex,
        "timestamp": sent.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "container": service,
        "message": clean_message(message),
    }


def _legacy_events(limit: int) -> list[dict]:
    try:
        tail = web_log.read_tail(limit)
    except FileNotFoundError:
        return []
    events = []
    for line in tail.splitlines():
        if match := _LEGACY_TIMESTAMP.match(line):
            stamp = datetime.fromisoformat(match[0]).replace(tzinfo=timezone.utc)
            events.append({
                "id": hashlib.sha256(line.encode()).hexdigest(),
                "timestamp": stamp.isoformat(timespec="microseconds"), "container": "bot",
                "message": clean_message(line),
            })
        elif events:
            events[-1]["message"] = clean_message(events[-1]["message"] + "\n" + line)
    return events


def read_events(service: str, limit: int) -> list[dict]:
    names = SERVICES if service == "all" else (service,)
    events = []
    for name in names:
        if name not in SERVICES:
            raise ValueError("Unknown log container")
        path = LOG_DIRECTORY / f"{name}.jsonl"
        try:
            tail = web_log.read_tail(limit, path=path)
        except FileNotFoundError:
            if name == "bot":
                events.extend(_legacy_events(limit))
            continue
        for line in tail.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (isinstance(event, dict) and event.get("container") == name
                    and all(isinstance(event.get(key), str) for key in ("id", "timestamp", "message"))):
                events.append(event)

    result = []
    remaining = web_log.TAIL_BYTES
    for event in reversed(sorted(events, key=lambda event: event["timestamp"])[-limit:]):
        remaining -= len(event["message"].encode()) + 256
        if remaining < 0:
            break
        result.append(event)
    return list(reversed(result))


def receive_logs(receiver: socket.socket, directory: Path) -> None:
    with ExitStack() as stack:
        writers = {}
        for service in SERVICES:
            target = stack.enter_context(closing(RotatingFileHandler(
                directory / f"{service}.jsonl", maxBytes=_FILE_SIZE, backupCount=1,
                encoding="utf-8", delay=True,
            )))
            writer = logging.Logger(service, level=logging.INFO)
            writer.addHandler(target)
            writers[service] = writer
        while True:
            event = parse_packet(receiver.recv(65535))
            if event:
                writers[event["container"]].info(json.dumps(event, ensure_ascii=False))


def main() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        receiver.bind(("0.0.0.0", SYSLOG_PORT))
        receive_logs(receiver, LOG_DIRECTORY)


if __name__ == "__main__":
    main()
