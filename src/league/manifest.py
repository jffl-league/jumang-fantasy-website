"""生成前端多盟清单 preview-fusion/data/leagues.json（仅含公开元数据，零凭据）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.config import (
    get_default_league_slug,
    list_configured_leagues,
    resolve_league_context,
)
from src.common.io import atomic_write
from src.league.builder import extract_public_rules


def _site_rel(site_dir: Path, target: Path, fallback: str) -> str:
    try:
        return target.resolve().relative_to(site_dir.resolve()).as_posix()
    except ValueError:
        return fallback


def build_leagues_manifest(root: Path) -> dict[str, Any]:
    """扫描已配置的联盟，生成前端联盟注册清单（不包含任何 Cookie / Token）。"""
    site_dir = root / "preview-fusion"
    slugs = list_configured_leagues(root)
    entries: list[dict[str, Any]] = []

    for slug in slugs:
        try:
            ctx = resolve_league_context(root, slug)
        except ValueError:
            continue
        league_file = ctx.data_dir / "league.json"
        if not league_file.is_file():
            continue
        try:
            league_data = json.loads(league_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(league_data, dict):
            continue

        rules = league_data.get("rules")
        if not isinstance(rules, dict):
            rules = extract_public_rules(ctx.config)

        raw_brand = ctx.config.get("brand")
        brand: dict[str, Any] = dict(raw_brand) if isinstance(raw_brand, dict) else {}
        brand.setdefault("title", ctx.config.get("name") or league_data.get("leagueName") or slug)
        brand.setdefault("code", str(ctx.slug).upper())

        entries.append(
            {
                "slug": ctx.slug,
                "name": ctx.config.get("name") or league_data.get("leagueName") or ctx.slug,
                "shortName": ctx.config.get("shortName") or ctx.config.get("name") or ctx.slug,
                "leagueId": league_data.get("leagueId") or ctx.config.get("defaultLeagueId"),
                "season": league_data.get("season"),
                "week": league_data.get("week"),
                "dataDir": _site_rel(site_dir, ctx.data_dir, f"data/{ctx.slug}"),
                "longReport": _site_rel(
                    site_dir, ctx.long_report_file, f"data/{ctx.slug}/周报长图.png"
                ),
                "buildInfo": _site_rel(
                    site_dir, ctx.build_info_file, f"data/{ctx.slug}/build-info.json"
                ),
                "syncStatus": _site_rel(
                    site_dir, ctx.sync_status_file, f"data/{ctx.slug}/sync-status.json"
                ),
                "scoring": _site_rel(
                    site_dir, ctx.data_dir / "scoring.json", f"data/{ctx.slug}/scoring.json"
                ),
                "brand": brand,
                "rules": rules,
                "capabilities": {
                    "pbp": (
                        (ctx.data_dir / "pbp-manifest.json").is_file()
                        and (ctx.data_dir / "pbp-snapshot.json").is_file()
                    ),
                    "report": (ctx.data_dir / "friend-report.json").is_file(),
                    "longReport": ctx.long_report_file.is_file(),
                    "scoring": (ctx.data_dir / "scoring.json").is_file(),
                },
            }
        )

    configured_default = get_default_league_slug(root)
    default_slug = (
        configured_default
        if any(e["slug"] == configured_default for e in entries)
        else (entries[0]["slug"] if entries else configured_default)
    )
    return {
        "schemaVersion": 1,
        "defaultLeague": default_slug,
        "generatedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "leagues": entries,
    }


def write_leagues_manifest(root: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """幂等原子写入 preview-fusion/data/leagues.json；实质未变时不刷时间戳。"""
    manifest = build_leagues_manifest(root)
    out_path = root / "preview-fusion" / "data" / "leagues.json"
    if out_path.is_file():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            if (
                isinstance(old, dict)
                and old.get("defaultLeague") == manifest["defaultLeague"]
                and old.get("leagues") == manifest["leagues"]
            ):
                return {"status": "NO_CHANGE", "count": len(manifest["leagues"])}
        except Exception:
            pass

    if dry_run:
        return {"status": "DRY_RUN", "count": len(manifest["leagues"])}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        out_path,
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return {"status": "BUILT", "count": len(manifest["leagues"])}
