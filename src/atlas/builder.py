"""图鉴 8 位置数据管道主构建器：聚合、合格池筛选、多盟实时计分、E–S+ 评级与分片导出。"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from src.atlas.aggregators import (
    aggregate_idp_panels,
    aggregate_kicker_panels,
    aggregate_qb_panels,
    aggregate_rb_panels,
    aggregate_receiver_panels,
    load_players_meta,
    load_snap_totals,
)
from src.atlas.inspect import inspect_season
from src.atlas.loader import (
    _build_axis_inputs,
    _compute_scores_by_league,
    _load_reg_player_weeks,
    _mean_non_null,
    _safe_div,
)
from src.atlas.positions import (
    ATLAS_POSITIONS,
    POSITION_AXIS_SPECS,
    POSITION_LABELS_ZH,
    is_player_qualified,
)
from src.atlas.ratings import TIER_COLORS, TIERS, compute_position_ratings
from src.common.config import (
    get_default_league_slug,
    list_configured_leagues,
    resolve_league_context,
)
from src.common.io import atomic_write
from src.pbp.nflverse import ASSET_NAME, ATLAS_TABLES, ensure_atlas_parquet, resolve_pbp_cache_dir

_APPROVED_SCORING_KEYS_FILE = Path(__file__).with_name("scoring_keys_2026.json")
_APPROVED_SCORING_SPEC: dict[str, Any] | None = None

__all__ = [
    "_APPROVED_SCORING_KEYS_FILE",
    "_APPROVED_SCORING_SPEC",
    "_build_axis_inputs",
    "_compute_scores_by_league",
    "_load_reg_player_weeks",
    "_mean_non_null",
    "_safe_div",
    "build_atlas",
    "compute_atlas_inputs_sha256",
    "inspect_season",
    "load_league_scoring_map",
]


def _approved_scoring_spec() -> dict[str, Any]:
    """读取并缓存整份已审核清单；清单缺失、损坏或名单字段无效时拒绝。"""
    global _APPROVED_SCORING_SPEC
    if _APPROVED_SCORING_SPEC is None:
        doc = _strict_json_object(_APPROVED_SCORING_KEYS_FILE.read_text(encoding="utf-8"))
        spec_season = doc.get("season")
        if isinstance(spec_season, bool) or not isinstance(spec_season, int):
            raise ValueError("approved scoring spec: invalid season")
        leagues = doc.get("verifiedLeagues")
        if (
            not isinstance(leagues, list)
            or not leagues
            or any(isinstance(s, bool) or not isinstance(s, str) or not s.strip() for s in leagues)
            or len(set(leagues)) != len(leagues)
        ):
            raise ValueError("approved scoring spec: invalid verifiedLeagues")
        keys = doc.get("keys")
        if (
            not isinstance(keys, list)
            or not keys
            or any(not isinstance(k, str) or not k.strip() for k in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("approved scoring spec: invalid keys")
        _APPROVED_SCORING_SPEC = {
            "season": spec_season,
            "verifiedLeagues": frozenset(leagues),
            "keys": frozenset(keys),
        }
    return _APPROVED_SCORING_SPEC


def _strict_json_object(text: str) -> dict[str, Any]:
    """解析 JSON 对象并拒绝顶层或嵌套重复键。"""

    def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate JSON key: {key}")
            out[key] = value
        return out

    doc = json.loads(text, object_pairs_hook=_no_duplicates)
    if not isinstance(doc, dict):
        raise ValueError("root must be a JSON object")
    return doc


def _validate_scoring_doc(
    doc: dict[str, Any],
    *,
    slug: str,
    season: int,
    league_id: int | None,
    approved_keys: frozenset[str] | None,
) -> dict[str, float]:
    """仅接受身份一致、结构完整且（已审核赛季与联盟）键集合完整的同盟同季规则，否则拒绝。"""
    for field, expected in (("leagueSlug", slug), ("slug", slug)):
        actual = doc.get(field)
        if field in doc and actual != expected:
            raise ValueError(f"{field} mismatch: {actual!r} != {expected!r}")
    if "season" in doc:
        actual_season = doc["season"]
        if (
            isinstance(actual_season, bool)
            or not isinstance(actual_season, int)
            or actual_season != season
        ):
            raise ValueError(f"season mismatch: {actual_season!r} != {season!r}")
    if "leagueId" in doc and league_id is not None and str(doc["leagueId"]) != str(league_id):
        raise ValueError(f"leagueId mismatch: {doc['leagueId']!r} != {league_id!r}")
    full_identity = all(k in doc for k in ("leagueSlug", "leagueId", "season"))
    if not full_identity and (league_id is not None or approved_keys is not None):
        raise ValueError("missing identity fields (leagueSlug/leagueId/season)")

    raw_rules = doc.get("rules")
    if not isinstance(raw_rules, dict) or not raw_rules:
        raise ValueError("rules must be a non-empty object; missing=rules")
    rules: dict[str, float] = {}
    for key, value in raw_rules.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"invalid rule key: {key!r}")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"invalid rule value: {key}={value!r}")
        rules[key] = float(value)

    if approved_keys is not None:
        missing = sorted(approved_keys - set(rules))
        extra = sorted(set(rules) - approved_keys)
        if missing or extra:
            raise ValueError(
                f"incomplete or altered rule set; missing={','.join(missing)}; "
                f"unexpected={','.join(extra)}"
            )
    return rules


def _default_scoring_season(root: Path) -> int:
    """未显式传入赛季时读取配置声明的默认赛季。"""
    index = json.loads((root / "config" / "league.json").read_text(encoding="utf-8"))
    common_path = root / "config" / "rules" / "common.json"
    common = json.loads(common_path.read_text(encoding="utf-8")) if common_path.is_file() else {}
    return int(index.get("season") or common.get("defaultSeason") or 2026)


def load_league_scoring_map(root: Path, season: int | None = None) -> dict[str, dict[str, Any]]:
    """按 config/league.json 加载各启用联盟已验证的公开计分规则；无可信数据时终止构建。"""
    slugs = list_configured_leagues(root, enabled_only=True)
    if not slugs:
        slugs = [get_default_league_slug(root)]
    target_season = int(season) if season is not None else _default_scoring_season(root)
    try:
        spec = _approved_scoring_spec()
    except Exception as exc:
        raise RuntimeError(
            f"Atlas scoring rules unavailable: approved scoring spec rejected ({exc})"
        ) from exc
    approved_keys = spec["keys"] if spec["season"] == target_season else None
    verified_leagues: frozenset[str] = spec["verifiedLeagues"]

    scoring_map: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for slug in slugs:
        ctx = resolve_league_context(root, slug)
        scoring_path = ctx.data_dir / "scoring.json"
        league_id = ctx.config.get("defaultLeagueId")
        scoped_keys = approved_keys if slug in verified_leagues else None
        try:
            if scoped_keys is not None and league_id is None:
                raise ValueError("missing config defaultLeagueId")
            doc = _strict_json_object(scoring_path.read_text(encoding="utf-8"))
            rules = _validate_scoring_doc(
                doc,
                slug=slug,
                season=target_season,
                league_id=int(league_id) if league_id is not None else None,
                approved_keys=scoped_keys,
            )
        except Exception as exc:
            errors.append(f"{slug}/{target_season}: {scoring_path.name} rejected ({exc})")
            continue
        scoring_map[slug] = {
            "slug": slug,
            "name": str(ctx.config.get("name") or slug),
            "shortName": str(ctx.config.get("shortName") or slug),
            "source": "scoring.json",
            "rules": rules,
        }
    if errors:
        raise RuntimeError("Atlas scoring rules unavailable: " + "; ".join(errors))
    return scoring_map


def _normalize_table_fingerprint(entry: Mapping[str, Any] | None) -> dict[str, Any]:
    raw = entry or {}
    sha = str(raw.get("sha256") or "")
    size = int(raw.get("bytes") or 0)
    status = str(raw.get("status") or "")
    if not sha and size == 0:
        status = "missing"
    return {"status": status, "sha256": sha, "bytes": size}


def compute_atlas_inputs_sha256(
    season: int,
    tables_report: Mapping[str, Mapping[str, Any]],
    scoring_map: Mapping[str, Mapping[str, Any]],
    default_slug: str,
) -> str:
    """计算图鉴输入（各表状态/哈希 + 各联盟公开计分规则）的确定性指纹。"""
    payload = {
        "schemaVersion": 1,
        "positionRuleVersion": 2,
        "season": int(season),
        "defaultLeague": str(default_slug),
        "tables": {
            key: _normalize_table_fingerprint(tables_report.get(key)) for key in ATLAS_TABLES
        },
        "scoringByLeague": {
            slug: {
                "name": str((info or {}).get("name") or slug),
                "shortName": str((info or {}).get("shortName") or slug),
                "rules": {
                    str(k): float(v) for k, v in sorted(((info or {}).get("rules") or {}).items())
                },
            }
            for slug, info in sorted(scoring_map.items())
        },
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _no_change_summary(
    existing: Mapping[str, Any],
    *,
    season: int,
    target_dir: Path,
    default_slug: str,
    inputs_sha: str,
) -> dict[str, Any]:
    pos_meta = existing.get("positions")
    pos_map = pos_meta if isinstance(pos_meta, dict) else {}
    roster_raw = existing.get("roster")
    roster_list = roster_raw if isinstance(roster_raw, list) else []
    return {
        "status": "NO_CHANGE",
        "changed": False,
        "season": season,
        "weeksReg": existing.get("weeksReg") or [],
        "outDir": str(target_dir),
        "defaultLeague": default_slug,
        "totalPlayers": len(roster_list),
        "positionCounts": {
            pos: int((pos_map.get(pos) or {}).get("count", 0)) for pos in ATLAS_POSITIONS
        },
        "degradedFeatures": existing.get("degradedFeatures") or [],
        "inputsSha256": inputs_sha,
        "shards": {},
    }


def _try_fast_no_change(
    root: Path,
    season: int,
    *,
    target_dir: Path,
    scoring_map: Mapping[str, Mapping[str, Any]],
    default_slug: str,
    offline: bool,
) -> tuple[dict[str, Any] | None, bool]:
    """在全表 pyarrow 扫描前快速校验文件哈希与计分规则指纹；返回 (no_change_summary, synced_online)。"""
    index_path = target_dir / "atlas-index.json"
    all_shards_exist = all(
        (target_dir / f"players-{pos.lower()}.json").is_file() for pos in ATLAS_POSITIONS
    )
    if not (index_path.is_file() and all_shards_exist):
        return None, False
    try:
        existing = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception:
        return None, False
    if (
        not isinstance(existing, dict)
        or existing.get("season") != season
        or not isinstance(existing.get("inputsSha256"), str)
    ):
        return None, False

    try:
        paths, _changed, meta = ensure_atlas_parquet(root, season, force=False, offline=offline)
    except Exception:
        return None, False

    synced_online = not offline
    fast_tables: dict[str, dict[str, Any]] = {}
    for key in ATLAS_TABLES:
        m = meta.get(key) if isinstance(meta.get(key), dict) else {}
        if key in paths and m:
            fast_tables[key] = {
                "status": "ok",
                "sha256": str(m.get("sha256") or ""),
                "bytes": int(m.get("bytes") or 0),
            }
        else:
            fast_tables[key] = {"status": "missing", "sha256": "", "bytes": 0}

    fast_sha = compute_atlas_inputs_sha256(season, fast_tables, scoring_map, default_slug)
    if existing.get("inputsSha256") == fast_sha:
        _atlas_progress(f"[ATLAS] 快速指纹命中未变化（{fast_sha[:12]}），跳过扫表与重建")
        return (
            _no_change_summary(
                existing,
                season=season,
                target_dir=target_dir,
                default_slug=default_slug,
                inputs_sha=fast_sha,
            ),
            synced_online,
        )
    return None, synced_online


def _atlas_progress(msg: str) -> None:
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def build_atlas(
    root: Path,
    season: int,
    *,
    out_dir: Path | None = None,
    offline: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """构建 8 位置全量图鉴 JSON 分片与索引（含多盟动态计分原料、增量跳过与 E–S+ 评级）。"""
    import duckdb

    target_dir = (out_dir or (root / "preview-fusion" / "atlas" / "data")).resolve()
    scoring_map = load_league_scoring_map(root, season)
    default_slug = get_default_league_slug(root)
    if default_slug not in scoring_map:
        default_slug = next(iter(scoring_map.keys()))

    synced_online = False
    if not force:
        fast_res, synced_online = _try_fast_no_change(
            root,
            season,
            target_dir=target_dir,
            scoring_map=scoring_map,
            default_slug=default_slug,
            offline=offline,
        )
        if fast_res is not None:
            return fast_res

    _atlas_progress(f"[ATLAS] [1/3] 体检/同步 {season} 常规赛 nflverse 数据表...")
    report = inspect_season(root, season, offline=(offline or synced_online), force=force)
    if not report["readyForAtlas"]:
        missing = ", ".join(report["missingRequired"])
        raise RuntimeError(f"Atlas {season} 数据体检未就绪，缺少必需表: {missing}")

    inputs_sha = compute_atlas_inputs_sha256(season, report["tables"], scoring_map, default_slug)
    index_path = target_dir / "atlas-index.json"
    all_shards_exist = all(
        (target_dir / f"players-{pos.lower()}.json").is_file() for pos in ATLAS_POSITIONS
    )
    if not force and index_path.is_file() and all_shards_exist:
        try:
            existing = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception:
            existing = None
        if (
            isinstance(existing, dict)
            and existing.get("inputsSha256") == inputs_sha
            and existing.get("season") == season
        ):
            _atlas_progress(f"[ATLAS] 输入指纹未变化（{inputs_sha[:12]}），跳过重建")
            return _no_change_summary(
                existing,
                season=season,
                target_dir=target_dir,
                default_slug=default_slug,
                inputs_sha=inputs_sha,
            )

    cache = resolve_pbp_cache_dir(root)
    pbp_path = cache / ASSET_NAME["pbp"].format(season=season)
    games_path = cache / ASSET_NAME["games"].format(season=season)
    players_path = cache / ASSET_NAME["players"].format(season=season)
    stats_path = cache / ASSET_NAME["player_stats"].format(season=season)
    ftn_path = cache / ASSET_NAME["ftn_charting"].format(season=season)
    snap_path = cache / ASSET_NAME["snap_counts"].format(season=season)

    ftn_opt = ftn_path if ftn_path.is_file() else None
    snap_opt = snap_path if snap_path.is_file() else None

    players_meta = load_players_meta(players_path)
    reg_players, weeks_seen = _load_reg_player_weeks(stats_path, season, players_meta=players_meta)
    _atlas_progress(f"[ATLAS] [2/3] DuckDB 聚合 8 位置高阶数据（{len(reg_players)} 名球员）...")

    con = duckdb.connect()
    try:
        snaps_map = load_snap_totals(con, snap_opt, players_meta, season)
        qb_panels = aggregate_qb_panels(con, pbp_path, ftn_opt, season)
        rb_panels, team_rb_touches = aggregate_rb_panels(con, pbp_path, stats_path, ftn_opt, season)
        rec_panels = aggregate_receiver_panels(con, pbp_path, ftn_opt, season)
        idp_panels = aggregate_idp_panels(con, pbp_path, season)
        k_panels = aggregate_kicker_panels(con, pbp_path, games_path, season)
    finally:
        con.close()

    panel_lookup: dict[str, dict[str, dict[str, Any]]] = {
        "QB": qb_panels,
        "RB": rb_panels,
        "WR": rec_panels,
        "TE": rec_panels,
        "DL": idp_panels,
        "LB": idp_panels,
        "DB": idp_panels,
        "K": k_panels,
    }

    has_snap_table = snap_opt is not None
    grouped: dict[str, list[dict[str, Any]]] = {pos: [] for pos in ATLAS_POSITIONS}

    for pid, p in reg_players.items():
        pos = p["atlasPosition"]
        snaps = snaps_map.get(pid, {})
        if not is_player_qualified(
            pos,
            games=p["games"],
            totals=p["totals"],
            def_snaps=snaps.get("defSnaps"),
            has_snap_table=has_snap_table,
        ):
            continue

        meta = players_meta.get(pid, {})
        espn_raw = meta.get("espnId")
        espn_id = str(espn_raw).removesuffix(".0") if espn_raw is not None else ""
        headshot = p.get("headshot") or str(meta.get("headshot") or "")
        scores_by_league = _compute_scores_by_league(p, scoring_map)

        grouped[pos].append(
            {
                "id": pid,
                "name": meta.get("name") or p["name"],
                "position": pos,
                "rawPosition": p["rawPosition"],
                "team": p["team"] or str(meta.get("latestTeam") or ""),
                "espnId": espn_id,
                "pfrId": str(meta.get("pfrId") or ""),
                "headshot": headshot,
                "jersey": meta.get("jersey"),
                "experience": meta.get("experience"),
                "draftYear": meta.get("draftYear"),
                "draftRound": meta.get("draftRound"),
                "draftPick": meta.get("draftPick"),
                "games": p["games"],
                "totals": {
                    k: (int(v) if abs(v - round(v)) < 1e-9 else round(v, 2))
                    for k, v in p["totals"].items()
                    if abs(v) > 1e-12
                },
                "snaps": snaps,
                "panel": panel_lookup[pos].get(pid, {}),
                "weekly": p["weekly"],
                "scoresByLeague": scores_by_league,
            }
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    _atlas_progress(f"[ATLAS] [3/3] 评级计算并导出 8 位置分片 -> {target_dir}")

    positions_meta: dict[str, Any] = {}
    roster_index: list[dict[str, Any]] = []
    shards_written: dict[str, int] = {}

    for pos in ATLAS_POSITIONS:
        plist = grouped[pos]
        axes = POSITION_AXIS_SPECS[pos]
        metric_inputs: dict[str, dict[str, tuple[float | None, int]]] = {}
        for rec in plist:
            metric_inputs[rec["id"]] = _build_axis_inputs(
                pos,
                rec,
                panel=rec["panel"],
                snaps=rec["snaps"],
                default_score=rec["scoresByLeague"][default_slug],
                team_rb_touches=team_rb_touches,
            )

        ratings_map, benchmarks = compute_position_ratings(metric_inputs, axes)
        for rec in plist:
            rec["ratings"] = ratings_map[rec["id"]]

        plist.sort(
            key=lambda x: (
                -float(x["scoresByLeague"][default_slug]["total"]),
                x["name"],
            )
        )

        shard_name = f"players-{pos.lower()}.json"
        shard_payload = {
            "schemaVersion": 1,
            "season": season,
            "position": pos,
            "label": POSITION_LABELS_ZH[pos],
            "defaultLeague": default_slug,
            "tiers": list(TIERS),
            "tierColors": list(TIER_COLORS),
            "axes": [ax.to_dict() for ax in axes],
            "benchmarks": benchmarks,
            "players": plist,
        }
        shard_text = json.dumps(shard_payload, ensure_ascii=False, separators=(",", ":"))
        atomic_write(target_dir / shard_name, shard_text)
        shards_written[shard_name] = len(shard_text.encode("utf-8"))

        positions_meta[pos] = {
            "position": pos,
            "label": POSITION_LABELS_ZH[pos],
            "count": len(plist),
            "shard": shard_name,
            "axes": [ax.to_dict() for ax in axes],
            "benchmarks": benchmarks,
        }
        for rank_idx, rec in enumerate(plist, start=1):
            roster_index.append(
                {
                    "id": rec["id"],
                    "name": rec["name"],
                    "pos": pos,
                    "rawPos": rec["rawPosition"],
                    "team": rec["team"],
                    "espnId": rec["espnId"],
                    "headshot": rec["headshot"],
                    "games": rec["games"],
                    "rank": rank_idx,
                    "scoresByLeague": rec["scoresByLeague"],
                }
            )

    index_payload = {
        "schemaVersion": 1,
        "season": season,
        "weeksReg": sorted(weeks_seen),
        "defaultLeague": default_slug,
        "inputsSha256": inputs_sha,
        "tiers": list(TIERS),
        "tierColors": list(TIER_COLORS),
        "degradedFeatures": report["degradedFeatures"],
        "capabilities": report["capabilities"],
        "scoringByLeague": scoring_map,
        "positions": positions_meta,
        "roster": roster_index,
    }
    index_text = json.dumps(index_payload, ensure_ascii=False, separators=(",", ":"))
    atomic_write(target_dir / "atlas-index.json", index_text)
    shards_written["atlas-index.json"] = len(index_text.encode("utf-8"))

    return {
        "status": "BUILT",
        "changed": True,
        "season": season,
        "weeksReg": sorted(weeks_seen),
        "outDir": str(target_dir),
        "defaultLeague": default_slug,
        "totalPlayers": sum(len(v) for v in grouped.values()),
        "positionCounts": {pos: len(grouped[pos]) for pos in ATLAS_POSITIONS},
        "degradedFeatures": report["degradedFeatures"],
        "inputsSha256": inputs_sha,
        "shards": shards_written,
    }
