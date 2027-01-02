import json
import logging
import os

import httpx
import pytest
from model_service import (
    CONNECT,
    MODELS,
    SELECT,
    choice,
    choose,
    link,
    model_service,
    personal,
    piece,
    platform,
    sse,
    token,
)
from oip.ai import accounts, settings, streaming, transport
from oip.api.handlers import authenticate
from oip.db import AICall, ModelConnection, Session, User
from sqlalchemy import select
from test_api import client, register, relogin
from test_chat import talk

__all__ = ["model_service"]


async def test_platform_selection_default_no_vault_and_new_device(
    model_service, monkeypatch
):
    mock = model_service
    monkeypatch.delenv("OIP_AI_VAULT_KEY")
    async with client() as c, client() as second:
        assert (await c.get(MODELS)).status_code == 401
        details = await register(c)
        options = (await c.get(MODELS)).json()
        assert (
            not options["personal"]
            and not options["connections"]
            and not options["credits"]
        )
        assert options["default"] == "glm-5.3-flash"
        assert options["platform"] == ["glm-5.3-flash", "qwen4:35b"]
        assert (
            await c.post(CONNECT, json=personal("openai", token()))
        ).status_code == 403
        assert (await c.post(SELECT, json=platform("unknown"))).status_code == 400
        assert (
            await c.post(
                "/api/chat",
                json={"model": "unknown", "messages": [{"role": "user", "text": "ok"}]},
            )
        ).status_code == 400
        assert (await talk(c))[1][-1]["type"] == "done"
        await choose(c, platform("qwen4:35b"))
        assert (await second.post("/api/auth/login", json=details)).status_code == 200
        assert (await second.get(MODELS)).json()["selected"] == platform("qwen4:35b")
        assert (await talk(second))[1][-1]["type"] == "done"
        assert [b["model"] for b in mock.bodies] == ["glm-5.3-flash", "qwen4:35b"]
        monkeypatch.delenv("OIP_AI_MODELS")
        assert not (await c.get(MODELS)).json()["available"]
        assert (await talk(c))[0].status_code == 400
        assert len(mock.posts) == 2
        assert (await c.post(SELECT, json=platform("qwen4:35b"))).status_code == 400


@pytest.mark.parametrize(
    ("provider", "endpoint", "directory", "chat"),
    [
        ("openai", "api.openai.com", "/v1/models", "/v1/chat/completions"),
        (
            "openrouter",
            "openrouter.ai",
            "/api/v1/models/user",
            "/api/v1/chat/completions",
        ),
        ("kimi_cn", "api.moonshot.cn", "/v1/models", "/v1/chat/completions"),
        ("kimi_global", "api.moonshot.ai", "/v1/models", "/v1/chat/completions"),
        ("anthropic", "api.anthropic.com", "/v1/models", "/v1/messages"),
        ("custom", "93.184.216.34", "/v1/models", "/v1/chat/completions"),
    ],
)
async def test_native_requests_and_usage(
    provider, endpoint, directory, chat, model_service
):
    mock = model_service
    key = token()
    details = (
        {"address": "https://service.example.org:443/v1/", "model": "example-large"}
        if provider == "custom"
        else {}
    )
    async with client() as c:
        await register(c)
        connection = await link(c, provider, key, **details)
        req = mock.requests[0]
        assert (
            req.method == "GET"
            and req.url.host == endpoint
            and req.url.path == directory
        )
        assert connection["verified"] and not mock.posts
        assert req.headers["Authorization"] == "Bearer " + key
        assert connection["suffix"] == key[-4:]
        pick = choice(connection, "example-large")
        before = await c.post(SELECT, json=pick)
        assert before.status_code == 409 and before.json()["detail"] == "consent"
        await choose(c, pick)
        assert (
            await c.post(SELECT, json=choice(connection, "unknown"))
        ).status_code == 400
        response, events = await talk(c)
        assert response.status_code == 200
        assert "".join(v["text"] for v in events if v["type"] == "text") == "hello"
        assert events[-1]["type"] == "done" and "internal thoughts" not in response.text
        assert len(mock.posts) == 1
        post = mock.posts[0]
        assert post.url.host == endpoint and post.url.path == chat
        assert post.headers["Authorization"] == "Bearer " + key
        body = mock.bodies[0]
        assert body["stream"] and body["model"] == "example-large"
        assert "reasoning_effort" not in body
        if provider == "anthropic":
            assert post.headers["anthropic-version"] == "2026-10-21"
            assert body["system"] and body["max_tokens"] > 0
            assert body["messages"][0]["role"] == "user"
            assert "stream_options" not in body
        else:
            assert body["messages"][0]["role"] == "system"
        if provider == "custom":
            for record in mock.requests:
                assert record.headers["Host"] == "service.example.org"
                assert record.extensions["sni_hostname"] == "service.example.org"
            assert mock.resolutions == ["service.example.org"] * 2
            assert set(body) == {"messages", "model", "stream"}
        async with Session() as db:
            user = (await authenticate(c.cookies["oip"]))["sub"]
            call = await db.scalar(select(AICall).where(AICall.owner == user))
            assert (call.input_tokens, call.output_tokens) == (31, 7)


