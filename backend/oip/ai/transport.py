"""Bounded HTTP access. Custom HTTPS destinations are resolved and pinned per request."""

import asyncio
import ipaddress
import json
import os
import re
import socket
import ssl
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx

from .settings import SERVICES, Denied, valid_model

DISCOVERY_TIMEOUT = 12
LIST_LIMIT = 4_000_000
STREAM_LIMIT = 8_000_000
AUTH_LIMIT = 32_768
DNS_TIMEOUT = 4
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
BLOCKED = (
    "localhost",
    "local",
    "localdomain",
    "internal",
    "lan",
    "home.arpa",
    "invalid",
    "docker",
    "rds.aliyuncs.com",
    "rds.amazonaws.com",
    "mysql.database.azure.com",
)
TRANSITION = tuple(
    map(
        ipaddress.ip_network,
        ("64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16"),
    )
)


def client():
    # Isolate clients and pools, especially for different origins on the same IP.
    return httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(180, connect=10, write=15, pool=5),
    )


def public_ip(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise Denied("unsafe_address") from None
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_unspecified
        or ip.is_link_local
        or ip.is_private
        or "%" in value
        or (
            ip.version == 6
            and (
                ip.ipv4_mapped
                or ip.is_site_local
                or any(ip in group for group in TRANSITION)
            )
        )
    ):
        raise Denied("unsafe_address")
    return str(ip)


def custom_base(address):
    if (
        not isinstance(address, str)
        or not address.isascii()
        or not 1 <= len(address) <= 512
        or re.search(r"[\\?#%@\x00-\x20\x7f]", address)
    ):
        raise Denied("unsafe_address")
    try:
        url = urlsplit(address)
        host = url.hostname or ""
        port = url.port
    except ValueError:
        raise Denied("unsafe_address") from None
    authority = "[" + host + "]" if ":" in host else host
    if (
        url.scheme != "https"
        or port not in (None, 443)
        or not host
        or len(host) > 253
        or url.netloc.lower() not in {authority, authority + ":443"}
        or url.username is not None
        or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", url.path)
        or any(p in {".", ".."} for p in url.path.split("/"))
        or host
        in {
            os.getenv("OIP_DB_HOST", "").lower().rstrip("."),
            urlsplit(os.getenv("OIP_PUBLIC_URL", "")).hostname,
        }
        or any(host == x or host.endswith("." + x) for x in BLOCKED)
    ):
        raise Denied("unsafe_address")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (
            len(labels) < 2
            or labels[-1].isdigit()
            or not all(LABEL.fullmatch(x) for x in labels)
        ):
            raise Denied("unsafe_address") from None
    else:
        public_ip(host)
    path = url.path.rstrip("/").removesuffix("/chat/completions")
    return "https://" + authority + path


def endpoint(provider, address):
    if provider not in SERVICES:
        raise Denied("provider")
    if provider == "custom":
        return custom_base(address)
    if address and address != SERVICES[provider]:
        raise Denied("unsafe_address")
    return SERVICES[provider]


async def resolve(host):
    try:
        async with asyncio.timeout(DNS_TIMEOUT):
            results = await asyncio.get_running_loop().getaddrinfo(
                host, 443, type=socket.SOCK_STREAM
            )
    except (OSError, TimeoutError):
        raise Denied("dns") from None
    return [r[4][0] for r in results]


async def pinned(address):
    host = urlsplit(address).hostname
    addresses = [public_ip(value) for value in await resolve(host)]
    if not addresses:
        raise Denied("dns")
    # No second DNS lookup by the transport. The original TLS identity and
    # HTTP Host remain the hostname, even when we connect to an IPv6 literal.
    return (
        httpx.URL(address).copy_with(host=addresses[0]),
        {"Host": f"[{host}]" if ":" in host else host},
        {"sni_hostname": host},
    )


def headers_for(provider, key):
    result = {"Accept-Encoding": "identity"}
    if key is not None:
        result["Authorization"] = "Bearer " + key
    if provider == "anthropic":
        result["anthropic-version"] = "2026-10-21"
    return result


