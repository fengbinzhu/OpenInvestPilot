import copy
import mimetypes
import re

from connexion import AsyncApp
from connexion.exceptions import BadRequestProblem
from connexion.validators import VALIDATOR_MAP, JSONRequestBodyValidator
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from oip.api import accounts, chat, media, model_settings, social
from oip.api.handlers import renewal
from oip.config import ROOT
from oip.permissions import GUEST_ROUTE, guest_scope
from oip.runtime import setup

setup("api")
mimetypes.add_type("text/javascript", ".js")  # The Windows registry may disagree
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/x-icon", ".ico")
HASHED_FONT = re.compile(r"/web/fonts/[a-z0-9-]+-[0-9a-f]{12}\.woff2")
# Every way in shares the limit on attempts, each path with its own count.
AUTH = re.compile(
    r"POST/api/(auth/(guest|register|login|code|reset|\w+/start)|me/email(/code|/remove)?)"
    r"|GET/api/auth/\w+/callback"
    r"|POST/api/ai/(connections|openrouter/start)"
)
UNSUBSCRIBE = "/api/mail/unsubscribe"
assets = StaticFiles(directory=ROOT / "web")
PUBLIC_FILES = {
    "/privacy": "/privacy.html",
    "/terms": "/terms.html",
    "/favicon.ico": "/favicon.ico",
    "/apple-touch-icon.png": "/apple-touch-icon.png",
    "/robots.txt": "/robots.txt",
}
NOT_FOUND = HTMLResponse(
    (ROOT / "web/404.html").read_bytes(),
    status_code=404,
    headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
)


class AccountValidator(JSONRequestBodyValidator):
    def _validate(self, body):
        if not self._schema.get("x-sensitive"):
            return super()._validate(body)
        # Connexion normally echoes the failing value both in the log and in the 400.
        if not self._validator.is_valid(body):
            raise BadRequestProblem(detail="Invalid form input")


bodies = copy.copy(VALIDATOR_MAP["body"])
bodies["*/*json"] = AccountValidator
api = AsyncApp(__name__, validator_map={"body": bodies})
api.add_url_rule(
    UNSUBSCRIBE, "unsubscribe", accounts.unsubscribe, methods=["GET", "POST"]
)
# Outside the specification, because its validator would buffer whole uploads.
api.add_url_rule("/api/media", "upload", media.upload, methods=["POST"])
api.add_url_rule("/api/media/{id}", "media", media.read, methods=["GET"])
# Streams its answer, which the validator would buffer as well.
api.add_url_rule("/api/chat", "chat", chat.chat, methods=["POST"])
# Providers add parameters of their own, which strict validation would refuse.
api.add_url_rule(
    "/api/auth/{provider}/callback", "callback", social.callback, methods=["GET"]
)
model_settings.install(api)
api.add_api("api/openapi.yaml", strict_validation=True)
compressed = GZipMiddleware(api, minimum_size=1024, compresslevel=5)


async def index(request):
    return FileResponse(
        ROOT / "index.html",
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


api.add_url_rule("/", endpoint="home", view_func=index, methods=["GET"])


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        from oip.ai.credits import backfill, recovery

        await backfill()
        async with recovery():
            return await api(scope, receive, send)
    if scope["type"] == "http":
        headers = dict(scope["headers"])
        path = scope["path"]
        if scope["method"] in {"GET", "HEAD"} and (
            path == "/web/404.html"
            or (
                path not in PUBLIC_FILES
                and path != "/"
                and not path.startswith(("/api/", "/web/"))
            )
        ):
            return await NOT_FOUND(scope, receive, send)
        if path.startswith("/web/") or path in PUBLIC_FILES:

            async def fresh(message):
                if message["type"] == "http.response.start":
                    cache = b"no-cache"
                    if message["status"] in (200, 206, 304) and HASHED_FONT.fullmatch(
                        scope["path"]
                    ):
                        cache = b"public, max-age=31536000, immutable"
                    message["headers"].append((b"cache-control", cache))
                    message["headers"].append((b"x-content-type-options", b"nosniff"))
                await send(message)

            path = PUBLIC_FILES.get(path, path.removeprefix("/web"))
            try:
                return await assets(
                    dict(scope, path=path, root_path=""), receive, fresh
                )
            except HTTPException as e:
                return await JSONResponse({"detail": e.detail}, e.status_code)(
                    scope, receive, fresh
                )
        if AUTH.fullmatch(scope["method"] + scope["path"].rstrip("/")):
            from oip.api.system import limited

            client = (scope.get("client") or ("local",))[0]
            if await limited(scope["path"].rstrip("/"), client):
                return await JSONResponse(
                    {"detail": "Too many attempts"}, 429, headers={"Retry-After": "60"}
                )(scope, receive, send)
        if (
            scope["method"] in ("POST", "PATCH")
            and not (scope["method"] == "POST" and scope["path"] == UNSUBSCRIBE)
            and (
                headers.get(b"x-oip") != b"browser"
                or headers.get(b"sec-fetch-site", b"same-origin") == b"cross-site"
            )
        ):
            return await JSONResponse({"detail": "Invalid request origin"}, 403)(
                scope, receive, send
            )
        path = scope["path"].rstrip("/")

        conditional = scope["method"] == "GET" and (
            path
            in {
                "/api/strategies",
                "/api/daily",
                "/api/markets",
                "/api/markets/overview",
            }
            or path.endswith("/shared")
            or (
                path.startswith("/api/markets/")
                and path.endswith(("/bars", "/related"))
            )
        )

        cookies = []
        active = renewal.set(cookies)

        async def private(message):
            if (
                cookies
                and message["type"] == "http.response.start"
                and 200 <= message["status"] < 400
                and not any(
                    k.lower() == b"set-cookie" and v.lower().startswith(b"oip=")
                    for k, v in message.get("headers", [])
                )
            ):
                message.setdefault("headers", []).append((b"set-cookie", cookies[-1]))
            if message["type"] == "http.response.start" and not (
                conditional and message["status"] in {200, 304}
            ):
                message["headers"] = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() != b"cache-control"
                ]
                message["headers"].append((b"cache-control", b"private, no-store"))
            await send(message)

        token = guest_scope.set(
            bool(GUEST_ROUTE.fullmatch(scope["method"] + " " + path))
        )
        try:
            handler = compressed if conditional else api
            return await handler(
                scope,
                receive,
                private
                if path.startswith("/api/") and not path.startswith("/api/media/")
                else send,
            )
        finally:
            guest_scope.reset(token)
            renewal.reset(active)
    await api(scope, receive, send)