def test_reasoning_is_not_sent_unconditionally():
    for vendor, name, expected in (
        ("platform", "qwen4:35b", False),
        ("platform", "glm-5.3-flash", False),
        ("openai", "o3-mini", True),
        ("openai", "o1-preview", False),
        ("openai", "gpt-5.9", False),
        ("openrouter", "openai/o3-mini", False),
        ("anthropic", "o3-mini", False),
        ("custom", "o3-mini", False),
    ):
        _, payload = streaming.request(accounts.Choice(vendor, name), [], "low", None)
        assert ("reasoning_effort" in payload) == expected


async def test_stream_failures_never_fall_back(model_service, caplog):
    mock = model_service
    key = token()

    def timeout(request):
        raise httpx.ReadTimeout(key, request=request)

    mock.replies = [
        sse(piece("partial")),
        httpx.Response(429, text=key),
        timeout,
        sse(piece(key[:12]), piece(key[12:]), "[DONE]"),
        httpx.Response(404, text=key),
        httpx.Response(401, text=key),
    ]
    async with client() as c:
        await register(c)
        item = await link(c, "openrouter", key)
        await choose(c, choice(item))
        for expected in (
            "interrupted",
            "busy",
            "timeout",
            "service",
            "model_missing",
            "unauthorized",
        ):
            response, events = await talk(c)
            assert events[-1] == {"type": "error", "reason": expected}
            assert key not in response.text
        assert (await talk(c))[0].status_code == 409
        options = (await c.get(MODELS)).json()
        assert not options["available"] and not options["connections"][0]["usable"]
        assert len(mock.posts) == 6 and all(
            p.url.host == "openrouter.ai" for p in mock.posts
        )
        assert key not in caplog.text and key not in json.dumps(options)


async def test_verify_without_paid_message_and_manual_fallback(
    model_service, monkeypatch, caplog
):
    mock = model_service
    key = token()
    async with client() as c:
        await register(c)
        for status in (401, 403, 302, 307):
            mock.catalog = lambda request, status=status: httpx.Response(
                status, text=key, headers={"location": "http://localhost/"}
            )
            resp = await c.post(CONNECT, json=personal("openai", key, "test"))
            assert resp.status_code == 400 and key not in resp.text
        assert not (await c.get(MODELS)).json()["connections"]
        mock.catalog = lambda request: httpx.Response(
            200, content=b"n" * (transport.LIST_LIMIT + 1)
        )
        assert (
            await c.post(CONNECT, json=personal("openai", key, "manual"))
        ).status_code == 502
        monkeypatch.setattr(transport, "STREAM_LIMIT", 14)
        mock.catalog = None
        assert (
            await c.post(CONNECT, json=personal("openai", key, "missing"))
        ).status_code == 400
        mock.models = []
        assert (await c.post(CONNECT, json=personal("openai", key))).status_code == 422
        item = await link(c, "openai", key, model="manual")
        assert not item["verified"] and item["models"] == ["manual"]
        await choose(c, choice(item))
        assert not mock.posts
        assert (await talk(c))[1][-1]["reason"] == "length"
        assert key not in caplog.text

        # Timeouts and unavailable directories allow manual selection only.
        def timeout(_request):
            raise httpx.ReadTimeout(key)

        mock.catalog = timeout
        assert (await c.post(CONNECT, json=personal("kimi_cn", key))).status_code == 422
        assert not (await link(c, "kimi_cn", key, model="manual"))["verified"]


