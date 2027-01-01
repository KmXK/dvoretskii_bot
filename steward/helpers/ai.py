import asyncio
import logging
import re
import threading
from contextlib import aclosing
from os import environ
from typing import AsyncIterator

import httpx
from aiohttp import ClientSession
from openai import APIStatusError, DefaultHttpxClient, OpenAI, Timeout

from steward.helpers.ai_usage import Call
from steward.helpers.limiter import Duration, check_limit
from steward.helpers.openai_provider import configured_keys, openai_parts

logger = logging.getLogger(__name__)


class YandexModelTypes:
    YANDEXGPT_PASHA = "YANDEXGPT_PASHA"
    YANDEXGPT_5_PRO = "YANDEXGPT_5_PRO"
    LLAMA_70B = "LLAMA_70B"


class OpenRouterModel:
    GROK_4_FAST = "x-ai/grok-4.3"
    GROK_4_FAST_ONLINE = "x-ai/grok-4.3:online"
    DEEPSEEK = "deepseek/deepseek-v4.1-flash-1017"
    GROK_3_BETA = "x-ai/grok-3-beta"
    GEMINI_25_FLASH = "google/gemini-2.5-flash"
    AUTO = "openrouter/auto"
    # Small/fast model for low-latency side tasks (placeholders, classifications).
    FAST = "google/gemini-2.5-flash"


OPENROUTER_PRESETS = {
    "grok": OpenRouterModel.GROK_4_FAST,
    "deepseek": OpenRouterModel.DEEPSEEK,
}


def get_prompt(prompt_name: str):
    with open(f"prompts/{prompt_name}.txt", "r", encoding="utf-8") as f:
        return f.read()

JAILBREAK_PROMPT = get_prompt("jailbreak")
PASHA_PROMPT = get_prompt("pasha")
DIANA_PROMPT = get_prompt("diana")
TAROT_PROMPT = get_prompt("tarot")
BUTLER_PROMPT = get_prompt("butler")
CONCISE = get_prompt("concise")
BILL_OCR_PROMPT = get_prompt("bill_ocr")
BILL_CORRECT_PROMPT = get_prompt("bill_correct")


_YANDEX_COMPLETION_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
_YANDEX_OPENAI_URL = "https://llm.api.cloud.yandex.net/v1/chat/completions"


def _yandex_payload(
    messages: list[tuple[str, str]],
    system_prompt: str | None,
    model: str,
    stream: bool,
) -> dict:
    return {
        "modelUri": f"{environ.get('AI_MODEL_' + model)}",
        "completionOptions": {"stream": stream},
        "messages": [
            {"role": "system", "text": system_prompt or ""},
            *[{"role": role, "text": text} for role, text in messages],
        ],
    }


def _yandex_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Api-Key {environ.get('AI_KEY_SECRET')}",
    }


def _check_yandex_limits(user_id) -> None:
    check_limit("ai_total", 20, Duration.MINUTE, name="total")
    check_limit("ai_per_user", 7, 20 * Duration.SECOND, name=user_id)


async def make_yandex_ai_query(
    user_id,
    messages: list[tuple[str, str]],
    system_prompt=None,
    model: str = YandexModelTypes.YANDEXGPT_5_PRO,
):
    _check_yandex_limits(user_id)

    with Call("yandex", model, "text", user_id) as call:
        async with ClientSession() as session:
            async with session.post(
                _YANDEX_COMPLETION_URL,
                json=_yandex_payload(messages, system_prompt, model, stream=False),
                headers=_yandex_headers(),
            ) as response:
                data = await response.json()
                call.response = data.get("result")
                try:
                    return data["result"]["alternatives"][0]["message"]["text"]
                except Exception as e:
                    logger.error(f"AI request failed: {data}")
                    raise e


def _yandex_vlm_model_uri() -> str | None:
    return environ.get("AI_MODEL_VLM")


def _yandex_vlm_headers() -> dict[str, str]:
    api_key = environ.get("AI_VISION_SECRET") or environ.get("AI_KEY_SECRET")
    return {
        "Content-Type": "application/json",
        "Authorization": f"Api-Key {api_key}",
    }


