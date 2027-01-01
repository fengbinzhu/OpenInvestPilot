"""Private account settings. Validate bounded secret forms without echoing input."""

import json
import re

from starlette.responses import JSONResponse

from oip.ai import accounts, credits, oauth
from oip.ai.settings import Denied
from oip.api.handlers import authenticate


def install(api):
    # Like /chat and /media these endpoints read a bounded body themselves.
    for path, method in [
        ("models", "GET"),
        ("connections", "POST"),
        ("connections/{id}/delete", "POST"),
        ("select", "POST"),
        ("openrouter/start", "POST"),
        ("credits", "POST"),
    ]:
        api.add_url_rule("/api/ai/" + path, "ai_" + path, dispatch, methods=[method])
    api.add_url_rule(oauth.CALLBACK, "model_callback", oauth.callback, methods=["GET"])


async def read(request, allowed):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 8192:
            raise Denied("length", 413)
    try:
        body = json.loads(data or b"{}")
    except (ValueError, RecursionError):
        raise Denied("invalid") from None
    if not isinstance(body, dict) or body.keys() - allowed:
        raise Denied("invalid")
    return body


async def dispatch(request):
    try:
        identity = await authenticate(request.cookies.get("oip", ""))
        if not identity:
            raise Denied("login", 401)
        if request.query_params:
            raise Denied("invalid")
        owner = identity["sub"]
        path = request.url.path.rstrip("/")
        if path.endswith("/connections"):
            data = await read(
                request, {"provider", "key", "address", "model", "previous"}
            )
            await accounts.store(
                owner,
                data.get("provider"),
                data.get("key"),
                address=data.get("address", ""),
                manual=data.get("model", ""),
                previous=data.get("previous"),
            )
        elif path.endswith("/delete"):
            await read(request, set())
            ident = request.path_params["id"]
            if not re.fullmatch("[a-f0-9]{32}", ident):
                raise Denied("unknown", 404)
            await accounts.remove(owner, ident)
        elif path.endswith("/openrouter/start"):
            body = await read(request, {"previous"})
            return await oauth.start(request, identity, body.get("previous"))
        elif path.endswith("/select"):
            body = await read(
                request, {"provider", "model", "connection_id", "consent"}
            )
            await accounts.select_model(
                owner, accounts.Choice.load(body), body.get("consent")
            )
        elif path.endswith("/credits"):
            body = await read(request, {"reference", "delta"})
            return JSONResponse(
                await credits.admin(owner, body.get("reference"), body.get("delta"))
            )
        result = await accounts.settings(owner)
        result["oauth"] = bool(result["personal"] and oauth.origin(request))
        return JSONResponse(result)
    except Denied as error:
        return JSONResponse({"detail": error.reason}, error.status)
    except Exception:  # noqa: BLE001 - never send or log the exception from a key form
        return JSONResponse({"detail": "service"}, 503)
