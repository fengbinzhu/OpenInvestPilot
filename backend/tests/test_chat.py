import json

import httpx
import pytest
from oip.api import chat
from oip.api.chat import Splitter, configured, context
from oip.db import AICall, Session
from oip.runtime import validate
from oip.strategy import heading
from sqlalchemy import select
from test_api import client, register

GOOD = chat.template("trend")
NEW = GOOD.replace(
    '"""Invest about 95% while the price is above its recent average, otherwise hold cash."""',
    '"""Quiet trend.\nHolds above the average.\nsymbol: sz.000001\n"""',
)


def fenced(code):
    return f"```python\n{code}```\n"


def split(text, size):
    s, out = Splitter(), []
    for i in range(0, len(text), size):
        out += s.feed(text[i : i + size])
    rest, complete = s.finish()
    out += rest
    prose = "".join(v for k, v in out if k == "text")
    return prose, [v for k, v in out if k == "file"], complete


@pytest.mark.parametrize("size", [1, 2, 7, 10000])
def test_splitter(size):
    prose, files, complete = split(
        "<think>\nplan\n</think>\nUse `4` days.\n" + fenced(GOOD) + "Done", size
    )
    assert (prose, files, complete) == ("Use `4` days.\nDone", [GOOD], True)
    prose, files, _ = split("Run:\n```\nx = 1\n```\n", size)
    assert prose == "Run:\n```\nx = 1\n```\n" and not files
    assert split("A\n```python\nclass X", size)[2] is False
    # A closing fence at the very end needs no line break.
    assert split(fenced(GOOD).rstrip("\n"), size)[1:] == ([GOOD], True)


def test_heading():
    assert heading(NEW) == {
        "name": "Quiet trend",
        "summary": "Holds above the average.",
        "symbol": "sz.000001",
    }
    assert heading("x = 1") == {"name": "", "summary": "", "symbol": None}


class Model:
    """An OpenAI-compatible service that plays back prepared answers."""

    def __init__(self, monkeypatch, *answers):
        self.answers, self.seen = list(answers), []
        for key, value in {
            "OIP_AI_URL": "https://model.test/v1",
            "OIP_AI_KEY": "test-key",
            "OIP_AI_MODEL": "test-model",
        }.items():
            monkeypatch.setenv(key, value)
        transport = httpx.MockTransport(self.reply)
        monkeypatch.setattr(
            chat, "connect", lambda: httpx.AsyncClient(transport=transport)
        )

    def reply(self, request):
        assert str(request.url) == "https://model.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        self.seen.append(json.loads(request.content))
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            return httpx.Response(answer, text="secret detail test-key")
        parts = [answer[i : i + 40] for i in range(0, len(answer), 40)]
        events = [{"choices": [{"delta": {"content": p}}]} for p in parts]
        events += [{"choices": [], "usage": {"prompt_tokens": 7}}]
        lines = [f"data: {json.dumps(e)}\n\n" for e in events] + ["data: [DONE]\n\n"]
        return httpx.Response(200, text="".join(lines))


async def talk(c, text="Use 5 days", **fields):
    messages = [{"role": "user", "text": text}]
    r = await c.post("/api/chat", json={"messages": messages, **fields})
    events = [json.loads(x) for x in r.text.splitlines() if x] if r.is_success else []
    return r, events


async def own(c):
    body = {"code": GOOD, "name": "Mine", "symbol": "sz.000001"}
    return (await c.post("/api/strategies", json=body)).json()


async def test_chat_edit(monkeypatch):
    changed = GOOD.replace("weight=0.95", "weight=0.80")
    model = Model(
        monkeypatch, "Reduced exposure.\n" + fenced(changed), "Just an answer."
    )
    async with client() as c, client() as other:
        assert (await talk(c))[0].status_code == 401
        await register(c)
        await register(other)
        v = await own(c)
        fields = {"version_id": v["version_id"], "code": GOOD}
        assert (await talk(other, **fields))[0].status_code == 404
        # A copy of a strategy with private code stays closed to the model too.
        closed = (await c.post("/api/strategies/trend/copy")).json()
        r, _ = await talk(c, version_id=closed["version_id"], code=GOOD)
        assert r.status_code == 404
        r, events = await talk(c, **fields)
        assert r.headers["x-accel-buffering"] == "no"
        assert (
            "".join(e["text"] for e in events if e["type"] == "text")
            == "Reduced exposure.\n"
        )
        assert events[-2] == {
            "type": "code",
            "code": changed,
            "fault": None,
            "kind": "time",
        }
        assert events[-1] == {"type": "done"}
        system = model.seen[0]["messages"][0]["content"]
        assert GOOD in system and "test-key" not in system
        events = (await talk(c, **fields))[1]
        assert [e["type"] for e in events] == ["text", "done"]
        # Nothing was saved.
        now = (await c.get("/api/strategies/" + v["id"])).json()
        assert now["version_id"] == v["version_id"]
        async with Session() as db:
            calls = (await db.scalars(select(AICall).order_by(AICall.id))).all()[-2:]
            assert [(x.status, x.input_tokens) for x in calls] == [("done", 7)] * 2


