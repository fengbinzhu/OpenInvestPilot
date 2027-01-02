"""End-to-end chat, edit and evolution requests with explicit model selection."""

import json

import httpx
import pytest
from model_service import (
    CONNECT,
    CREDITS,
    MODELS,
    choice,
    choose,
    link,
    model_service,
    piece,
    platform,
    sse,
    token,
    tokens,
)
from oip import evolve
from oip.ai import credits
from oip.api import chat
from oip.api.handlers import authenticate
from oip.db import AICall, Job, PlatformUse, Session, User
from sqlalchemy import select, update
from test_api import client, register, relogin
from test_chat import GOOD, fenced, own, talk
from test_evolve_synthetic import begin, quick

__all__ = ["model_service", "quick"]


async def internal_owner(c):
    return (await authenticate(c.cookies["oip"]))["sub"]


async def admin_user(c):
    credentials = await register(c)
    ident = (await authenticate(c.cookies["oip"]))["sub"]
    async with Session.begin() as db:
        await db.execute(update(User).where(User.id == ident).values(is_admin=True))
    await relogin(c, credentials)


async def test_billing_through_chat_and_admin_api(model_service, monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_DAILY", "1")
    mock = model_service
    async with client() as c, client() as admin:
        await register(c)
        await admin_user(admin)

        async def state():
            return (await c.get(MODELS)).json()["credits"]

        wallet = await state()
        assert wallet["balance"] == 20_000 and wallet["tokens_per_credit"] == 10
        ref = wallet["reference"]
        owner = await internal_owner(c)
        assert ref != owner and ref == (await c.get("/api/me")).json()["public_id"]
        assert owner not in str(wallet)
        adjust = {"reference": ref, "delta": 1}
        for invalid in (owner, ref + "x", "0" + ref[1:], ref + " "):
            denied = await admin.post(CREDITS, json={"reference": invalid, "delta": 1})
            assert denied.status_code == 404 and denied.json() == {"detail": "unknown"}
        assert (await c.post(CREDITS, json=adjust)).status_code == 403
        for n, name in enumerate(("glm-5.3-flash", "qwen4:35b"), start=1):
            await choose(c, platform(name))
            assert (await talk(c))[1][-1]["type"] == "done"
            sent = mock.bodies[-1]
            assert sent["model"] == name and 0 < sent["max_tokens"] <= 8192
            assert (await state())["balance"] == 20_000 - 38 * n
        initial = (await state())["balance"]
        mock.replies = [
            httpx.Response(503),
            sse(piece("abc"), tokens(40, 5)),
            sse(piece("ok"), "[DONE]"),
        ]
        assert (await talk(c))[1][-1]["reason"] == "service"
        assert (await state())["balance"] == initial
        assert (await talk(c))[1][-1]["reason"] == "interrupted"
        assert (await state())["balance"] == initial - 45
        assert (await talk(c))[1][-1]["type"] == "done"
        cost = credits.prompt_bound(mock.bodies[-1]["messages"]) + 1
        assert (await state())["balance"] == initial - 45 - cost
        async with Session() as db:
            uses = list(
                await db.scalars(
                    select(PlatformUse)
                    .where(PlatformUse.owner == owner)
                    .order_by(PlatformUse.created)
                )
            )
            assert [u.charged for u in uses] == [38, 38, 0, 45, cost]
            assert [u.estimated for u in uses] == [False] * 4 + [True]
        result = await admin.post(CREDITS, json=adjust)
        assert (
            result.status_code == 200
            and result.json()["balance"] == (await state())["balance"]
        )
        assert result.json()["entries"][0]["reason"] == "admin"
        before = (await state())["balance"]
        private = await link(c)
        await choose(c, choice(private))
        assert (await talk(c))[1][-1]["type"] == "done"
        assert (await state())["balance"] == before
        assert mock.posts[-1].url.host == "api.openai.com"


async def test_exhaustion_no_silent_fallback(model_service, monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_INITIAL_CREDITS", "0")
    async with client() as c:
        await register(c)
        response, _ = await talk(c)
        assert response.status_code == 429 and response.json()["detail"] == "credits"
        assert not model_service.requests
        await choose(c, choice(await link(c)))
        assert (await talk(c))[1][-1]["type"] == "done"
        assert (await c.get(MODELS)).json()["credits"]["balance"] == 0


async def test_read_only_directory_and_repairs_are_metered_separately(
    model_service, monkeypatch
):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    mock = model_service
    bad = fenced(GOOD + "\nimport os\n")
    mock.replies = [
        sse(piece(bad), tokens(35, 6), "[DONE]"),
        sse(piece(fenced(GOOD)), tokens(54, 20), "[DONE]"),
    ]
    async with client() as c:
        await register(c)
        await choose(c, platform("qwen4:35b"))
        version = await own(c)
        events = (await talk(c, version_id=version["version_id"], code=GOOD))[1]
        assert any(e["type"] == "fixing" for e in events)
        assert events[-1]["type"] == "done"
        assert [b["model"] for b in mock.bodies] == ["qwen4:35b"] * 2
        state = (await c.get(MODELS)).json()["credits"]
        assert state["balance"] == 20000 - 41 - 74
        async with Session() as db:
            owner = await internal_owner(c)
            call = await db.scalar(select(AICall).where(AICall.owner == owner))
            assert call.input_tokens == 89 and call.output_tokens == 26
            uses = list(
                await db.scalars(
                    select(PlatformUse.purpose).where(PlatformUse.owner == owner)
                )
            )
            assert sorted(uses) == ["chat", "repair"]


async def test_site_cap_still_applies_with_credits_off(model_service, monkeypatch):
    monkeypatch.setenv("OIP_AI_SITE_DAILY", "1")
    async with client() as c, client() as d:
        await register(c)
        await register(d)
        assert (await talk(c))[1][-1]["type"] == "done"
        assert (await talk(d))[1][-1]["reason"] == "site_limit"
        assert len(model_service.posts) == 1
        await choose(d, choice(await link(d)))
        assert (await talk(d))[1][-1]["type"] == "done"
        assert (await d.post(CREDITS, json={})).status_code == 403


def writing(request):
    system, text = (v["content"] for v in json.loads(request.content)["messages"])
    if text.startswith("# Task"):
        answer = "Try a shorter window."
    elif "SEARCH/REPLACE" in system:
        answer = "no usable edit"
    else:
        answer = "Edited.\n" + fenced(GOOD)
    return sse(piece(answer), tokens(), "[DONE]")


@pytest.mark.parametrize(
    "action", ["switch", "delete", "unauthorized", "credits", "replace"]
)
async def test_evolution_keeps_choice_and_completed_rounds(
    quick, model_service, monkeypatch, action
):
    mock = model_service
    mock.replies = [writing] * 60
    billed = action == "credits"
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_INITIAL_CREDITS", "30000")
    async with client() as c, client() as admin:
        await register(c)
        await admin_user(admin)
        key = token()
        item = await link(c, "openai", key)
        pick = platform("qwen4:35b") if billed else choice(item, "example-large")
        user = (await choose(c, pick))["credits"]["reference"]
        _, started = await begin(c)
        assert started.status_code == 202
        ident = started.json()["id"]
        async with Session() as db:
            job = await db.get(Job, ident)
            assert job.inputs["model"] == pick
            assert key not in json.dumps([job.inputs, job.snapshot])
        original = evolve.Run.round
        calls = []

        async def after_first(run, search, items, n):
            await original(run, search, items, n)
            if n != 1:
                return
            calls.append(len(mock.posts))
            if action == "switch":
                await choose(c, platform("glm-5.3-flash"))
            elif action == "delete":
                assert (
                    await c.post(CONNECT + "/" + item["id"] + "/delete", json={})
                ).status_code == 200
            elif action == "replace":
                await link(c, "openai", token(), previous=item["id"])
            elif action == "unauthorized":
                mock.replies = [httpx.Response(401, text=key)]
            else:
                remaining = (await c.get(MODELS)).json()["credits"]["balance"]
                result = await admin.post(
                    CREDITS, json={"reference": user, "delta": -(remaining // 10)}
                )
                assert result.status_code == 200

        monkeypatch.setattr(evolve.Run, "round", after_first)
        assert await evolve.once()
        final = await c.get("/api/evolutions/" + ident)
        data = final.json()
        assert data["model"] == pick and key not in final.text and calls
        assert all(b["model"] == pick["model"] for b in mock.bodies)
        if not billed:
            assert all(r.url.host == "api.openai.com" for r in mock.posts)
            assert (await c.get(MODELS)).json()["credits"]["balance"] == 300_000
        if action == "switch":
            assert data["status"] == "succeeded"
            assert [i["n"] for i in data["items"]] == [0, 1, 2, 3]
            assert len(mock.posts) > calls[0]
            assert (await c.get(MODELS)).json()["selected"] == platform("glm-5.3-flash")
        else:
            assert data["status"] == "failed" and data["error"]
            assert [i["n"] for i in data["items"]] == [0, 1]
            assert data["stopped"] in {"connection", "unauthorized", "credits"}
            assert len(mock.posts) == calls[0] + (action == "unauthorized")
            assert (
                await c.get("/api/evolutions/" + ident + "/rounds/1")
            ).status_code == 200


async def test_partial_final_delta_is_not_a_free_failure_and_zero_usage_is_estimated(
    model_service, monkeypatch
):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    cutoff = piece("part")
    cutoff["choices"][0]["finish_reason"] = "length"
    model_service.replies = [
        sse(cutoff, tokens(50, 8), "[DONE]"),
        sse(piece("answer"), tokens(0, 0), "[DONE]"),
    ]
    async with client() as c:
        await register(c)
        assert (await talk(c))[1][-1]["reason"] == "length"
        assert (await talk(c))[1][-1]["type"] == "done"
        bill = (await c.get(MODELS)).json()["credits"]
        estimate = credits.prompt_bound(model_service.bodies[1]["messages"]) + 3
        assert bill["balance"] == 20_000 - 58 - estimate
        async with Session() as db:
            use = await db.scalar(
                select(PlatformUse).where(
                    PlatformUse.owner == await internal_owner(c),
                    PlatformUse.status == "done",
                )
            )
            assert use.estimated and use.charged == estimate


async def test_no_private_gateway_receives_a_locked_version(
    tmp_path, model_service, monkeypatch
):
    from oip.api import chat
    from test_locked_synthetic import CODE, install, no_model

    async with client() as c:
        await register(c)
        await choose(c, choice(await link(c)))
        version = await install(tmp_path, monkeypatch)
        monkeypatch.setattr(chat, "connect", model_service.client)
        monkeypatch.setenv("OIP_AI_MODEL", "glm-5.3-flash")
        await no_model(c, version)
        assert (await talk(c, text=CODE))[0].status_code == 403
        assert not model_service.posts


async def test_stale_chat_or_evolution_draft_does_not_change_destinations(
    model_service, quick
):
    async with client() as c:
        await register(c)
        version = await own(c)
        revision = (await c.get(MODELS)).json()["revision"]
        latest = await choose(c, choice(await link(c)))
        assert latest["revision"] != revision
        assert (await talk(c, selection=revision))[0].status_code == 409
        plan = {
            "train": ["2025-03-03", "2025-03-10"],
            "test": ["2025-03-11", "2025-03-18"],
            "selection": revision,
        }
        stale = await c.post(
            "/api/versions/" + version["version_id"] + "/evolve", json=plan
        )
        assert stale.status_code == 409 and stale.json()["detail"] == "changed"
        assert not model_service.posts
        assert (await talk(c, selection=latest["revision"]))[1][-1]["type"] == "done"


async def test_short_new_strategy_prompt_with_7577_tokens(model_service, monkeypatch):
    # The tiny fixture feed has fewer fields than the published markets.
    monkeypatch.setattr(
        chat, "registry", lambda market: [f"daily_{i:03}" for i in range(160)]
    )
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    async with client() as c:
        await register(c)
        wallet = (await c.get(MODELS)).json()["credits"]
        assert wallet["balance"] == 20_000 and wallet["tokens_per_credit"] == 10
        first = await credits.reserve(
            await internal_owner(c), "test", [{"content": "first"}], "chat"
        )
        await credits.settle(first, {"input": 11_423, "output": 1_000}, True)
        assert (await c.get(MODELS)).json()["credits"]["balance"] == 7577
        result, events = await talk(c, text="请新建一个策略。")
        assert result.is_success and events[-1]["type"] == "done"
        request = model_service.bodies[-1]
        messages = request["messages"]
        old = 48 + sum(24 + len(m["content"].encode()) for m in messages)
        assert credits.prompt_bound(messages) < 7577 < old
        assert request["max_tokens"] == 7577 - credits.prompt_bound(messages)
        assert (await c.get(MODELS)).json()["credits"]["balance"] == 7577 - 38


async def test_positive_but_insufficient_balance_kept(model_service, monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_INITIAL_CREDITS", "10")
    async with client() as c:
        await register(c)
        _, events = await talk(c)
        assert events[-1]["reason"] == "credits" and not model_service.requests
        assert (await c.get(MODELS)).json()["credits"]["balance"] == 100
