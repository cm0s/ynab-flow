"""Production entry point: the API under ``/api`` and the built frontend everywhere else (one origin).

Run with ``uvicorn src.server:app``. Requests to ``/api`` and ``/api/...`` go to the FastAPI app in ``src.main``
with ``root_path="/api"`` (Starlette routes on the part after it), and lifespan events go there too, so its
startup handlers run. Every other GET or HEAD is answered from the built frontend (``STATIC_DIR``, by default
``/app/static`` in the image). The frontend has no server-side routes, so a page path that matches no file
gets ``index.html``; a missing file (a path with an extension) stays a 404.

Local development keeps using ``uvicorn src.main:app`` behind the Vite proxy, which strips ``/api`` itself.
"""
import logging
import os
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

API_PREFIX = "/api"
DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class FrontendFiles(StaticFiles):
    """The built frontend: page paths fall back to ``index.html``; the start page is never cached by browsers,
    so a new deployment is picked up on the next load, while the hashed files under ``assets/`` are."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await self._file_or_start_page(path, scope)
        except HTTPException as exc:      # no Starlette exception middleware here: answer it directly
            return PlainTextResponse(exc.detail, status_code=exc.status_code, headers=exc.headers)
        if response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        elif path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    async def _file_or_start_page(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
            if response.status_code != 404:         # Starlette's HTML mode may answer a 404.html page: not ours
                return response
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        if "." in path.rstrip("/").rsplit("/", 1)[-1]:
            raise HTTPException(status_code=404)
        return await super().get_response("index.html", scope)


class Server:
    """Sends ``/api`` traffic and lifespan events to the API, everything else to the frontend files."""

    def __init__(self, api: ASGIApp, static_dir: Path):
        self.api = api
        self.frontend = FrontendFiles(directory=static_dir, html=True, check_dir=False)
        if not Path(static_dir).is_dir():
            logger.warning("Frontend directory %s not found: only %s is served", static_dir, API_PREFIX)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.api(scope, receive, send)
            return
        path = scope.get("path", "")
        if path == API_PREFIX or path.startswith(API_PREFIX + "/"):
            await self.api({**scope, "root_path": scope.get("root_path", "") + API_PREFIX}, receive, send)
            return
        if scope["type"] != "http":                          # no websockets outside the API
            await send({"type": "websocket.close", "code": 1000})
            return
        await self.frontend(scope, receive, send)


def create_app(api: ASGIApp, static_dir: Path) -> Server:
    return Server(api, static_dir)


def _build() -> Server:
    from src.main import app as api_app
    return create_app(api_app, Path(os.environ.get("STATIC_DIR") or DEFAULT_STATIC_DIR))


app = _build()
