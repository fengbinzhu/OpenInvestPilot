"""OpenAI-style chat streams and native Anthropic Messages streams."""

import asyncio
import json
import re

from . import accounts, credits, transport
from .settings import PLATFORM, Denied

OUTPUT_LIMIT = 400_000
EFFORT = re.compile(
    r"(?:o1|o3(?:-mini)?|o4-mini|gpt-5(?:-mini|-nano)?)(?:-\d{4}-\d\d-\d\d)?"
)


def request(choice, messages, effort, limit):
    name = choice.model
    vendor = choice.provider
    payload = {"model": name, "messages": messages, "stream": True}
    if vendor == "anthropic":
        payload["system"] = "\n\n".join(
            m["content"] for m in messages if m["role"] == "system"
        )
        payload["messages"] = [m for m in messages if m["role"] != "system"]
        payload["max_tokens"] = 8192
        return "/messages", payload
    # OpenAI-compatible is a wire format, not a promise that every optional
    # generation parameter is implemented. Keep arbitrary endpoints minimal.
    openai = vendor in {PLATFORM, "openai"} and EFFORT.fullmatch(name)
    if effort in {"low", "medium", "high"} and openai:
        payload["reasoning_effort"] = effort
    if (
        vendor in {"openai", "kimi_cn", "kimi_global"}
        or vendor == PLATFORM
        and (limit is not None or openai or name in {"glm-5.3-flash", "qwen4:35b"})
    ):
        payload["stream_options"] = {"include_usage": True}
    if limit is not None:
        payload["max_completion_tokens" if openai else "max_tokens"] = limit
    return "/chat/completions", payload


async def events(reply):
    """Only a protocol end marker counts as success. Bound raw bytes and line size."""
    pending = bytearray()
    async for chunk in transport.chunks(reply, transport.STREAM_LIMIT):
        pending.extend(chunk)
        start = 0
        while (end := pending.find(b"\n", start)) != -1:
            line = pending[start:end].strip()
            start = end + 1
            if line.startswith(b"data:"):
                yield bytes(line[5:]).strip()
        if start:
            del pending[:start]
        if len(pending) > 2_000_000:
            raise Denied("length", 502)
    if pending.startswith(b"data:"):
        yield bytes(pending[5:]).strip()


def counts(source, usage, native=False):
    if not isinstance(source, dict):
        return
    keys = (
        ("input_tokens", "output_tokens")
        if native
        else ("prompt_tokens", "completion_tokens")
    )
    for key, field in zip(keys, ("input", "output"), strict=True):
        value = source.get(key)
        if type(value) is int and 0 <= value <= 100_000_000:
            if native and field == "input":
                for k in ("cache_creation_input_tokens", "cache_read_input_tokens"):
                    cache = source.get(k)
                    if type(cache) is int and 0 <= cache <= 100_000_000:
                        value += cache
            usage[field] = value


def parse(data, native, usage):
    if not native and data == b"[DONE]":
        return None
    try:
        event = json.loads(data)
        if event.get("error") or event.get("type") == "error":
            code = (event.get("error") or {}).get("code")
            reason = {
                401: "unauthorized",
                403: "unauthorized",
                429: "busy",
                "model_not_found": "model_missing",
            }.get(code, "service")
            raise Denied(reason, 502)
        if native:
            kind = event.get("type")
            if kind == "message_stop":
                return None
            if kind == "message_start":
                counts(event["message"].get("usage"), usage, True)
            counts(event.get("usage"), usage, True)
            delta = event.get("delta") or {}
            finish = delta.get("stop_reason")
            if kind == "content_block_start":
                delta = event.get("content_block") or {}
            content = (
                delta.get("text", "")
                if delta.get("type") in {"text_delta", "text"}
                else ""
            )
            hidden = delta.get("thinking", "")
        else:
            counts(event.get("usage"), usage)
            choice = (event.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            finish = choice.get("finish_reason")
            content = delta.get("content") or ""
            hidden = delta.get("reasoning_content") or delta.get("reasoning") or ""
        if not isinstance(content, str):
            raise Denied("service", 502)
        if isinstance(hidden, str) and hidden:
            usage["hidden_bytes"] = usage.get("hidden_bytes", 0) + len(hidden.encode())
        # A final delta can include text *and* a stop reason. Keep reading
        # until the terminal event so a trailing usage message is not lost.
        if finish in {"length", "max_tokens", "model_context_window_exceeded"}:
            usage["failure"] = "length"
        if finish in {"content_filter", "error", "refusal"}:
            usage["failure"] = "service"
        return content
    except (
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
    ):
        raise Denied("service", 502) from None


def safe_delta(text, key):
    """Never forward a reflected authorization value, even split across events."""
    if key in text:
        raise Denied("service", 502)
    # Hold only the longest suffix that could start the key. Ordinary
    # streams are still forwarded as soon as each delta arrives.
    start = max(0, len(text) - len(key) + 1)
    while (index := text.find(key[0], start)) != -1:
        if key.startswith(text[index:]):
            return text[:index], text[index:]
        start = index + 1
    return text, ""


async def pieces(http, access, body, path, usage):
    vendor = access.choice.provider
    size = 0
    pending = ""
    async with transport.response(
        http, vendor, access.base, path, key=access.key, body=body
    ) as reply:
        async for event in events(reply):
            if not event:
                continue
            text = parse(event, vendor == "anthropic", usage)
            if text is None:
                if pending:
                    usage["bytes"] = usage.get("bytes", 0) + len(pending.encode())
                    yield pending
                if usage.get("failure"):
                    raise Denied(usage["failure"], 502)
                if not size:
                    raise Denied("service", 502)
                return
            if not text:
                continue
            size += len(text)
            if size > OUTPUT_LIMIT:
                raise Denied("length", 502)
            emit, pending = safe_delta(pending + text, access.key)
            if emit:
                usage["bytes"] = usage.get("bytes", 0) + len(emit.encode())
                yield emit
    raise Denied(usage.get("failure", "interrupted"), 502)


async def answer(http, owner, access, messages, total, effort, purpose):
    choice = access.choice
    ticket = None
    usage = {}
    success = False
    if choice.provider == PLATFORM:
        ticket = await credits.reserve(owner, choice.model, messages, purpose)
    try:
        path, body = request(
            choice, messages, effort, ticket.output_limit if ticket else None
        )
        async for piece in pieces(http, access, body, path, usage):
            yield piece
        success = True
    except Denied as exc:
        if exc.reason in {"unauthorized", "unsafe_address", "redirect", "certificate"}:
            await accounts.invalidate(owner, choice)
        raise
    finally:
        for key in ("input", "output"):
            if key in usage:
                total[key] = total.get(key, 0) + usage[key]
        if ticket:
            await asyncio.shield(credits.settle(ticket, usage, success))
