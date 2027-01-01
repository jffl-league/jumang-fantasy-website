"""FastAPI 服务配置、安全路径校验、ETag/JSON 响应与运行时数据路径解析。"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import Response

from src.common.config import REPO_ROOT, get_default_league_slug
from src.db.schema import default_db_path
from src.db.store import JfflStore, StoredDocument
from src.server.scheduler import DEFAULT_PAUSE_FILE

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
