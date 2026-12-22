"""项目配置文件、双层规则合并、LeagueContext 与凭据加载（进程环境变量 > /etc/jffl/env.d/*.env > 根目录 .env）。"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SYSTEM_ENV_DIR = Path("/etc/jffl/env.d")
SUBPROCESS_STRIP_ENV_KEYS: tuple[str, ...] = (
    "NODE_CHANNEL_FD",
    "NODE_CHANNEL_SERIALIZATION_MODE",
)


def clean_subprocess_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """构造剥离父进程 PM2/Node IPC 残留变量的子进程环境，防止子 Node 进程触发 SIGABRT (-6)。"""
    env = dict(os.environ if base_env is None else base_env)
    for key in SUBPROCESS_STRIP_ENV_KEYS:
        env.pop(key, None)
    return env


@dataclass(frozen=True)
class LeagueContext:
    """单个联盟在指定工作根目录下的生效规则与隔离路径上下文。"""

    slug: str
    root: Path
    config: dict[str, Any]
    data_dir: Path
    raw_dir: Path
    backup_sync_dir: Path
    backup_pbp_dir: Path
    pbp_cache_dir: Path
    bye_weeks_file: Path
    sync_status_file: Path
    long_report_file: Path
    build_info_file: Path
    credential_env_prefix: str = ""


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并配置字典（dict 深合并，list 与标量由 override 覆盖，不修改入参）。"""
    merged: dict[str, Any] = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def _read_json_dict(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _resolve_config_root(root: Path | None) -> Path:
    if root is not None:
        cfg_dir = root / "config"
        if (
            (cfg_dir / "league.json").is_file()
            or (cfg_dir / "rules" / "common.json").is_file()
            or (cfg_dir / "leagues").is_dir()
        ):
            return root
    return REPO_ROOT


def _load_index(cfg_root: Path) -> dict[str, Any]:
    index_path = cfg_root / "config" / "league.json"
    if index_path.is_file():
        return _read_json_dict(index_path)
    return {}


def get_default_league_slug(root: Path | None = None) -> str:
    """返回配置中声明的默认主盟 slug（默认 elite）。"""
    cfg_root = _resolve_config_root(root)
    index = _load_index(cfg_root)
    raw = str(index.get("defaultLeague") or "elite").strip()
    return raw or "elite"


def _league_sort_key(leagues_dir: Path, slug: str, default_slug: str) -> tuple[int, int, str]:
    order = 100
    path = leagues_dir / f"{slug}.json"
    if path.is_file():
        try:
            raw_order = _read_json_dict(path).get("order")
            if isinstance(raw_order, int) and not isinstance(raw_order, bool):
                order = raw_order
        except Exception:
            pass
    return (0 if slug == default_slug else 1, order, slug)


def list_configured_leagues(root: Path | None = None, *, enabled_only: bool = False) -> list[str]:
    """返回已配置的联盟 slug 列表（单源发现 config/leagues/*.json，兼容 league.json 排序）。"""
    cfg_root = _resolve_config_root(root)
    index = _load_index(cfg_root)
    default_slug = str(index.get("defaultLeague") or "elite").strip() or "elite"
    declared = index.get("leagues")
    leagues_dir = cfg_root / "config" / "leagues"
    discovered = (
        [p.stem for p in leagues_dir.glob("*.json") if p.is_file()] if leagues_dir.is_dir() else []
    )
    if isinstance(declared, list) and declared:
        slugs: list[str] = []
        seen: set[str] = set()
        for item in declared:
            s = str(item).strip()
            if s and s not in seen:
                slugs.append(s)
                seen.add(s)
        extras = sorted(
            (s for s in discovered if s not in seen),
            key=lambda s: _league_sort_key(leagues_dir, s, default_slug),
        )
        slugs.extend(extras)
    elif discovered:
        slugs = sorted(
            discovered,
            key=lambda s: _league_sort_key(leagues_dir, s, default_slug),
        )
    else:
        slugs = [default_slug]

    if not enabled_only or not leagues_dir.is_dir():
        return slugs

    enabled: list[str] = []
    for slug in slugs:
        if not (leagues_dir / f"{slug}.json").is_file():
            continue
        cfg = load_league_config(cfg_root, league=slug)
        if bool(cfg.get("syncEnabled", True)):
            enabled.append(slug)
    return enabled


def load_league_config(root: Path | None = None, league: str | None = None) -> dict[str, Any]:
    """读取双层配置（common.json + leagues/<slug>.json）或回退兼容 config/league.json。

    显式指定 league 且找不到对应 config/leagues/<slug>.json 时，立即抛出 ValueError。
    """
    cfg_root = _resolve_config_root(root)
    cfg_dir = cfg_root / "config"
    index = _load_index(cfg_root)

    common_path = cfg_dir / "rules" / "common.json"
    if not common_path.is_file() and cfg_root != REPO_ROOT:
        repo_common = REPO_ROOT / "config" / "rules" / "common.json"
        if repo_common.is_file() and (cfg_dir / "leagues").is_dir():
            common_path = repo_common

    leagues_dir = cfg_dir / "leagues"
    has_two_layer = common_path.is_file() or leagues_dir.is_dir()

    if league is not None:
        slug = league.strip()
        if not slug:
            raise ValueError("League slug cannot be empty")
        league_path = leagues_dir / f"{slug}.json"
        if not league_path.is_file():
            raise ValueError(f"Unknown league: {slug}")
        common = _read_json_dict(common_path) if common_path.is_file() else {}
        override = _read_json_dict(league_path)
        merged = deep_merge(common, override)
        merged.setdefault("slug", slug)
        return merged

    if has_two_layer:
        default_slug = str(index.get("defaultLeague") or "elite")
        league_path = leagues_dir / f"{default_slug}.json"
        if league_path.is_file():
            common = _read_json_dict(common_path) if common_path.is_file() else {}
            override = _read_json_dict(league_path)
            merged = deep_merge(common, override)
            merged.setdefault("slug", default_slug)
            return merged

    if index:
        return index
    repo_index = REPO_ROOT / "config" / "league.json"
    if repo_index.is_file():
        return _read_json_dict(repo_index)
    return {}


def _resolve_rel(base: Path, raw_path: Any, fallback: Path) -> Path:
    if isinstance(raw_path, str) and raw_path.strip():
        p = Path(raw_path.strip())
        return p if p.is_absolute() else (base / p)
    return fallback


def resolve_league_context(root: Path | None = None, league: str | None = None) -> LeagueContext:
    """解析指定工作目录与联盟 slug 的完整配置与隔离路径上下文。"""
    work_root = root.resolve() if root is not None else REPO_ROOT
    cfg_root = _resolve_config_root(work_root)
    index = _load_index(cfg_root)
    default_slug = str(index.get("defaultLeague") or "elite")

    effective = load_league_config(work_root, league=league)
    slug = str(league or effective.get("slug") or default_slug)
    is_default = slug == default_slug
    raw_paths = effective.get("paths")
    paths_cfg: dict[str, Any] = raw_paths if isinstance(raw_paths, dict) else {}

    if is_default:
        default_data_dir = work_root / "preview-fusion" / "data"
        default_raw_dir = work_root / "espn_raw"
        default_backup_sync = work_root / "_backup_sync"
        default_backup_pbp = work_root / "_backup_pbp"
        default_long_report = work_root / "preview-fusion" / "周报长图.png"
        default_build_info = work_root / "preview-fusion" / "build-info.json"
        default_sync_status = default_data_dir / "sync-status.json"
    else:
        default_data_dir = work_root / "preview-fusion" / "data" / slug
        default_raw_dir = work_root / "espn_raw" / slug
        default_backup_sync = work_root / "_backup_sync" / slug
        default_backup_pbp = work_root / "_backup_pbp" / slug
        default_long_report = default_data_dir / "周报长图.png"
        default_build_info = default_data_dir / "build-info.json"
        default_sync_status = default_data_dir / "sync-status.json"

    data_dir = _resolve_rel(work_root, paths_cfg.get("dataDir"), default_data_dir)
    raw_dir = _resolve_rel(work_root, paths_cfg.get("rawDir"), default_raw_dir)
    backup_sync_dir = _resolve_rel(work_root, paths_cfg.get("backupSyncDir"), default_backup_sync)
    backup_pbp_dir = _resolve_rel(work_root, paths_cfg.get("backupPbpDir"), default_backup_pbp)
    long_report_file = _resolve_rel(work_root, paths_cfg.get("longReport"), default_long_report)
    build_info_file = _resolve_rel(work_root, paths_cfg.get("buildInfo"), default_build_info)
    sync_status_file = _resolve_rel(work_root, paths_cfg.get("syncStatus"), default_sync_status)

    league_bye = data_dir / "bye-weeks.json"
    shared_bye = work_root / "preview-fusion" / "data" / "bye-weeks.json"
    bye_weeks_file = league_bye if league_bye.is_file() else shared_bye

    from src.pbp.nflverse import resolve_pbp_cache_dir

    return LeagueContext(
        slug=slug,
        root=work_root,
        config=effective,
        data_dir=data_dir,
        raw_dir=raw_dir,
        backup_sync_dir=backup_sync_dir,
        backup_pbp_dir=backup_pbp_dir,
        pbp_cache_dir=resolve_pbp_cache_dir(work_root),
        bye_weeks_file=bye_weeks_file,
        sync_status_file=sync_status_file,
        long_report_file=long_report_file,
        build_info_file=build_info_file,
        credential_env_prefix=str(effective.get("credentialEnvPrefix") or ""),
    )


def _parse_dotenv_lines(content: str) -> dict[str, str]:
    """解析 dotenv 文本为键值对（跳过空行与注释，剥离可选 export 与成对引号）。"""
    parsed: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        parsed[key] = val
    return parsed


def _read_env_file(path: Path) -> dict[str, str] | None:
    """读取单个 env 文件；文件不存在或无权限等 OSError 时返回 None。"""
    try:
        if not path.is_file():
            return None
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return _parse_dotenv_lines(content)


def _resolve_system_env_dir(env_dir: Path | None) -> Path | None:
    """解析系统级凭据目录（支持显式参数与 JFFL_ENV_DIR 覆盖）。"""
    if env_dir is not None:
        return env_dir
    if "JFFL_ENV_DIR" in os.environ:
        raw = os.environ["JFFL_ENV_DIR"].strip()
        return Path(raw) if raw else None
    return DEFAULT_SYSTEM_ENV_DIR if os.name == "posix" else None


def _load_system_env_dir(env_dir: Path | None) -> tuple[bool, dict[str, str]]:
    """按文件名字典序读取 *.env；目录缺失或无权限时静默跳过。"""
    if env_dir is None:
        return False, {}
    try:
        env_files = sorted(env_dir.glob("*.env"))
    except OSError:
        return False, {}
    loaded_any = False
    merged: dict[str, str] = {}
    for env_file in env_files:
        parsed = _read_env_file(env_file)
        if parsed is None:
            continue
        loaded_any = True
        for key, val in parsed.items():
            if val != "":
                merged[key] = val
    return loaded_any, merged


def _inject_env_defaults(values: dict[str, str]) -> None:
    """将非空键值对注入进程环境变量（不覆盖已存在的非空值）。"""
    for key, val in values.items():
        if val != "" and not os.environ.get(key):
            os.environ[key] = val


def load_dotenv_if_present(root: Path, *, env_dir: Path | None = None) -> bool:
    """按优先级加载凭据：进程环境变量 > /etc/jffl/env.d/*.env > 项目根目录 .env。"""
    sys_loaded, sys_values = _load_system_env_dir(_resolve_system_env_dir(env_dir))
    _inject_env_defaults(sys_values)

    local_values = _read_env_file(root / ".env")
    if local_values is not None:
        _inject_env_defaults(local_values)

    return sys_loaded or (local_values is not None)
