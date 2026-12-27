from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.llm import LLMClient
from app.api import SSEBroadcaster, get_tms_client
from app.api.chat_routes import router as chat_router
from app.api.eval_routes import router as eval_router
from app.api.ops_routes import router as ops_router
from app.api.voice_routes import router as voice_router
from app.api.webhook_routes import router as webhook_router
from app.config import get_settings
from app.db.session import get_session_factory, init_db
from app.safety.pii import install_global_log_filter, register_sensitive_secret
from app.tms.client import TMSClient
from app.workers.reminder import reminder_worker_loop

install_global_log_filter()
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_HTML = STATIC_DIR / "index.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    install_global_log_filter()
    settings = get_settings()
    if settings.tms_default_api_key:
        register_sensitive_secret(settings.tms_default_api_key)

    init_db()
    if settings.seed_demo_on_empty:
        try:
            from scripts.seed_demo import seed_if_empty

            with get_session_factory()() as db:
                seed_if_empty(db)
        except Exception as exc:  # pragma: no cover
            logger.warning("Demo seed skipped: %s", type(exc).__name__)

    if not isinstance(getattr(app.state, "sse_broadcaster", None), SSEBroadcaster):
        app.state.sse_broadcaster = SSEBroadcaster()

    if not getattr(app.state, "default_tms_api_key", None):
        app.state.default_tms_api_key = settings.tms_default_api_key or ""

    owns_tms_client = getattr(app.state, "tms_client", None) is None
    if owns_tms_client:
        app.state.tms_client = TMSClient()

    worker_task: asyncio.Task[None] | None = None
    if settings.enable_background_workers:
        worker_task = asyncio.create_task(
            reminder_worker_loop(get_session_factory()),
            name="ndr_reminder_worker",
        )

    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
        if owns_tms_client:
            client = getattr(app.state, "tms_client", None)
            if isinstance(client, TMSClient):
                await client.aclose()


app = FastAPI(
    title="Dellivery NDR Rescue",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(eval_router)
app.include_router(chat_router)
app.include_router(ops_router)
app.include_router(voice_router)
app.include_router(webhook_router)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "eval_hooks_enabled": bool(settings.enable_eval_hooks),
        "llm_provider": LLMClient().resolve_provider(),
    }


def _mount_spa_if_built(fastapi_app: FastAPI) -> None:
    if not INDEX_HTML.exists():
        return

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        fastapi_app.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="spa-assets",
        )

    static_root = STATIC_DIR.resolve()

    @fastapi_app.get("/", include_in_schema=False)
    def serve_spa_root() -> FileResponse:
        return FileResponse(INDEX_HTML)

    @fastapi_app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa_routes(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (static_root / full_path).resolve()
        try:
            candidate.relative_to(static_root)
        except ValueError:
            return FileResponse(INDEX_HTML)
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(INDEX_HTML)


_mount_spa_if_built(app)

__all__ = ["app", "get_tms_client"]