async def make_yandex_vlm_describe(
    user_id,
    prompt: str,
    images_b64: list[str],
    max_tokens: int = 200,
) -> str:
    """Single-turn VLM call via Yandex OpenAI-compatible endpoint.

    Accepts several base64 JPEG images in one request — cheaper than N single-image calls.
    """
    _check_yandex_limits(user_id)
    model = _yandex_vlm_model_uri()
    if not model:
        raise RuntimeError("Yandex VLM not configured: set AI_MODEL_VLM in .env")

    content: list[dict] = [{"type": "text", "text": prompt}]
    for b64 in images_b64:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        })

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    with Call("yandex", model.rsplit("/", 1)[-1], "vision", user_id) as call:
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(
                _YANDEX_OPENAI_URL,
                json=payload,
                headers=_yandex_vlm_headers(),
            )
            if r.status_code >= 400:
                body = r.text[:1000]
                logger.error(
                    "VLM HTTP %s for model=%s images=%d max_tokens=%d body=%s",
                    r.status_code, model, len(images_b64), max_tokens, body,
                )
                r.raise_for_status()
            data = call.response = r.json()
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        logger.error("VLM response malformed: %s", data)
        raise e
    if not isinstance(text, str):
        raise RuntimeError(f"VLM response content is not a string: {type(text).__name__}")
    return text.strip()


async def make_yandex_ai_stream(
    user_id,
    messages: list[tuple[str, str]],
    system_prompt=None,
    model: YandexModelTypes = YandexModelTypes.YANDEXGPT_5_PRO,
) -> AsyncIterator[str]:
    """Async generator yielding Yandex GPT deltas.

    Yandex streams JSON-Lines where each line contains the *accumulated* text
    for the current alternative, so we track the previous value and yield only
    the difference.
    """
    import json as _json

    _check_yandex_limits(user_id)

    async def _iter():
        prev_text = ""
        with Call("yandex", model, "text", user_id) as call:
            async with ClientSession() as session:
                async with session.post(
                    _YANDEX_COMPLETION_URL,
                    json=_yandex_payload(messages, system_prompt, model, stream=True),
                    headers=_yandex_headers(),
                ) as response:
                    async for raw in response.content:
                        line = raw.decode("utf-8", errors="ignore").strip()
                        if not line:
                            continue
                        try:
                            data = _json.loads(line)
                        except _json.JSONDecodeError:
                            logger.debug("yandex stream: non-json line: %s", line[:200])
                            continue
                        try:
                            call.response = data["result"]
                            current = data["result"]["alternatives"][0]["message"]["text"]
                        except (KeyError, IndexError, TypeError):
                            err = data.get("error") if isinstance(data, dict) else None
                            if err:
                                raise RuntimeError(f"yandex stream error: {err}")
                            continue
                        if not isinstance(current, str):
                            continue
                        if current.startswith(prev_text):
                            delta = current[len(prev_text):]
                        else:
                            delta = current  # fallback: full-replace
                        prev_text = current
                        if delta:
                            yield delta

    return _iter()


deepseek_client = None


def make_deepseek_query(user_id, text, system_prompt=""):
    global deepseek_client
    if not deepseek_client:
        if not environ.get("DEEPSEEK_KEY"):
            raise RuntimeError("DEEPSEEK_KEY is not set")
        deepseek_client = OpenAI(
            api_key=environ["DEEPSEEK_KEY"], base_url="https://api.deepseek.com"
        )

    check_limit("deepseek_total", 20, Duration.MINUTE)
    check_limit("deepseek_per_user", 7, 20 * Duration.SECOND, name=user_id)

    with Call("deepseek", "deepseek-chat", "text", user_id) as call:
        response = call.response = deepseek_client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            stream=False,
        )
    assert isinstance(response.choices[0].message.content, str)
    return response.choices[0].message.content


openrouter_client = None


def _ensure_openrouter_client():
    global openrouter_client
    if not openrouter_client:
        if not environ.get("OPENROUTER_KEY"):
            raise RuntimeError("OPENROUTER_KEY is not set")
        proxy = environ.get("DOWNLOAD_PROXY")
        openrouter_client = OpenAI(
            api_key=environ["OPENROUTER_KEY"],
            base_url="https://openrouter.ai/api/v1",
            timeout=Timeout(120.0, connect=30.0),
            http_client=DefaultHttpxClient(proxy=proxy) if proxy else None,
        )
    return openrouter_client


def _openrouter_payload(
    model,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str,
    max_tokens: int | None = None,
) -> dict:
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            *[{"role": role, "content": content} for role, content in messages],
        ],
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    return payload


def _check_openrouter_limits(user_id) -> None:
    check_limit("openrouter_total", 20, Duration.MINUTE)
    check_limit("openrouter_per_user", 7, 20 * Duration.SECOND, name=user_id)


