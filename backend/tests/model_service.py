"""In-memory provider wire fixtures. No paid calls or real credentials."""

import json
import secrets

import httpx
import pytest
from oip.ai import transport

MODELS = "/api/ai/models"
CONNECT = "/api/ai/connections"
SELECT = "/api/ai/select"
CREDITS = "/api/ai/credits"
START = "/api/ai/openrouter/start"


def token():
    return secrets.token_urlsafe(32)


def choice(link, model=None):
    return {
        "provider": link["provider"],
        "connection_id": link["id"],
        "model": model or link["models"][0],
    }


def personal(provider, key, model="", **other):
    return {"provider": provider, "key": key, "model": model, **other}


def platform(name):
    return {"provider": "platform", "model": name, "connection_id": None}


def sse(*events):
    lines = [": heartbeat\n\n"]
    for value in events:
        data = (
            json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value
        )
        lines.append("data: " + data + "\r\n\r\n")
    return httpx.Response(200, text="".join(lines))


def piece(text):
    return {"choices": [{"delta": {"content": text}}]}


def tokens(enter=31, leave=7):
    return {
        "choices": [],
        "usage": {"prompt_tokens": enter, "completion_tokens": leave},
    }


class Endpoint:
    def __init__(self, monkeypatch):
        self.requests = []
        self.key = token()
        self.oauth = token()
        self.models = ["example-chat", "example-large"]
        self.replies = []
        self.catalog = None
        self.resolutions = []
        self.addresses = ["93.184.216.34"]
        monkeypatch.setenv("OIP_AI_URL", "https://platform.test/v1")
        monkeypatch.setenv("OIP_AI_KEY", self.key)
        monkeypatch.setenv("OIP_AI_MODEL", "glm-5.3-flash")
        monkeypatch.setenv("OIP_AI_MODELS", "glm-5.3-flash,qwen4:35b")
        monkeypatch.setenv("OIP_AI_VAULT_KEY", token())
        monkeypatch.setenv("OIP_PUBLIC_URL", "http://localhost")
        monkeypatch.setenv("OIP_AUTH_LIMIT", "500")
        monkeypatch.setattr(transport, "client", self.client)
        monkeypatch.setattr(transport, "resolve", self.resolve)

    async def resolve(self, host):
        self.resolutions.append(host)
        return list(self.addresses)

    def client(self):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(self.send), trust_env=False
        )

    def send(self, request):
        self.requests.append(request)
        if request.url.path.endswith("/auth/keys"):
            return httpx.Response(200, json={"key": self.oauth})
        if request.method == "GET":
            if self.catalog is not None:
                return self.catalog(request)
            return httpx.Response(200, json={"data": [{"id": x} for x in self.models]})
        if self.replies:
            resp = self.replies.pop(0)
            return resp(request) if callable(resp) else resp
        if request.url.path.endswith("/messages"):
            return sse(
                {
                    "type": "message_start",
                    "message": {
                        "usage": {
                            "input_tokens": 29,
                            "cache_read_input_tokens": 2,
                            "output_tokens": 1,
                        }
                    },
                },
                {"type": "ping"},
                {
                    "type": "content_block_delta",
                    "delta": {
                        "type": "thinking_delta",
                        "thinking": "internal thoughts",
                    },
                },
                {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "hello"},
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 7},
                },
                {"type": "message_stop"},
            )
        return sse(piece("hello"), tokens(), "[DONE]")

    @property
    def posts(self):
        return [
            r
            for r in self.requests
            if r.method == "POST" and not r.url.path.endswith("/auth/keys")
        ]

    @property
    def bodies(self):
        return [json.loads(r.content) for r in self.posts]


@pytest.fixture
def model_service(monkeypatch):
    return Endpoint(monkeypatch)


async def link(c, provider="openai", key=None, **data):
    response = await c.post(CONNECT, json=personal(provider, key or token(), **data))
    assert response.status_code == 200
    return next(r for r in response.json()["connections"] if r["provider"] == provider)


async def choose(c, pick):
    response = await c.post(SELECT, json={**pick, "consent": True})
    assert response.status_code == 200
    assert response.json()["selected"] == pick and response.json()["available"]
    return response.json()
