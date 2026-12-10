"""Primary OpenAI Responses provider. An exhausted key pool yields no answer."""

import asyncio
import logging
import re
from itertools import count
from os import environ
from typing import AsyncIterator

from openai import AsyncOpenAI

from steward.helpers.limiter import Duration, check_limit

logger = logging.getLogger(__name__)
_requests = count()


def configured_keys() -> tuple[str, ...]:
    numbered = sorted(
        (int(match[1]), value)
        for name, value in environ.items()
        if (match := re.fullmatch(r"OPENAI_API_KEY([1-9][0-9]*)", name))
    )
    values = [value for _, value in numbered]
    values.append(environ.get("OPENAI_API_KEY", ""))
    values.extend(environ.get("OPENAI_API_KEYS", "").split(","))
    return tuple(dict.fromkeys(value.strip() for value in values if value.strip()))


def _response_input(messages):
    items = []
    for role, content in messages:
        if isinstance(content, list):
            parts = []
            for part in content:
                if part["type"] == "image_url":
                    image = part["image_url"]
                    parts.append({"type": "input_image", "image_url": image["url"],
                                  "detail": image.get("detail", "auto")})
                else:
                    parts.append({"type": "input_text", "text": part["text"]})
            content = parts
        items.append({"role": role, "content": content})
    return items


async def openai_parts(
    user_id, messages, system_prompt="", *, web_search=False,
    timeout=None, max_tokens=None, stream=False,
) -> AsyncIterator[str]:
    keys = configured_keys()
    if not keys:
        return
    check_limit("openai_total", 30, Duration.MINUTE)
    check_limit("openai_per_user", 10, 20 * Duration.SECOND, name=user_id)
    payload = {
        "model": environ.get("OPENAI_MODEL") or "gpt-6.2-sol",
        "input": _response_input(messages),
        "instructions": system_prompt,
        "store": False,
        "reasoning": {"effort": "low"},
    }
    if web_search:
        payload.update(tools=[{"type": "web_search"}], tool_choice="required")
    if max_tokens is not None:
        # Responses counts reasoning tokens in the output budget, even for YES/NO.
        payload["max_output_tokens"] = max(128, max_tokens)
    start = next(_requests) % len(keys)
    for key in keys[start:] + keys[:start]:
        emitted = False
        try:
            async with AsyncOpenAI(
                api_key=key, base_url="https://api.openai.com/v1",
                timeout=timeout if timeout is not None else 30.0, max_retries=0,
            ) as client:
                if stream:
                    events = await client.responses.create(**payload, stream=True)
                    async with events:
                        async for event in events:
                            if event.type in ("response.output_text.delta", "response.refusal.delta") and event.delta:
                                emitted = True
                                yield event.delta
                            elif event.type == "response.completed" and emitted:
                                return
                    raise ValueError("Incomplete or empty OpenAI stream")

                async with asyncio.timeout(timeout):
                    response = await client.responses.create(**payload)
                if response.status != "completed":
                    raise ValueError("Incomplete OpenAI response")
                text = response.output_text or "".join(
                    part.refusal for item in response.output if item.type == "message"
                    for part in item.content if part.type == "refusal"
                )
                if not text.strip():
                    raise ValueError("Empty OpenAI response")
        except Exception as error:
            # API errors can echo the rejected credential. Log only their type/status.
            logger.warning("OpenAI request failed (%s, status=%s, partial=%s)",
                           type(error).__name__, getattr(error, "status_code", None), emitted)
            if emitted:
                return
            continue
        yield text
        return
