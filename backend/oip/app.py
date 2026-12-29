import mimetypes
import re

from connexion import AsyncApp
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from oip.api import chat, media, social
from oip.config import ROOT
from oip.runtime import setup

setup("api")
mimetypes.add_type("text/javascript", ".js")  # The Windows registry may disagree
mimetypes.add_type("image/svg+xml", ".svg")
# Every way in shares the limit on attempts, each path with its own count.
AUTH = re.compile(r"POST/api/auth/(register|login|\w+/start)|GET/api/auth/\w+/callback")
assets = StaticFiles(directory=ROOT / "web")
api = AsyncApp(__name__)
# Outside the specification, because its validator would buffer whole uploads.
api.add_url_rule("/api/media", "upload", media.upload, methods=["POST"])
api.add_url_rule("/api/media/{id}", "media", media.read, methods=["GET"])
# Streams its answer, which the validator would buffer as well.
api.add_url_rule("/api/chat", "chat", chat.chat, methods=["POST"])
# Providers add parameters of their own, which strict validation would refuse.
api.add_url_rule(
    "/api/auth/{provider}/callback", "callback", social.callback, methods=["GET"]
)
api.add_api("api/openapi.yaml", strict_validation=True)


async def index(request):
    return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-cache"})


api.add_url_rule("/", endpoint="home", view_func=index, methods=["GET"])


async def app(scope, receive, send):
    if scope["type"] == "http":
        headers = dict(scope["headers"])
        if scope["path"].startswith("/web/"):

            async def fresh(message):
                if message["type"] == "http.response.start":
                    message["headers"].append((b"cache-control", b"no-cache"))
                await send(message)

            path = scope["path"].removeprefix("/web")
            try:
                return await assets(
                    dict(scope, path=path, root_path=""), receive, fresh
                )
            except HTTPException as e:
                return await JSONResponse({"detail": e.detail}, e.status_code)(
                    scope, receive, send
                )
        if AUTH.fullmatch(scope["method"] + scope["path"].rstrip("/")):
            from oip.api.system import limited

            client = (scope.get("client") or ("local",))[0]
            if await limited(scope["path"].rstrip("/"), client):
                return await JSONResponse(
                    {"detail": "Too many attempts"}, 429, headers={"Retry-After": "60"}
                )(scope, receive, send)
        if scope["method"] in ("POST", "PATCH") and (
            headers.get(b"x-oip") != b"browser"
            or headers.get(b"sec-fetch-site", b"same-origin") == b"cross-site"
        ):
            return await JSONResponse({"detail": "Invalid request origin"}, 403)(
                scope, receive, send
            )
    await api(scope, receive, send)
