"""FastAPI `/api/*` 数据查询、健康检查、图鉴与 `/api/ops/*` 路由注册。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from src.db.store import SHARED_LEAGUE_SLUG
from src.server.helpers import (
    ALLOWED_DATA_KINDS,
    ServerConfig,
    _doc_response,
    _open_store_if_ready,
    _payload_response,
    _resolve_git_commit,
    _serve_league_doc,
)
from src.server.ops import (
    build_ops_overview,
    read_ops_logs,
    read_ops_network,
    resolve_ops_paths,
    verify_ops_token,
)
from src.server.scheduler import AutoSyncScheduler


def _register_api_routes(app: FastAPI, config: ServerConfig) -> None:
    @app.get("/api/health")
    def health() -> JSONResponse:
        store = _open_store_if_ready(config)
        db_summary: dict[str, Any] | None = None
        if store is not None:
            with store:
                db_summary = store.status_summary()
        scheduler = getattr(app.state, "scheduler", None)
        scheduler_info = (
            scheduler.get_runtime_state().to_public_dict()
            if isinstance(scheduler, AutoSyncScheduler)
            else {"enabled": False}
        )
        return JSONResponse(
            {
                "status": "ok",
                "env": config.env_name,
                "commit": _resolve_git_commit(config.root),
                "defaultLeague": config.default_league,
                "siteDir": str(config.site_dir),
                "dbReady": db_summary is not None,
                "db": db_summary,
                "scheduler": scheduler_info,
            }
        )

    @app.get("/api/leagues")
    def api_leagues(request: Request) -> Response:
        return _serve_league_doc(config, SHARED_LEAGUE_SLUG, "leagues", request)

    @app.get("/api/league")
    def api_default_league(
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        return _serve_league_doc(
            config, config.default_league, "league", request, season=season, week=week
        )

    @app.get("/api/league/{slug}")
    def api_league(
        slug: str,
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        return _serve_league_doc(config, slug, "league", request, season=season, week=week)

    @app.get("/api/report")
    def api_default_report(
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        return _serve_league_doc(
            config, config.default_league, "friend-report", request, season=season, week=week
        )

    @app.get("/api/report/{slug}")
    def api_report(
        slug: str,
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        return _serve_league_doc(config, slug, "friend-report", request, season=season, week=week)

    @app.get("/api/pbp/{slug}")
    def api_pbp(
        slug: str,
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        return _serve_league_doc(config, slug, "pbp-snapshot", request, season=season, week=week)

    @app.get("/api/data/{slug}/{kind}")
    def api_data(
        slug: str,
        kind: str,
        request: Request,
        season: int | None = None,
        week: int | None = None,
    ) -> Response:
        if kind not in ALLOWED_DATA_KINDS:
            raise HTTPException(status_code=404, detail=f"Unsupported data kind: {kind}")
        target_slug = SHARED_LEAGUE_SLUG if kind == "bye-weeks" else slug
        return _serve_league_doc(config, target_slug, kind, request, season=season, week=week)

    @app.get("/api/snapshots/{slug}")
    def api_snapshots(
        slug: str,
        season: int | None = None,
        kind: str | None = None,
    ) -> JSONResponse:
        store = _open_store_if_ready(config)
        if store is None:
            raise HTTPException(status_code=503, detail="Database not initialized")
        with store:
            items = store.list_snapshots(slug, season=season, kind=kind)
        return JSONResponse({"league": slug, "snapshots": items})

    @app.get("/api/atlas/index")
    def api_atlas_index(request: Request, season: int | None = None) -> Response:
        store = _open_store_if_ready(config)
        if store is None:
            raise HTTPException(status_code=503, detail="Database not initialized")
        with store:
            doc = store.get_atlas_index(season=season)
        if doc is None:
            raise HTTPException(status_code=404, detail="Atlas index not found")
        return _doc_response(doc, request)

    @app.get("/api/atlas/players")
    def api_atlas_players(
        request: Request,
        season: int | None = None,
        pos: str | None = None,
        raw_pos: str | None = None,
        team: str | None = None,
        q: str | None = None,
        league: str = "elite",
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> Response:
        store = _open_store_if_ready(config)
        if store is None:
            raise HTTPException(status_code=503, detail="Database not initialized")
        with store:
            result = store.query_atlas_players(
                season=season,
                position=pos,
                raw_position=raw_pos,
                team=team,
                q=q,
                league=league,
                limit=limit,
                offset=offset,
            )
        return _payload_response(result, request)

    @app.get("/api/atlas/players/{player_id}")
    def api_atlas_player(
        player_id: str,
        request: Request,
        season: int | None = None,
    ) -> Response:
        store = _open_store_if_ready(config)
        if store is None:
            raise HTTPException(status_code=503, detail="Database not initialized")
        with store:
            player = store.get_atlas_player(player_id, season=season)
        if player is None:
            raise HTTPException(status_code=404, detail=f"Player not found: {player_id}")
        return _payload_response(player, request)

    @app.get("/api/sync/runs")
    def api_sync_runs(
        league: str | None = None,
        limit: int = Query(default=20, ge=1, le=200),
    ) -> JSONResponse:
        store = _open_store_if_ready(config)
        if store is None:
            raise HTTPException(status_code=503, detail="Database not initialized")
        with store:
            runs = store.list_sync_runs(league_slug=league, limit=limit)
        return JSONResponse({"runs": runs})

    @app.get("/api/ops/overview")
    def api_ops_overview(
        request: Request,
        runs_limit: int = Query(default=30, ge=1, le=100),
    ) -> JSONResponse:
        ok, code, msg = verify_ops_token(request.headers, config.ops_token)
        if not ok:
            return JSONResponse(
                {"detail": msg},
                status_code=code,
                headers={"Cache-Control": "no-store"},
            )
        scheduler = getattr(app.state, "scheduler", None)
        payload = build_ops_overview(
            config,
            scheduler=scheduler if isinstance(scheduler, AutoSyncScheduler) else None,
            git_commit=_resolve_git_commit(config.root),
            runs_limit=runs_limit,
        )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/ops/logs")
    def api_ops_logs(
        request: Request,
        lines: int = Query(default=200, ge=1, le=500),
        level: str | None = None,
        q: str | None = None,
    ) -> JSONResponse:
        ok, code, msg = verify_ops_token(request.headers, config.ops_token)
        if not ok:
            return JSONResponse(
                {"detail": msg},
                status_code=code,
                headers={"Cache-Control": "no-store"},
            )
        log_path = resolve_ops_paths(config.root, config.db_path).auto_sync_log
        payload = read_ops_logs(log_path, lines=lines, level=level, q=q)
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/ops/network")
    def api_ops_network(
        request: Request,
        hours: float = Query(default=24.0, ge=1.0, le=168.0),
        host: str | None = None,
        route: str | None = None,
        failed_only: bool = False,
        switched_only: bool = False,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> JSONResponse:
        ok, code, msg = verify_ops_token(request.headers, config.ops_token)
        if not ok:
            return JSONResponse(
                {"detail": msg},
                status_code=code,
                headers={"Cache-Control": "no-store"},
            )
        log_roots = resolve_ops_paths(config.root, config.db_path).network_log_roots
        payload = read_ops_network(
            log_roots,
            hours=hours,
            host=host,
            route=route,
            failed_only=failed_only,
            switched_only=switched_only,
            limit=limit,
        )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})