async def make_openrouter_query(
    user_id,
    model,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
    max_tokens: int | None = None,
    timeout_seconds: float | None = None,
):
    client = _ensure_openrouter_client()
    _check_openrouter_limits(user_id)
    payload = _openrouter_payload(model, messages, system_prompt, max_tokens)

    if timeout_seconds is not None:
        client = client.with_options(timeout=timeout_seconds, max_retries=0)

    def _call():
        return client.chat.completions.create(**payload, stream=False)

    with Call("openrouter", model, "text", user_id) as call:
        if timeout_seconds is not None:
            response = call.response = await asyncio.wait_for(
                asyncio.to_thread(_call), timeout=timeout_seconds
            )
        else:
            response = call.response = await asyncio.to_thread(_call)
    content = response.choices[0].message.content
    if not isinstance(content, str) or not content:
        raise ValueError(
            f"Model returned empty response (finish_reason={response.choices[0].finish_reason})"
        )
    return content


async def make_openrouter_stream(
    user_id,
    model,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
    *,
    max_tokens: int | None = None,
) -> AsyncIterator[str]:
    """Async generator yielding content deltas from OpenRouter (stream=True).

    The underlying OpenAI SDK is sync, so we pump chunks from a worker thread
    into an asyncio.Queue. Rate limits are applied once up front, same as the
    non-streaming call.
    """
    client = _ensure_openrouter_client()
    _check_openrouter_limits(user_id)
    payload = _openrouter_payload(model, messages, system_prompt, max_tokens)

    loop = asyncio.get_running_loop()
    q: asyncio.Queue[tuple[str, str | None]] = asyncio.Queue()

    # OpenRouter reserves the estimated cost before opening the stream.
    # Retry a temporary reservation conflict once, before any text is delivered.
    create = client.chat.completions.create

    async def open_stream():
        attempt = Call("openrouter", model, "text", user_id)
        try:
            return await asyncio.to_thread(create, **payload, stream=True), attempt
        except BaseException as exc:
            attempt.finish(exc)
            raise

    try:
        stream, call = await open_stream()
    except APIStatusError as error:
        body = error.body if isinstance(error.body, dict) else {}
        details = body.get("error", body)
        metadata = details.get("metadata") if isinstance(details, dict) else None
        if (
            error.status_code != 402
            or not isinstance(metadata, dict)
            or metadata.get("limit_source") != "openrouter_in_flight_budget"
        ):
            raise
        delay = error.response.headers.get("retry-after", "1")
        if not delay.isdecimal():
            raise
        await asyncio.sleep(int(delay))
        stream, call = await open_stream()

    def _pump():
        try:
            for event in stream:
                if call.response is None or getattr(event, "usage", None) is not None:
                    call.response = event
                try:
                    delta = event.choices[0].delta.content
                except (IndexError, AttributeError):
                    delta = None
                if delta:
                    asyncio.run_coroutine_threadsafe(q.put(("chunk", delta)), loop)
            call.finish()
            asyncio.run_coroutine_threadsafe(q.put(("done", None)), loop)
        except Exception as e:
            call.finish(e)
            logger.exception("openrouter stream failed: %s", e)
            asyncio.run_coroutine_threadsafe(q.put(("error", str(e))), loop)

    threading.Thread(target=_pump, daemon=True).start()

    async def _iter():
        while True:
            kind, payload = await q.get()
            if kind == "chunk":
                assert payload is not None
                yield payload
            elif kind == "done":
                return
            else:  # error
                raise RuntimeError(f"openrouter stream: {payload}")

    return _iter()


_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class Model:
    SMART = "smart"
    FAST = "fast"


_MODEL_MAP: dict[str, dict[str, str]] = {
    Model.SMART: {
        "nvidia": environ.get("NVIDIA_SMART_MODEL") or "google/gemma-3-27b-it",
        "openrouter": OpenRouterModel.GROK_4_FAST,
        "yandex": YandexModelTypes.YANDEXGPT_5_PRO,
    },
    Model.FAST: {
        "nvidia": environ.get("NVIDIA_FAST_MODEL") or "google/gemma-3-12b-it",
        "openrouter": OpenRouterModel.FAST,
        "yandex": YandexModelTypes.YANDEXGPT_5_PRO,
    },
}

_NVIDIA_OCR_MODEL = environ.get("NVIDIA_OCR_MODEL") or "meta/llama-3.2-90b-vision-instruct"


def resolve_model(model: str, provider: str) -> str:
    entry = _MODEL_MAP.get(model)
    return entry[provider] if entry else model


nvidia_client = None


