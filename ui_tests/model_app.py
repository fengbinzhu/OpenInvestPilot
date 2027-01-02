"""Connect the browser's real test app only to in-process provider responses."""

import asyncio
import json
import os

import httpx
from oip import worker
from oip.ai import transport
from oip.app import app

__all__ = ["app"]
if (
    os.environ.get("OIP_ENV") != "test"
    or os.environ.get("OIP_AI_URL") != "https://studio.invalid/v1"
):
    raise RuntimeError("Only for the isolated Studio fixture")


async def resolve(_):
    return ["93.184.216.34"]


def gateway(request):
    if request.method == "GET":
        models = (
            []
            if request.url.host == "api.moonshot.cn"
            else ["example-chat", "example-large"]
        )
        return httpx.Response(200, json={"data": [{"id": name} for name in models]})
    if request.url.path == "/api/v1/auth/keys":
        return httpx.Response(403)
    data = json.loads(request.content)
    answer = {"choices": [{"delta": {"content": "Response from " + data["model"]}}]}
    bill = {"choices": [], "usage": {"prompt_tokens": 60, "completion_tokens": 10}}
    text = "\n\n".join(
        ["data: " + json.dumps(e) for e in [answer, bill]] + ["data: [DONE]"]
    )
    return httpx.Response(200, text=text + "\n\n")


def client():
    return httpx.AsyncClient(transport=httpx.MockTransport(gateway), trust_env=False)


transport.client = client
transport.resolve = resolve
if __name__ == "__main__":
    asyncio.run(worker.serve())
