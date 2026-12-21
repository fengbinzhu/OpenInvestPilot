from connexion import AsyncApp
from starlette.responses import FileResponse, JSONResponse

from oip.config import ROOT, secret

secret()
api = AsyncApp(__name__)
api.add_api("api/openapi.yaml", strict_validation=True)


async def index(request):
    return FileResponse(ROOT / "index.html")


api.add_url_rule("/", endpoint="home", view_func=index, methods=["GET"])


async def app(scope, receive, send):
    if scope["type"] == "http":
        headers = dict(scope["headers"])
        if scope["method"] in ("POST", "PATCH") and (
            headers.get(b"x-oip") != b"browser"
            or headers.get(b"sec-fetch-site", b"same-origin") == b"cross-site"
        ):
            return await JSONResponse({"detail": "Invalid request origin"}, 403)(
                scope, receive, send
            )
    await api(scope, receive, send)