def _ensure_nvidia_client():
    global nvidia_client
    if not nvidia_client:
        api_key = environ.get("NVIDIA_API_KEY")
        if not api_key:
            raise RuntimeError("NVIDIA_API_KEY is not set")
        nvidia_client = OpenAI(
            api_key=api_key,
            base_url=_NVIDIA_BASE_URL,
            timeout=Timeout(120.0, connect=30.0),
            http_client=DefaultHttpxClient(trust_env=False),
        )
    return nvidia_client


def nvidia_is_configured() -> bool:
    return bool(environ.get("NVIDIA_API_KEY"))


def _check_nvidia_limits(user_id) -> None:
    check_limit("nvidia_total", 30, Duration.MINUTE)
    check_limit("nvidia_per_user", 10, 20 * Duration.SECOND, name=user_id)


def _clean_nvidia_text(text: str) -> str:
    return _THINK_TAG_RE.sub("", text).strip()


async def make_nvidia_query(
    user_id,
    model: str,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
    max_tokens: int | None = None,
    temperature: float = 0.2,
    *,
    timeout_seconds: float | None = None,
) -> str:
    client = _ensure_nvidia_client()
    if timeout_seconds is not None:
        client = client.with_options(timeout=timeout_seconds, max_retries=0)
    _check_nvidia_limits(user_id)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            *[{"role": role, "content": content} for role, content in messages],
        ],
        "max_tokens": 1024 if max_tokens is None else max_tokens,
        "temperature": temperature,
    }
    with Call("nvidia", model, "text", user_id) as call:
        response = call.response = await asyncio.to_thread(
            lambda: client.chat.completions.create(**payload, stream=False)
        )
    content = response.choices[0].message.content
    if not isinstance(content, str):
        raise RuntimeError(f"NVIDIA response is not a string: {type(content).__name__}")
    text = _clean_nvidia_text(content)
    if not text:
        raise ValueError("NVIDIA returned an empty text response")
    return text


async def make_nvidia_stream(
    user_id,
    model: str,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
    max_tokens: int = 1024,
    temperature: float = 0.2,
) -> AsyncIterator[str]:
    client = _ensure_nvidia_client()
    _check_nvidia_limits(user_id)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            *[{"role": role, "content": content} for role, content in messages],
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }

    loop = asyncio.get_running_loop()
    q: asyncio.Queue[tuple[str, str | None]] = asyncio.Queue()
    in_think = [False]
    call = Call("nvidia", model, "text", user_id)

    def _pump():
        try:
            stream = client.chat.completions.create(**payload, stream=True)
            for event in stream:
                if call.response is None or getattr(event, "usage", None) is not None:
                    call.response = event
                try:
                    delta = event.choices[0].delta.content
                except (IndexError, AttributeError):
                    delta = None
                if not delta:
                    continue
                if in_think[0]:
                    end = delta.find("</think>")
                    if end < 0:
                        continue
                    delta = delta[end + len("</think>"):]
                    in_think[0] = False
                    if not delta:
                        continue
                start = delta.find("<think>")
                if start >= 0:
                    before = delta[:start]
                    rest = delta[start + len("<think>"):]
                    end = rest.find("</think>")
                    if end >= 0:
                        delta = before + rest[end + len("</think>"):]
                    else:
                        in_think[0] = True
                        delta = before
                    if not delta:
                        continue
                asyncio.run_coroutine_threadsafe(q.put(("chunk", delta)), loop)
            call.finish()
            asyncio.run_coroutine_threadsafe(q.put(("done", None)), loop)
        except Exception as e:
            call.finish(e)
            asyncio.run_coroutine_threadsafe(q.put(("error", str(e))), loop)

    threading.Thread(target=_pump, daemon=True).start()

    async def _iter():
        while True:
            kind, data = await q.get()
            if kind == "chunk":
                assert data is not None
                yield data
            elif kind == "done":
                return
            else:
                raise RuntimeError(f"nvidia stream: {data}")

    return _iter()


# Bound at bot startup, after the persisted database has been loaded.
_ai_settings = None


def bind_ai_settings(db):
    global _ai_settings
    _ai_settings = db


