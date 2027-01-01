"""Primary OpenAI Responses provider. An exhausted key pool yields no answer."""

import asyncio
import base64
import json
import logging
import re
from contextlib import aclosing
from contextvars import ContextVar
from itertools import count
from os import environ
from time import monotonic
from typing import AsyncIterator

from openai import AsyncOpenAI

from steward.helpers.ai_usage import Call
from steward.helpers.limiter import Duration, check_limit

logger = logging.getLogger(__name__)
generation_id = ContextVar("generation_id", default="-")
_requests = count()
_rate_limited_until: dict[str, float] = {}
REASONING_EFFORT = "high"


def configured_model():
    return environ.get("OPENAI_MODEL") or "gpt-6.3-astra"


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
    timeout=None, max_tokens=None, stream=False, reasoning_effort=None, verify_search=False,
) -> AsyncIterator[str]:
    options = {"reasoning": {"effort": reasoning_effort}} if reasoning_effort else {}
    if max_tokens is not None:
        # Responses counts reasoning tokens in the output budget, even for YES/NO.
        options["max_output_tokens"] = max(128, max_tokens)
    async with aclosing(_request(
        user_id, _response_input(messages), system_prompt, timeout, stream, web_search=web_search,
        verify_search=verify_search, **options,
    )) as parts:
        async for part in parts:
            yield part


def _agent_prompt(payload, shared_prompt):
    # Keep the changing clock in top-level instructions, outside the cached prefix.
    mode = environ.get("OPENAI_AGENT_CACHE", "30m").strip().lower() or "30m"
    if mode not in {"30m", "12h", "off"} or not re.fullmatch(
        r"gpt-(?:6\.3-astra|6\.2-(?:sol|astra))(?:-\d{4}-\d{2}-\d{2})?",
        payload["model"],
    ):
        payload["instructions"] = shared_prompt + "\n" + payload["instructions"]
        return
    block = {"type": "input_text", "text": shared_prompt}
    options = {"mode": "explicit"}
    if mode != "off":
        block["prompt_cache_breakpoint"] = {"mode": "explicit"}
        options["ttl"] = mode
    # extra_body also works with SDKs predating prompt_cache_options.
    payload["extra_body"] = {"prompt_cache_options": options}
    payload["input"] = [{"role": "developer", "content": [block]}, *payload["input"]]


def _log_cache_usage(response):
    usage = getattr(response, "usage", None)
    if usage:
        details = getattr(usage, "input_tokens_details", None)
        logger.info("OpenAI agent input_tokens=%s cached_tokens=%s cache_write_tokens=%s",
                    usage.input_tokens, getattr(details, "cached_tokens", None),
                    getattr(details, "cache_write_tokens", None))


def _answer_text(response):
    return "".join(
        part.text if part.type == "output_text" else part.refusal
        for item in response.output if item.type == "message" and getattr(item, "phase", None) != "commentary"
        for part in item.content if part.type in ("output_text", "refusal")
    )


def _web_answer(response):
    searches = [item for item in response.output if item.type == "web_search_call"]
    if response.status != "completed" or not any(item.status == "completed" for item in searches):
        logger.warning("OpenAI returned no completed web search (calls=%d, generation=%s)", len(searches), generation_id.get())
        raise ValueError("Missing web search")
    answer = _answer_text(response)
    if not answer.strip():
        raise ValueError("Empty web search answer")
    logger.info("OpenAI web search completed (calls=%d, generation=%s)", len(searches), generation_id.get())
    return answer


async def _request(user_id, items, instructions, timeout, stream=False, functions=False,
                   shared_prompt="", web_search=False, verify_search=False, **options):
    keys = configured_keys()
    if not keys:
        return
    check_limit("openai_total", 30, Duration.MINUTE)
    check_limit("openai_per_user", 10, 20 * Duration.SECOND, name=user_id)
    payload = {
        "model": configured_model(),
        "input": items,
        "instructions": instructions,
        "store": False,
        "reasoning": {"effort": REASONING_EFFORT},
        **options,
    }
    if shared_prompt:
        _agent_prompt(payload, shared_prompt)
    if web_search:
        payload.update(tools=[{"type": "web_search"}], tool_choice="required")
    operation = "agent" if functions else "search" if web_search else "text"
    ttl = payload.get("extra_body", {}).get("prompt_cache_options", {}).get("ttl", "")
    start = next(_requests) % len(keys)
    rotated = keys[start:] + keys[:start]
    now = monotonic()
    # Prefer healthy keys, retaining the others as a last resort.
    for key in sorted(rotated, key=lambda k: _rate_limited_until.get(k, 0) > now):
        emitted = False
        try:
            with Call("openai", payload["model"], operation, user_id, ttl=ttl, slot=keys.index(key) + 1) as call:
                async with AsyncOpenAI(
                    api_key=key, base_url="https://api.openai.com/v1",
                    timeout=timeout if timeout is not None else (120.0 if web_search else 60.0), max_retries=0,
                ) as client:
                    if stream:
                        events = await client.responses.create(**payload, stream=True)
                        async with events:
                            commentary = set()
                            async for event in events:
                                if event.type == "response.output_item.added" and getattr(event.item, "phase", None) == "commentary":
                                    commentary.add(event.output_index)
                                elif event.type in ("response.output_text.delta", "response.refusal.delta") and event.delta:
                                    # Keep the online fallback available until the search is confirmed.
                                    if web_search or getattr(event, "output_index", None) in commentary:
                                        continue
                                    emitted = True
                                    yield event.delta
                                elif event.type in ("response.completed", "response.incomplete", "response.failed"):
                                    call.response = event.response
                                    if event.type != "response.completed":
                                        raise ValueError("Incomplete OpenAI stream")
                                    if web_search:
                                        yield _web_answer(event.response)
                                        return
                                    if functions:
                                        if event.response.status != "completed":
                                            raise ValueError("Incomplete agent response")
                                        _log_cache_usage(event.response)
                                        yield event.response
                                    if functions or emitted:
                                        return
                        raise ValueError("Incomplete or empty OpenAI stream")

                    async with asyncio.timeout(timeout):
                        response = call.response = await client.responses.create(**payload)
                    if response.status != "completed":
                        if verify_search:
                            logger.warning("Incomplete search response generation=%s reason=%s", generation_id.get(),
                                           getattr(response.incomplete_details, "reason", None))
                        raise ValueError("Incomplete OpenAI response")
                    if functions:
                        _log_cache_usage(response)
                        yield response
                        return
                    if verify_search:
                        yield _web_answer(response)
                        return
                    text = response.output_text or "".join(
                        part.refusal for item in response.output if item.type == "message"
                        for part in item.content if part.type == "refusal"
                    )
                    if not text.strip():
                        raise ValueError("Empty OpenAI response")
        except Exception as error:
            # API errors can echo the rejected credential. Log only their type/status.
            status = getattr(error, "status_code", None)
            if status == 429:
                _rate_limited_until[key] = monotonic() + 60
            logger.warning("OpenAI request failed (%s, status=%s, partial=%s, web_search=%s, functions=%s, generation=%s)",
                           type(error).__name__, status, emitted, web_search, functions, generation_id.get())
            if emitted:
                return
            continue
        yield text
        return