async def test_chat_repairs_once(monkeypatch):
    bad = GOOD.replace("from aqtrader", "import os\nfrom aqtrader")
    model = Model(monkeypatch, "A\n" + fenced(bad), "B\n" + fenced(GOOD))
    async with client() as c:
        await register(c)
        v = await own(c)
        fields = {"version_id": v["version_id"], "code": GOOD}
        events = (await talk(c, **fields))[1]
        assert [e["text"] for e in events if e["type"] == "text"] == ["A\n"]
        assert next(e for e in events if e["type"] == "fixing")["fault"] == (
            "Line 3: Import of os is not allowed"
        )
        assert events[-2]["code"] == GOOD and events[-2]["fault"] is None
        assert "Import of os" in model.seen[1]["messages"][-1]["content"]
        model.answers = [fenced(chat.template("rotation"))] * 2
        events = (await talk(c, **fields))[1]
        assert "kind disagree" in events[-2]["fault"]
        model.answers = [fenced(bad), "Sorry"]
        events = (await talk(c, **fields))[1]
        assert events[-2]["code"] is None and events[-2]["fault"]


async def test_chat_failures(monkeypatch, caplog):
    model = Model(monkeypatch, 500, 429, "", "```python\nclass X")
    async with client() as c:
        await register(c)
        reasons = [(await talk(c))[1][-1]["reason"] for _ in range(4)]
        assert reasons == ["service", "busy", "service", "length"]
        assert "test-key" not in caplog.text
        for body in (
            {"messages": []},
            {"messages": [{"role": "system", "text": "x"}]},
            {"messages": [{"role": "assistant", "text": "x"}]},
            {"messages": [{"role": "user", "text": "x" * 4001}]},
            {"messages": [{"role": "user", "text": "x"}], "version_id": "x"},
            [],
        ):
            assert (await c.post("/api/chat", json=body)).status_code == 400
        r = await c.post("/api/chat", headers={"X-OIP": ""}, json={})
        assert r.status_code == 403
        assert (await c.post("/api/chat", content=b"x" * 900001)).status_code == 413
        model.answers = ["ok"] * 9
        codes = [(await talk(c))[0].status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        monkeypatch.setattr(chat, "MINUTE", 99)
        monkeypatch.setenv("OIP_AI_DAILY", "7")
        codes = [(await talk(c))[0].status_code for _ in range(2)]
        assert codes == [200, 429]
        monkeypatch.delenv("OIP_AI_URL")
        assert (await talk(c))[0].status_code == 503


async def test_draft(monkeypatch):
    Model(monkeypatch, "New.\n" + fenced(NEW))
    async with client() as c, client() as other:
        body = {"code": NEW, "name": "Quiet trend", "symbol": "sz.000001"}
        assert (await c.post("/api/strategies", json=body)).status_code == 401
        await register(c)
        await register(other)
        found = (await talk(c))[1][-2]
        assert (found["kind"], found["name"]) == ("time", "Quiet trend")
        r = await c.post("/api/strategies", json=body)
        assert r.status_code == 201, r.text
        v = r.json()
        assert v["mine"] and v["pool"] == ["sz.000001"] and not v["community"]
        assert v["summary"] == "Holds above the average."
        url = "/api/strategies/" + v["id"]
        assert (await other.get(url)).status_code == 404
        code = (await c.get(f"/api/versions/{v['version_id']}/code")).json()
        assert code["code"] == NEW and code["editable"]
        for change in (
            {"code": "import os"},
            {"symbol": "sh.999999"},
            {"name": "  "},
        ):
            r = await c.post("/api/strategies", json=body | change)
            assert r.status_code == 400
        cross = {"code": chat.template("rotation"), "name": "R", "symbol": "sz.000001"}
        assert (await c.post("/api/strategies", json=cross)).status_code == 400


def test_settings(monkeypatch):
    for key in ("OIP_AI_URL", "OIP_AI_KEY", "OIP_AI_MODEL"):
        monkeypatch.delenv(key, raising=False)
    assert not configured()
    monkeypatch.setenv("OIP_AI_URL", "https://model.test")
    with pytest.raises(ValueError, match="OIP_AI_KEY"):
        validate("api")
    assert "Example, cross section" in context(None, None)
    assert "Your file so far" in context(None, GOOD)