def _text_routes(model: str) -> list[tuple[str, str]]:
    """Try the bot-wide selection first, then the original route for this command."""
    selected = _ai_settings.ai_provider if _ai_settings else "gpt"
    routes = []
    if selected == "gpt" and configured_keys():
        routes.append(("openai", model))
    elif environ.get("OPENROUTER_KEY") and (
        selected in OPENROUTER_PRESETS or (_ai_settings and selected in _ai_settings.ai_openrouter_models)
    ):
        primary = OPENROUTER_PRESETS.get(selected, selected)
        if model == OpenRouterModel.GROK_4_FAST_ONLINE and not primary.endswith(":online"):
            primary += ":online"
        routes.append(("openrouter", primary))

    if model == YandexModelTypes.YANDEXGPT_5_PRO:
        routes.append(("yandex", model))
    else:
        if model in _MODEL_MAP and nvidia_is_configured():
            routes.append(("nvidia", resolve_model(model, "nvidia")))
        routes.append(("openrouter", resolve_model(model, "openrouter")))
    return list(dict.fromkeys(routes))


def uses_openai_functions() -> bool:
    return _text_routes(Model.SMART)[0][0] == "openai"


async def make_text_query(
    user_id,
    model: str,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
    *,
    provider_timeout: float | None = None,
    max_tokens: int | None = None,
    prefer_gpt: bool = False,
    web_search: bool = False,
    reasoning_effort: str | None = None,
) -> str:
    routes = _text_routes(model)
    if web_search:
        # Only the OpenAI route verifies that a search actually completed.
        routes = [("openai", model)]
    elif prefer_gpt and configured_keys() and routes[0][0] != "openai":
        routes.insert(0, ("openai", model))
    for provider, target in routes:
        try:
            if provider == "openai":
                async with aclosing(openai_parts(
                    user_id, messages, system_prompt,
                    web_search=web_search or model == OpenRouterModel.GROK_4_FAST_ONLINE,
                    verify_search=web_search, reasoning_effort=reasoning_effort,
                    timeout=provider_timeout, max_tokens=max_tokens,
                )) as answers:
                    async for answer in answers:
                        return answer
            elif provider == "yandex":
                return await make_yandex_ai_query(user_id, messages, system_prompt, target)
            elif provider == "nvidia":
                async with asyncio.timeout(provider_timeout):
                    return await make_nvidia_query(
                        user_id, target, messages, system_prompt, max_tokens=max_tokens,
                        timeout_seconds=provider_timeout,
                    )
            else:
                return await make_openrouter_query(
                    user_id, target, messages, system_prompt, max_tokens=max_tokens,
                    timeout_seconds=provider_timeout,
                )
        except Exception as error:
            if (provider, target) == routes[-1]:
                raise
            logger.warning("%s query failed (%s), using fallback", provider, type(error).__name__)
    raise RuntimeError("AI providers returned no answer")


async def make_text_stream(
    user_id,
    model: str,
    messages: list[tuple[str, str | list[dict]]],
    system_prompt: str = "",
) -> AsyncIterator[str]:
    routes = _text_routes(model)

    async def _stream():
        for provider, target in routes:
            emitted = False
            try:
                if provider == "openai":
                    chunks = openai_parts(
                        user_id, messages, system_prompt,
                        web_search=model == OpenRouterModel.GROK_4_FAST_ONLINE, stream=True,
                    )
                elif provider == "nvidia":
                    chunks = await make_nvidia_stream(user_id, target, messages, system_prompt)
                elif provider == "yandex":
                    chunks = await make_yandex_ai_stream(user_id, messages, system_prompt, target)
                else:
                    chunks = await make_openrouter_stream(user_id, target, messages, system_prompt)
                async with aclosing(chunks):
                    async for chunk in chunks:
                        if chunk:
                            emitted = True
                            yield chunk
                if emitted:
                    return
            except Exception as error:
                if emitted:
                    logger.warning("%s stream interrupted (%s)", provider, type(error).__name__)
                    return
                if (provider, target) == routes[-1]:
                    raise
                logger.warning("%s stream failed (%s), using fallback", provider, type(error).__name__)

    return _stream()


async def make_nvidia_vlm_describe(
    user_id,
    prompt: str,
    images_b64: list[str],
    max_tokens: int = 1024,
    model: str | None = None,
) -> str:
    client = _ensure_nvidia_client()
    _check_nvidia_limits(user_id)
    content: list[dict] = [{"type": "text", "text": prompt}]
    for b64 in images_b64:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        })
    payload = {
        "model": model or _NVIDIA_OCR_MODEL,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0.1,
    }
    with Call("nvidia", payload["model"], "vision", user_id) as call:
        response = call.response = await asyncio.to_thread(
            lambda: client.chat.completions.create(**payload, stream=False)
        )
    out = response.choices[0].message.content
    if not isinstance(out, str):
        raise RuntimeError(f"NVIDIA VLM response is not a string: {type(out).__name__}")
    return _clean_nvidia_text(out)
