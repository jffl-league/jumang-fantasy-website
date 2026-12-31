"""FastAPI 应用：SQLite (WAL) 数据 API、ETag 缓存与静态站透明托管。"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from src.server.helpers import (
    ALLOWED_DATA_KINDS,
    LEAGUE_DATA_MAP,
    SHARED_DATA_MAP,
    ServerConfig,
    _doc_response,
    _etag_matches,
    _is_core_filtered_base_list,
    _is_safe_segment,
    _open_store_if_ready,
    _payload_response,
    _raw_json_response,
    _resolve_base_list_file,
    _resolve_core_paths,
    _resolve_git_commit,
    _resolve_runtime_artifact,
    _resolve_site_dir,
    _safe_static_file,
    _serve_league_doc,
    resolve_server_config,
)
from src.server.routes_api import _register_api_routes
from src.server.routes_compat import _register_data_compat_routes
from src.server.scheduler import DEFAULT_ENV_FILE, AutoSyncScheduler

__all__ = [
    "ALLOWED_DATA_KINDS",
    "LEAGUE_DATA_MAP",
    "SHARED_DATA_MAP",
    "ServerConfig",
    "_doc_response",
    "_etag_matches",
    "_is_core_filtered_base_list",
    "_is_safe_segment",
    "_open_store_if_ready",
    "_payload_response",
    "_raw_json_response",
    "_register_api_routes",
    "_register_data_compat_routes",
    "_resolve_base_list_file",
    "_resolve_core_paths",
    "_resolve_git_commit",
    "_resolve_runtime_artifact",
    "_resolve_site_dir",
    "_safe_static_file",
    "_serve_league_doc",
    "app_from_env",
    "create_app",
    "resolve_server_config",
]


def create_app(config: ServerConfig) -> FastAPI:
    """构建并返回完整的 FastAPI 实例（API + DB 透明数据路由 + 静态站 + 可选后台调度）。"""

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncGenerator[None]:
        scheduler: AutoSyncScheduler | None = None
        if config.auto_sync:
            scheduler = AutoSyncScheduler(
                root=config.root,
                db_path=config.db_path,
                mirror_db_path=config.mirror_db_path,
                pause_file=config.pause_file,
                env_file=DEFAULT_ENV_FILE if os.name == "posix" else None,
                enabled=True,
            )
            scheduler.start()
        app_instance.state.scheduler = scheduler
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.stop()

    app = FastAPI(
        title="JFFL Server",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def cache_and_env_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/api/"):
            response.headers["X-JFFL-Env"] = config.env_name
        elif path.startswith("/bundles/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path == "/sw.js":
            response.headers["Cache-Control"] = "no-cache"
        elif "cache-control" not in response.headers:
            if path.startswith("/assets/"):
                response.headers["Cache-Control"] = (
                    "public, max-age=86400, stale-while-revalidate=604800"
                )
            elif path == "/favicon.ico":
                response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    _register_api_routes(app, config)
    _register_data_compat_routes(app, config)

    if config.site_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(config.site_dir), html=True), name="static")

    return app


def app_from_env() -> FastAPI:
    """供 uvicorn `--factory src.server.app:app_from_env` 调用的工厂函数。"""
    return create_app(resolve_server_config())
