"""FastAPI 应用：SQLite (WAL) 数据 API、ETag 缓存与静态站透明托管。"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from src.common.config import REPO_ROOT, get_default_league_slug
from src.db.schema import default_db_path
from src.db.store import SHARED_LEAGUE_SLUG, JfflStore, StoredDocument
from src.server.ops import build_ops_overview, read_ops_logs, resolve_ops_paths, verify_ops_token
from src.server.scheduler import DEFAULT_ENV_FILE, DEFAULT_PAUSE_FILE, AutoSyncScheduler

SHARED_DATA_MAP: dict[str, str] = {
    "leagues.json": "leagues",
    "bye-weeks.json": "bye-weeks",
    "pbp-verified-events.json": "pbp-verified-events",
}

LEAGUE_DATA_MAP: dict[str, str] = {
    "league.json": "league",
    "friend-report.json": "friend-report",
    "matchup-history.json": "matchup-history",
    "pbp-manifest.json": "pbp-manifest",
    "pbp-seed.json": "pbp-seed",
    "pbp-snapshot.json": "pbp-snapshot",
    "sync-status.json": "sync-status",
    "scoring.json": "scoring",
}

ALLOWED_DATA_KINDS: frozenset[str] = frozenset(LEAGUE_DATA_MAP.values()) | {"bye-weeks"}


@dataclass(frozen=True)
class ServerConfig:
    """FastAPI 服务运行配置。"""

    root: Path
    db_path: Path
    site_dir: Path
    env_name: str
    default_league: str
    auto_sync: bool = False
    mirror_db_path: Path | None = None
    pause_file: Path | None = None
    ops_token: str | None = None
    base_list_dir: Path | None = None
    draft_data_dir: Path | None = None
    core_roster_enabled: bool = False
    reference_preview: bool = False
    reference_approval: bool = False


def _resolve_site_dir(root: Path, site_dir: Path | None) -> Path:
    if site_dir is not None:
        return site_dir.resolve()
    env_site = os.environ.get("JFFL_SITE_DIR", "").strip()
    if env_site:
        return Path(env_site).resolve()
    dist_dir = root / "dist"
    if (dist_dir / "index.html").is_file():
        return dist_dir.resolve()
    return (root / "preview-fusion").resolve()


def resolve_server_config(
    *,
    root: Path | None = None,
    db_path: Path | None = None,
    site_dir: Path | None = None,
    env_name: str | None = None,
    auto_sync: bool | None = None,
    ops_token: str | None = None,
) -> ServerConfig:
    """解析服务配置（显式参数 > 环境变量 > 默认路径）。"""
    env_root = os.environ.get("JFFL_ROOT", "").strip()
    work_root = (
        root.resolve()
        if root is not None
        else (Path(env_root).resolve() if env_root else REPO_ROOT)
    )
    resolved_db = db_path.resolve() if db_path is not None else default_db_path(work_root).resolve()
    resolved_site = _resolve_site_dir(work_root, site_dir)
    raw_env = (
        env_name.strip() if env_name is not None else os.environ.get("JFFL_APP_ENV", "").strip()
    )
    resolved_env = raw_env or "dev"
    default_league = get_default_league_slug(work_root)
    if auto_sync is not None:
        resolved_auto_sync = auto_sync
    else:
        resolved_auto_sync = os.environ.get("JFFL_AUTO_SYNC", "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
    mirror_raw = os.environ.get("JFFL_MIRROR_DB_PATH", "").strip()
    mirror_db = Path(mirror_raw).resolve() if mirror_raw else None
    pause_raw = os.environ.get("JFFL_SYNC_PAUSE_FILE", "").strip()
    pause_file: Path | None
    if pause_raw:
        pause_file = Path(pause_raw)
    else:
        pause_file = DEFAULT_PAUSE_FILE if os.name == "posix" else None
    resolved_ops_token = (
        (ops_token.strip() or None)
        if ops_token is not None
        else (os.environ.get("JFFL_OPS_TOKEN", "").strip() or None)
    )
    raw_base_list_dir = os.environ.get("JFFL_BASE_LIST_DIR", "").strip()
    base_list_dir = Path(raw_base_list_dir).expanduser() if raw_base_list_dir else None
    raw_draft_dir = os.environ.get("JFFL_DRAFT_DATA_DIR", "").strip()
    draft_data_dir = (
        Path(raw_draft_dir).expanduser()
        if raw_draft_dir
        else (work_root / "data" / "draft-center" / resolved_env)
    )
    # 核心名单模式必须显式启用（Dev 验证通过后启用、Prod 暂不启用）；
    # 仅配置 base_list_dir 不等于启用，避免隐式改变既有 B.4 行为。
    core_enabled_raw = os.environ.get("JFFL_CORE_ROSTER_ENABLED", "").strip().lower()
    core_roster_enabled = core_enabled_raw in ("1", "true", "yes", "on")
    preview_flag = os.environ.get("JFFL_ARCHIVE_REFERENCE_PREVIEW", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    # 历史参考榜预览仅允许「显式识别为 dev」且开关开启；缺失环境的 legacy 默认虽然仍为 dev，
    # 但不算显式 dev，禁止借默认值放行候选行。
    reference_preview = preview_flag and raw_env == "dev"
    # WB-12.1-F：内部测试批准（internal_test_display）的独立开关；仅显式 dev 生效，
    # 与预览开关相互独立，关闭后该内部路径恢复原有 G1–G4 门禁行为。
    # WB-12.1-G：正式公开展示批准（public_historical_reference）为纯批准文件驱动，
    # 不依赖本开关、不新增环境变量，Dev/Prod 共用同一套批准记录校验逻辑。
    approval_flag = os.environ.get("JFFL_ARCHIVE_REFERENCE_APPROVAL_2026", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    reference_approval = approval_flag and raw_env == "dev"
    return ServerConfig(
        root=work_root,
        db_path=resolved_db,
        site_dir=resolved_site,
        env_name=resolved_env,
        default_league=default_league,
        auto_sync=resolved_auto_sync,
        mirror_db_path=mirror_db,
        pause_file=pause_file,
        ops_token=resolved_ops_token,
        base_list_dir=base_list_dir,
        draft_data_dir=draft_data_dir,
        core_roster_enabled=core_roster_enabled,
        reference_preview=reference_preview,
        reference_approval=reference_approval,
    )


def _resolve_git_commit(root: Path) -> str | None:
    """无子进程读取当前 Git 短 SHA（兼容普通仓库与 worktree `.git` 文件）。"""
    dot_git = root / ".git"
    try:
        if dot_git.is_file():
            raw = dot_git.read_text(encoding="utf-8").strip()
            if not raw.startswith("gitdir:"):
                return None
            git_dir = Path(raw[len("gitdir:") :].strip())
            if not git_dir.is_absolute():
                git_dir = (root / git_dir).resolve()
        elif dot_git.is_dir():
            git_dir = dot_git
        else:
            return None

        head_file = git_dir / "HEAD"
        if not head_file.is_file():
            return None
        head = head_file.read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:7] if head else None
        ref = head[len("ref: ") :].strip()
        for candidate_dir in (git_dir, git_dir.parent.parent):
            ref_file = candidate_dir / ref
            if ref_file.is_file():
                sha = ref_file.read_text(encoding="utf-8").strip()
                return sha[:7] if sha else None
            packed = candidate_dir / "packed-refs"
            if packed.is_file():
                for line in packed.read_text(encoding="utf-8").splitlines():
                    if line.startswith("#") or " " not in line:
                        continue
                    sha, ref_name = line.split(" ", 1)
                    if ref_name.strip() == ref:
                        return sha.strip()[:7]
    except OSError:
        return None
    return None


def _etag_matches(header_value: str | None, etag: str) -> bool:
    if not header_value:
        return False
    for token in header_value.split(","):
        cleaned = token.strip()
        if cleaned == "*" or cleaned == etag or cleaned == f"W/{etag}":
            return True
    return False


def _raw_json_response(raw_json: str, digest_hex: str, request: Request) -> Response:
    etag = f'"{digest_hex[:16]}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw_json, media_type="application/json; charset=utf-8", headers=headers)


def _doc_response(doc: StoredDocument, request: Request) -> Response:
    return _raw_json_response(doc.payload_json, doc.sha256, request)


def _payload_response(payload: Any, request: Request) -> Response:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return _raw_json_response(raw, digest, request)


def _is_safe_segment(segment: str) -> bool:
    if not segment or segment in (".", ".."):
        return False
    return "/" not in segment and "\\" not in segment and "\x00" not in segment


def _safe_static_file(base: Path, *parts: str) -> Path | None:
    if not all(_is_safe_segment(p) for p in parts):
        return None
    try:
        resolved_base = base.resolve()
        target = resolved_base.joinpath(*parts).resolve()
        if not target.is_relative_to(resolved_base) or not target.is_file():
            return None
    except OSError:
        return None
    return target


def _open_store_if_ready(config: ServerConfig) -> JfflStore | None:
    if not (config.db_path.is_file() and config.db_path.stat().st_size > 0):
        return None
    return JfflStore(config.db_path, readonly=True)


def _serve_league_doc(
    config: ServerConfig,
    slug: str,
    kind: str,
    request: Request,
    *,
    season: int | None = None,
    week: int | None = None,
) -> Response:
    store = _open_store_if_ready(config)
    if store is None:
        raise HTTPException(status_code=503, detail="Database not initialized")
    with store:
        if season is not None and week is not None:
            doc = store.get_snapshot(slug, season, week, kind)
        else:
            doc = store.get_document(slug, kind)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document not found: {slug}/{kind}")
    return _doc_response(doc, request)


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


def _resolve_runtime_artifact(config: ServerConfig, *parts: str) -> Path | None:
    """当托管 dist/ 时优先直出 preview-fusion/ 下的最新运行时产物（如长图与 build-info.json）。"""
    try:
        dist_dir = (config.root / "dist").resolve()
        if config.site_dir.resolve() == dist_dir:
            runtime_hit = _safe_static_file((config.root / "preview-fusion").resolve(), *parts)
            if runtime_hit is not None:
                return runtime_hit
    except OSError:
        pass
    return _safe_static_file(config.site_dir, *parts)


def _register_data_compat_routes(app: FastAPI, config: ServerConfig) -> None:
    @app.get("/build-info.json")
    def root_build_info_compat() -> Response:
        target = _resolve_runtime_artifact(config, "build-info.json")
        if target is not None:
            return FileResponse(target, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/周报长图.png")
    def root_long_report_compat() -> Response:
        target = _resolve_runtime_artifact(config, "周报长图.png")
        if target is not None:
            return FileResponse(target, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/data/{filename}")
    def data_root_compat(filename: str, request: Request) -> Response:
        if not _is_safe_segment(filename):
            raise HTTPException(status_code=404, detail="Not found")
        target: tuple[str, str] | None = None
        if filename in SHARED_DATA_MAP:
            target = (SHARED_LEAGUE_SLUG, SHARED_DATA_MAP[filename])
        elif filename in LEAGUE_DATA_MAP:
            target = (config.default_league, LEAGUE_DATA_MAP[filename])
        if target is not None:
            store = _open_store_if_ready(config)
            if store is not None:
                with store:
                    doc = store.get_document(target[0], target[1])
                if doc is not None:
                    return _doc_response(doc, request)
        fallback = _resolve_runtime_artifact(config, "data", filename)
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    # 单应用只保留一个已验证版本。缓存只读原始名单，核心成员权限仍按请求处理。
    validated_list: tuple[tuple[Any, ...], str, dict[str, Any], str] | None = None

    def list_signature(target: Path, season: int) -> tuple[Any, ...] | None:
        from src.players import registry

        paths = [target]
        paths.extend(
            config.root / str(spec["path"])
            for spec in registry.discover_snapshot_sources(config.root)
        )
        parts: list[Any] = [season]
        try:
            for path in paths:
                st = path.stat()
                parts.append(
                    (path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
                )
        except OSError:
            return None
        return tuple(parts)

    @app.get("/data/center/base-list.json")
    def center_base_list_compat(request: Request) -> Response:
        target = _resolve_base_list_file(config)
        if target is None:
            raise HTTPException(status_code=404, detail="Not found")
        from src.players import publish, registry

        target_season = registry.resolve_target_season(config.root)
        if target_season is None:
            raise HTTPException(status_code=404, detail="Not found")
        nonlocal validated_list
        signature = list_signature(target, target_season)
        cached = validated_list
        if cached is not None and cached[0] == signature:
            _, raw_text, doc, digest = cached
        else:
            raw_text, doc, errors = publish.load_valid_published(
                target, root=config.root, target_season=target_season
            )
            if raw_text is None or doc is None or errors:
                raise HTTPException(status_code=404, detail="Not found")
            digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            if signature is not None and signature == list_signature(target, target_season):
                validated_list = (signature, raw_text, doc, digest)
        core_paths = _resolve_core_paths(config)
        if core_paths["core"] is not None and not _is_core_filtered_base_list(doc):
            # 核心模式已启用但活动名单不是经核心过滤的精简版本：不得以全量名单兜底公开
            from src.players import base_list, core_roster, draft_supply

            membership = draft_supply.resolve_core_membership(
                core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
            if membership.ids is None:
                return JSONResponse(
                    {
                        "schema": "wb04b31-core-unavailable",
                        "state": "degraded",
                        "reason": "core_roster_unavailable",
                        "detail": "核心名单暂不可用，且当前基础名单不是已验证的精简版本；不提供全量名单。",
                    },
                    status_code=503,
                    headers={
                        "Cache-Control": "no-store",
                        "X-JFFL-Core-Status": "unavailable",
                        "X-JFFL-Env": config.env_name,
                    },
                )
            allowed_ids = set(membership.ids)
            rows = [
                row
                for row in doc.get("rows") or []
                if isinstance(row, Mapping)
                and (
                    str(row.get("espnId") or "").strip() in allowed_ids
                    or str(row.get("playerKey") or "").startswith("espn:")
                    and str(row.get("playerKey"))[5:] in allowed_ids
                )
            ]
            filtered_doc: dict[str, Any] = {
                **doc,
                "rows": rows,
                "counts": base_list._recount_rows(rows),
            }
            sources = [
                s
                for s in (doc.get("sources") or [])
                if isinstance(s, Mapping) and s.get("type") != "core_roster"
            ]
            sources.append(
                {
                    "id": "core_roster",
                    "type": "core_roster",
                    "label": "当季核心球员名单（降级回退过滤视图）",
                    "appliesTo": [],
                    "appliesToLabel": "全部已配置联盟",
                    "season": membership.season,
                    "weeks": [],
                    "week": None,
                    "coverage": f"核心名单 {len(rows)} 人（降级回退：{membership.source}）",
                    "observedAt": None,
                    "timeNote": None,
                    "note": "活动基础名单未含核心元数据；按回退核心成员即时过滤，不公开全量池",
                }
            )
            filtered_doc["sources"] = sources
            exclusions = dict(doc.get("exclusions") or {})
            exclusions["coreRoster"] = {
                "schema": core_roster.CORE_SCHEMA,
                "plan": membership.plan,
                "source": membership.source,
                "degraded": True,
                "sourceRows": len(doc.get("rows") or []),
                "publishedRows": len(rows),
                "excludedRows": len(doc.get("rows") or []) - len(rows),
                "policy": {
                    "plan": membership.plan,
                    "topRankedLimit": membership.top_limit,
                },
            }
            filtered_doc["exclusions"] = exclusions
            filtered_doc["dataVersion"] = base_list.compute_data_version(filtered_doc)
            raw_text = base_list.serialize_base_list(filtered_doc)
            digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        return _raw_json_response(raw_text, digest, request)

    def _draft_error(
        status_code: int,
        reason: str,
        *,
        schema: str,
        league: Any = None,
    ) -> JSONResponse:
        payload: dict[str, Any] = {"schema": schema, "state": "error", "reason": reason}
        if league is not None:
            payload["league"] = league
        return JSONResponse(
            payload,
            status_code=status_code,
            headers={"Cache-Control": "no-store", "X-JFFL-Env": config.env_name},
        )

    def _draft_json(
        raw_payload: dict[str, Any],
        etag: str | None,
        request: Request,
        *,
        no_store: bool = False,
    ) -> Response:
        if no_store:
            raw = json.dumps(raw_payload, ensure_ascii=False, separators=(",", ":"))
            return Response(
                content=raw,
                media_type="application/json; charset=utf-8",
                headers={
                    "Cache-Control": "no-store",
                    "Pragma": "no-cache",
                    "X-JFFL-Env": config.env_name,
                },
            )
        headers = {"Cache-Control": "no-cache", "X-JFFL-Env": config.env_name}
        if etag:
            headers["ETag"] = etag
            # 条件请求命中同一版本时返回 304，避免重复传输整份复盘 / 快照正文
            if _etag_matches(request.headers.get("if-none-match"), etag):
                return Response(status_code=304, headers=headers)
        raw = json.dumps(raw_payload, ensure_ascii=False, separators=(",", ":"))
        return Response(content=raw, media_type="application/json; charset=utf-8", headers=headers)

    @app.get("/data/center/draft-recap-2026.json")
    def draft_recap_2026(
        request: Request,
        league: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> Response:
        from src.players import draft_supply

        if league is None or not str(league).strip():
            return _draft_error(400, "missing_league", schema=draft_supply.RECAP_SCHEMA)
        if q is not None and len(q) > draft_supply.MAX_QUERY_LENGTH:
            return _draft_error(
                400, "query_too_long", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        core_paths = _resolve_core_paths(config)
        try:
            payload, etag = draft_supply.load_recap_payload(
                config.root,
                draft_data_dir=config.draft_data_dir,
                env_name=config.env_name,
                league=league,
                query=q,
                core_roster_path=core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
        except draft_supply.UnknownLeague:
            return _draft_error(
                404, "unknown_league", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        except draft_supply.DraftDataError as err:
            return _draft_error(
                503,
                str(err) or "recap_unavailable",
                schema=draft_supply.RECAP_SCHEMA,
                league=league,
            )
        except Exception:  # noqa: BLE001 - 数据供给失败不回退其他联盟或 200 伪造空态
            return _draft_error(
                503, "recap_read_failed", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        return _draft_json(payload, etag, request)

    @app.get("/data/center/draft-reference-2026.json")
    def draft_reference_2026(
        request: Request,
        season: int | None = Query(default=None),
    ) -> Response:
        from src.players import archive_reference

        try:
            payload, etag = archive_reference.load_reference_payload(
                config.root,
                draft_data_dir=config.draft_data_dir,
                site_dir=config.site_dir,
                env_name=config.env_name,
                preview_enabled=config.reference_preview,
                season=season,
                approval_enabled=config.reference_approval,
            )
        except archive_reference.ReferenceDataError as err:
            return _draft_error(
                503, str(err) or "reference_invalid", schema=archive_reference.REFERENCE_SCHEMA
            )
        except Exception:  # noqa: BLE001 - 读取异常不返回任何离线行
            return _draft_error(
                503, "reference_read_failed", schema=archive_reference.REFERENCE_SCHEMA
            )
        # 预览、内部测试批准（state=approved）与所有空态 / 被阻止响应禁止任何缓存（含浏览器与 CDN），
        # 且不返回 ETag 触发 304；仅正式展示状态（state=ok，含正式公开展示批准路径）保留
        # no-cache + ETag 条件请求。撤销批准文件后回到 no-store 空态，旧 If-None-Match 不会命中 304。
        no_store = payload.get("state") != "ok"
        return _draft_json(payload, None if no_store else etag, request, no_store=no_store)

    @app.get("/data/center/draft-snapshot-2027.json")
    def draft_snapshot_2027(
        request: Request,
        league: str | None = Query(default=None),
        source: str | None = Query(default=None),
        scoring: str | None = Query(default=None),
    ) -> Response:
        from src.players import draft_supply

        if league is None or not str(league).strip():
            return _draft_error(400, "missing_league", schema=draft_supply.SNAPSHOT_QUERY_SCHEMA)
        core_paths = _resolve_core_paths(config)
        try:
            payload, etag, status_code = draft_supply.load_snapshot_payload(
                root=config.root,
                db_path=config.db_path,
                env_name=config.env_name,
                league=league,
                source=source,
                scoring=scoring,
                core_roster_path=core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
        except draft_supply.UnknownLeague:
            return _draft_error(
                404,
                "unknown_league",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        except draft_supply.DraftDataError as err:
            return _draft_error(
                503,
                str(err) or "snapshot_unavailable",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        except Exception:  # noqa: BLE001
            return _draft_error(
                503,
                "snapshot_read_failed",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        if status_code != 200:
            return _draft_error(
                status_code,
                str(payload.get("reason") or "snapshot_unavailable"),
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        return _draft_json(payload, etag, request)

    @app.get("/data/{slug}/{filename}")
    def data_league_compat(slug: str, filename: str, request: Request) -> Response:
        if not _is_safe_segment(slug) or not _is_safe_segment(filename):
            raise HTTPException(status_code=404, detail="Not found")
        if filename in LEAGUE_DATA_MAP:
            store = _open_store_if_ready(config)
            if store is not None:
                with store:
                    doc = store.get_document(slug, LEAGUE_DATA_MAP[filename])
                if doc is not None:
                    return _doc_response(doc, request)
        fallback = _resolve_runtime_artifact(config, "data", slug, filename)
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/atlas/data/atlas-index.json")
    def atlas_index_compat(request: Request) -> Response:
        store = _open_store_if_ready(config)
        if store is not None:
            with store:
                doc = store.get_atlas_index()
            if doc is not None:
                return _doc_response(doc, request)
        fallback = _safe_static_file(config.site_dir / "atlas" / "data", "atlas-index.json")
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/atlas/data/players-{pos}.json")
    def atlas_pos_compat(pos: str, request: Request) -> Response:
        if not _is_safe_segment(pos):
            raise HTTPException(status_code=404, detail="Not found")
        store = _open_store_if_ready(config)
        if store is not None:
            with store:
                fast_tag = store.get_atlas_position_etag_digest(pos)
                if fast_tag is not None:
                    etag = f'"{fast_tag[1][:16]}"'
                    if _etag_matches(request.headers.get("if-none-match"), etag):
                        return Response(
                            status_code=304,
                            headers={"ETag": etag, "Cache-Control": "no-cache"},
                        )
                raw_pair = store.get_atlas_position_bundle_raw(pos)
            if raw_pair is not None:
                return _raw_json_response(raw_pair[0], raw_pair[1], request)
        fallback = _safe_static_file(
            config.site_dir / "atlas" / "data", f"players-{pos.lower()}.json"
        )
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")


def _resolve_base_list_file(config: ServerConfig) -> Path | None:
    """解析独立运行目录中的基础名单文件；未配置、越界、软链接或缺失时返回 None。"""
    if config.base_list_dir is None:
        return None
    from src.players import publish

    try:
        runtime_dir = publish.resolve_runtime_dir(
            config.root, runtime_dir=config.base_list_dir, site_dir=config.site_dir
        )
        target = publish.active_file_path(runtime_dir)
        if target.is_symlink() or not target.is_file():
            return None
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(runtime_dir):
            return None
        return resolved_target
    except (OSError, ValueError):
        return None


def _is_core_filtered_base_list(doc: Mapping[str, Any]) -> bool:
    """判断活动基础名单是否为经核心名单过滤的**已验证且可发布**精简版本。"""
    if not isinstance(doc, Mapping):
        return False
    rows = doc.get("rows")
    sources = doc.get("sources")
    exclusions = doc.get("exclusions")
    if not isinstance(rows, list) or not rows or not isinstance(exclusions, Mapping):
        return False
    meta = exclusions.get("coreRoster")
    if not isinstance(meta, Mapping):
        return False
    if meta.get("publishedRows") != len(rows):
        return False
    if meta.get("publishable") is not True:
        return False
    return isinstance(sources, list) and any(
        isinstance(item, Mapping) and item.get("type") == "core_roster" for item in sources
    )


def _resolve_core_paths(config: ServerConfig) -> dict[str, Path | None]:
    """解析核心名单相关路径：主文件、上一有效副本、已验证精简基础名单。

    仅在 ``config.core_roster_enabled`` 显式启用（或显式给出 ``JFFL_CORE_ROSTER_FILE``）
    时进入核心模式；未启用时全部返回 None，供给层保持 B.4 legacy 行为。
    启用后即使主文件缺失也返回路径，由供给层按回退链处理，**绝不**退回全量池。
    """
    from src.players import core_roster, publish

    env_raw = os.environ.get("JFFL_CORE_ROSTER_FILE", "").strip()
    if not config.core_roster_enabled and not env_raw:
        return {"core": None, "previous": None, "base_list": None}
    base_path = _resolve_base_list_file(config)
    if env_raw:
        candidate = Path(env_raw).expanduser()
        previous = candidate.with_name(f"{candidate.stem}.prev{candidate.suffix or '.json'}")
        return {"core": candidate, "previous": previous, "base_list": base_path}
    if config.base_list_dir is not None:
        try:
            runtime_dir = publish.resolve_runtime_dir(
                config.root, runtime_dir=config.base_list_dir, site_dir=config.site_dir
            )
            core_path = runtime_dir / core_roster.CORE_FILENAME
            previous_path = runtime_dir / core_roster.CORE_PREV_FILENAME
            fallback_base = (
                base_path if base_path is not None else runtime_dir / publish.BASE_LIST_FILENAME
            )
            return {"core": core_path, "previous": previous_path, "base_list": fallback_base}
        except (OSError, ValueError):
            pass
    # 已显式启用但无法定位运行目录：仍按核心模式处理（路径必然缺失），
    # 由供给层走回退链直至 unavailable，绝不回落到 10,960 全量公开名单。
    expected = config.root / "data" / "center" / config.env_name
    return {
        "core": expected / core_roster.CORE_FILENAME,
        "previous": expected / core_roster.CORE_PREV_FILENAME,
        "base_list": base_path if base_path is not None else expected / publish.BASE_LIST_FILENAME,
    }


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