def function_schema(name, description, properties):
    return {
        "type": "function", "name": name, "description": description, "strict": True,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False},
    }


class FunctionSession:
    """One stateless Responses conversation per Telegram request."""

    def __init__(self, user_id, messages, *, shared_prompt=""):
        self.shared_prompt = shared_prompt
        self.previous_tools = []
        self.user_id = user_id
        self.items = _response_input(messages)

    async def next_call(self, instructions, tools, preview=None, *, required=False):
        # Keep the prefix stable for an answer-only turn. Both the API and router disable calls.
        if tools:
            self.previous_tools = tools
        response = None
        text = ""
        async with aclosing(_request(
            self.user_id, self.items, instructions, timeout=90, functions=True, stream=preview is not None,
            shared_prompt=self.shared_prompt, tools=self.previous_tools,
            tool_choice=("required" if required else "auto") if tools else "none", parallel_tool_calls=False,
            include=["reasoning.encrypted_content"],
        )) as parts:
            async for part in parts:
                if isinstance(part, str):
                    text += part
                    preview(text)
                else:
                    response = part
        if response is None:
            if text.strip():
                return "answer", {"text": text}
            raise RuntimeError("OpenAI unavailable")
        calls = [item for item in response.output if item.type == "function_call"]
        if not calls:
            answer = _answer_text(response) or text
            if not answer.strip():
                raise ValueError("Empty agent response")
            return "answer", {"text": answer}
        if len(calls) != 1 or not calls[0].call_id or calls[0].status not in (None, "completed"):
            raise ValueError("Expected one function call")
        call = calls[0]
        args = json.loads(call.arguments)
        if not isinstance(args, dict):
            raise ValueError("Expected named arguments")
        self.items.extend(item.to_dict() for item in response.output)
        self.call_id = call.call_id
        return call.name, args

    def observe(self, observation):
        if isinstance(observation, list):
            observation = _response_input([("user", observation)])[0]["content"]
        self.items.append({"type": "function_call_output", "call_id": self.call_id, "output": observation})


async def generate_image(prompt: str, reference: bytes | list[bytes] | None = None) -> bytes | None:
    """One image per explicit request. Only retry a rejected key, never a timed-out job."""
    keys = configured_keys()
    if not keys:
        return None
    start = next(_requests) % len(keys)
    options = dict(model=environ.get("OPENAI_IMAGE_MODEL") or "gpt-image-2.5-sunburst",
                   prompt=prompt, n=1, size="1024x1024")
    for key in keys[start:] + keys[:start]:
        try:
            with Call("openai", options["model"], "image_edit" if reference else "image", slot=keys.index(key) + 1) as call:
                async with AsyncOpenAI(
                    api_key=key, base_url="https://api.openai.com/v1", timeout=150.0, max_retries=0,
                ) as client:
                    if reference is None:
                        result = await client.images.generate(**options)
                    else:
                        files = ([(f"source{i}.jpg", data, "image/jpeg") for i, data in enumerate(reference)]
                                 if isinstance(reference, list) else ("source.jpg", reference, "image/jpeg"))
                        result = await client.images.edit(image=files, **options)
                    call.response = result
                    return base64.b64decode(result.data[0].b64_json, validate=True)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            logger.warning("Image request failed (%s, status=%s)", type(exc).__name__, status)
            if status not in (401, 403, 429):
                break
    return None


async def transcribe_mp3(audio: bytes) -> str | None:
    """Return None on provider failure so the caller can use the existing STT pool."""
    keys = configured_keys()
    if not keys:
        return None
    start = next(_requests) % len(keys)
    for key in keys[start:] + keys[:start]:
        try:
            with Call("openai", "gpt-transcribe", "transcribe", slot=keys.index(key) + 1) as call:
                async with AsyncOpenAI(
                    api_key=key, base_url="https://api.openai.com/v1", timeout=20, max_retries=0,
                ) as client:
                    result = await client.audio.transcriptions.create(
                        model="gpt-transcribe", file=("clip.mp3", audio, "audio/mpeg"),
                    )
                    call.response = result
                    return result.text.strip()
        except Exception as error:
            logger.warning("OpenAI transcription failed (%s)", type(error).__name__)
    return None
