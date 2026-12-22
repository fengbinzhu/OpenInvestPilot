from connexion import AsyncApp
from starlette.responses import FileResponse, JSONResponse

from oip.api import media
from oip.config import ROOT
from oip.runtime import setup

setup("api")
api = AsyncApp(__name__)
# Outside the specification, because its validator would buffer whole uploads.
api.add_url_rule("/api/media", "upload", media.upload, methods=["POST"])
api.add_url_rule("/api/media/{id}", "media", media.read, methods=["GET"])
api.add_api("api/openapi.yaml", strict_validation=True)


async def index(request):
    return FileResponse(ROOT / "index.html")


api.add_url_rule("/", endpoint="home", view_func=index, methods=["GET"])


async def app(scope, receive, send):
    if scope["type"] == "http":
        headers = dict(scope["headers"])
        if scope["method"] == "POST" and scope["path"].rstrip("/") in {
            "/api/auth/register",
            "/api/auth/login",
        }:
            from oip.api.system import limited

            client = (scope.get("client") or ("local",))[0]
            if limited((scope["path"].rstrip("/"), client)):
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