async def test_only_owner_can_access_or_replace(model_service, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    key = token()
    async with client() as c, client() as other:
        await register(c)
        other_credentials = await register(other)
        item = await link(c, "openai", key)
        pick = choice(item)
        await choose(c, pick)
        async with Session.begin() as db:
            uid = (await authenticate(other.cookies["oip"]))["sub"]
            (await db.get(User, uid)).is_admin = True
            stored = await db.get(ModelConnection, item["id"])
            assert key not in str(vars(stored))
            for binding in [
                (uid, stored.provider, stored.id, stored.endpoint),
                (stored.owner, "openrouter", stored.id, stored.endpoint),
                (
                    stored.owner,
                    stored.provider,
                    stored.id,
                    "https://other.example.org/v1",
                ),
            ]:
                with pytest.raises(settings.Denied):
                    accounts.unlock(stored.sealed, "connection", *binding)
        await relogin(other, other_credentials)
        assert not (await other.get(MODELS)).json()["connections"]
        assert (
            await other.post(SELECT, json={**pick, "consent": True})
        ).status_code == 409
        delete = CONNECT + "/" + item["id"] + "/delete"
        assert (await other.post(delete, json={})).status_code == 404
        assert (
            await other.post(
                CONNECT, json=personal("openai", token(), previous=item["id"])
            )
        ).status_code == 409
        assert (
            await c.post(CONNECT, json={"key": key, "unknown": key})
        ).status_code == 400
        assert (await c.post(CONNECT, content=key)).status_code == 400
        assert (await c.post(CONNECT, content=key * 300)).status_code == 413
        assert (
            await c.post(CONNECT, headers={"X-OIP": ""}, json=personal("openai", key))
        ).status_code == 403
        new = token()
        replaced = await link(c, "openai", new, previous=item["id"])
        assert replaced["id"] != item["id"] and replaced["suffix"] == new[-4:]
        assert (await c.get(MODELS)).json()["selected"] == choice(replaced)
        assert (await talk(c))[1][-1]["type"] == "done"
        assert model_service.posts[-1].headers["Authorization"] == "Bearer " + new
        monkeypatch.setenv("OIP_AI_VAULT_KEY", token())
        assert (await talk(c))[0].status_code == 409
        assert (
            await c.post(CONNECT + "/" + replaced["id"] + "/delete", json={})
        ).status_code == 200
        assert (await talk(c))[0].status_code == 409
        for response in [
            await c.get(MODELS),
            await c.get("/api/daily"),
            await c.get("/api/me"),
            await other.get(MODELS),
        ]:
            for value in (key, new, os.environ["OIP_AI_VAULT_KEY"], model_service.key):
                assert value not in response.text and value not in caplog.text
        await choose(c, platform("glm-5.3-flash"))
        assert (await talk(c))[1][-1]["type"] == "done"


async def test_guest_and_login_required(monkeypatch, model_service):
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    async with client() as c:
        assert (await c.post("/api/auth/guest", json={})).status_code < 300
        assert (await c.get(MODELS)).status_code == 401
        assert (
            await c.post(CONNECT, json=personal("openai", token()))
        ).status_code == 401
        assert (await talk(c))[0].status_code == 401
        assert not model_service.requests