@asynccontextmanager
async def verified(request):
    try:
        async with request as reply:
            yield reply
    except httpx.ConnectError as error:
        cause = error
        for _ in range(8):
            if not cause:
                break
            if isinstance(cause, ssl.SSLError):
                raise Denied("certificate", 502) from None
            cause = cause.__cause__ or cause.__context__
        raise Denied("unreachable", 502) from None


@asynccontextmanager
async def response(http, provider, base, path, *, key=None, body=None):
    headers = headers_for(provider, key)
    url = base + path
    extensions = {}
    if provider == "custom":
        if path not in ("/models", "/chat/completions"):
            raise Denied("unsafe_address")
        url, host, extensions = await pinned(custom_base(base) + path)
        headers.update(host)
    async with verified(
        http.stream(
            "GET" if body is None else "POST",
            url,
            headers=headers,
            extensions=extensions,
            follow_redirects=False,
            json=body,
        )
    ) as reply:
        status = reply.status_code
        if 300 <= status < 400:
            raise Denied("redirect", 400)
        if status in (401, 403):
            raise Denied("unauthorized", 400)
        if status == 429:
            raise Denied("busy", 429)
        if status == 404 and body is not None:
            raise Denied("model_missing", 400)
        if status != 200:
            raise Denied("service", 502)
        if reply.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise Denied("encoding", 502)
        yield reply


async def chunks(reply, limit):
    total = 0
    async for content in reply.aiter_bytes(
        chunk_size=8192 if reply.is_stream_consumed else None
    ):
        total += len(content)
        if total > limit:
            raise Denied("length", 502)
        yield content


async def read_json(
    http, provider, base, path, *, key=None, body=None, limit=LIST_LIMIT
):
    async with response(http, provider, base, path, key=key, body=body) as reply:
        data = bytearray()
        async for chunk in chunks(reply, limit):
            data.extend(chunk)
        try:
            doc = json.loads(data)
        except (ValueError, RecursionError):
            raise Denied("unreadable", 502) from None
        if not isinstance(doc, dict):
            raise Denied("unreadable", 502)
        return doc


def check_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{8,2048}", key):
        raise Denied("invalid_key")


async def discover(provider, base, key, manual=""):
    """Only call a read-only authenticated model directory, never a completion."""
    check_key(key)
    if manual and not valid_model(manual):
        raise Denied("model")
    if key in base or key in manual:
        raise Denied("invalid_key")
    if provider == "custom" and not manual:
        raise Denied("model")
    path = {"openrouter": "/models/user", "anthropic": "/models?limit=1000"}.get(
        provider, "/models"
    )
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT), client() as http:
            data = await read_json(http, provider, base, path, key=key)
    except (TimeoutError, httpx.HTTPError):
        data = {}
    except Denied as exc:
        # An explicit authentication error, a redirect or an unsafe address
        # is never converted to a successful manual connection.
        if exc.reason not in {"unreadable", "service", "busy"}:
            raise
        data = {}
    if data.get("error"):
        raise Denied("unauthorized")
    rows = data.get("data")
    identifiers = {}
    if isinstance(rows, list):
        for row in rows:
            name = row.get("id") if isinstance(row, dict) else None
            if valid_model(name) and key not in name:
                identifiers[name] = None
    if not identifiers:
        if manual:
            return [manual], False
        raise Denied("manual_required", 422)
    if manual:
        if manual not in identifiers:
            raise Denied("model_missing")
        del identifiers[manual]
    choices = ([manual] if manual else []) + list(identifiers)
    return choices[:2000], True


async def exchange(code, verifier):
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT), client() as http:
            result = await read_json(
                http,
                "openrouter",
                SERVICES["openrouter"],
                "/auth/keys",
                body={
                    "code": code,
                    "code_verifier": verifier,
                    "code_challenge_method": "S256",
                },
                limit=AUTH_LIMIT,
            )
    except (TimeoutError, httpx.HTTPError):
        raise Denied("service", 502) from None
    key = result.get("key")
    check_key(key)
    return key
