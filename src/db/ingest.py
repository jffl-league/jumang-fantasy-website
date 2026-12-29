"""将工作区 preview-fusion/data 与 atlas/data 幂等导入 SQLite (WAL)。"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.common.config import (
    get_default_league_slug,
    list_configured_leagues,
    resolve_league_context,
)
from src.db.schema import default_db_path, utc_now_iso
from src.db.store import SHARED_LEAGUE_SLUG, JfflStore

SHARED_DOC_FILES: tuple[tuple[str, str], ...] = (
    ("leagues", "leagues.json"),
    ("bye-weeks", "bye-weeks.json"),
    ("pbp-verified-events", "pbp-verified-events.json"),
)

LEAGUE_DOC_FILES: tuple[tuple[str, str], ...] = (
    ("league", "league.json"),
    ("friend-report", "friend-report.json"),
    ("matchup-history", "matchup-history.json"),
    ("pbp-snapshot", "pbp-snapshot.json"),
    ("pbp-manifest", "pbp-manifest.json"),
    ("pbp-seed", "pbp-seed.json"),
    ("sync-status", "sync-status.json"),
    ("scoring", "scoring.json"),
)

SNAPSHOT_KINDS: frozenset[str] = frozenset(
    {"league", "friend-report", "pbp-manifest", "pbp-snapshot"}
)


def _read_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_season_week(payload: Any) -> tuple[int, int]:
    if not isinstance(payload, dict):
        return 0, 0
    raw_season = payload.get("season")
    raw_week = payload.get("week")
    season = (
        int(raw_season)
        if isinstance(raw_season, (int, float)) and not isinstance(raw_season, bool)
        else 0
    )
    week = (
        int(raw_week)
        if isinstance(raw_week, (int, float)) and not isinstance(raw_week, bool)
        else 0
    )
    return season, week


def _ingest_shared(store: JfflStore, root: Path) -> tuple[int, int]:
    shared_dir = root / "preview-fusion" / "data"
    count = 0
    skipped = 0
    for kind, filename in SHARED_DOC_FILES:
        payload = _read_json(shared_dir / filename)
        if payload is None:
            continue
        _digest, changed = store.upsert_document_if_changed(SHARED_LEAGUE_SLUG, kind, payload)
        count += 1
        if not changed:
            skipped += 1
    return count, skipped


def _ingest_league_sync_runs(store: JfflStore, slug: str, payload: Any) -> int:
    if not isinstance(payload, dict):
        return 0
    seen: set[str] = set()
    inserted = 0
    history = payload.get("history")
    if isinstance(history, list):
        for entry in history:
            if isinstance(entry, dict) and store.upsert_sync_run(slug, entry):
                seen.add(str(entry.get("runId") or "").strip())
                inserted += 1
    latest = payload.get("latest")
    if isinstance(latest, dict):
        latest_id = str(latest.get("runId") or "").strip()
        if latest_id and latest_id not in seen and store.upsert_sync_run(slug, latest):
            inserted += 1
    return inserted


def _ingest_leagues(
    store: JfflStore,
    root: Path,
    *,
    slugs: Sequence[str] | None = None,
) -> tuple[list[str], int, int, int, int]:
    if slugs is None:
        selected = list_configured_leagues(root)
    else:
        seen: set[str] = set()
        selected = []
        for raw in slugs:
            item = str(raw).strip()
            if item and item not in seen:
                seen.add(item)
                selected.append(item)
    docs_count = 0
    docs_skipped = 0
    snapshots_count = 0
    runs_count = 0
    for slug in selected:
        ctx = resolve_league_context(root, league=slug)
        league_payload = _read_json(ctx.data_dir / "league.json")
        base_season, base_week = _extract_season_week(league_payload)
        snapshot_digest: str | None = None
        snapshot_sw: tuple[int, int] = (0, 0)
        for kind, filename in LEAGUE_DOC_FILES:
            payload = league_payload if kind == "league" else _read_json(ctx.data_dir / filename)
            if payload is None:
                continue
            doc_season, doc_week = _extract_season_week(payload)
            season = doc_season or base_season
            week = doc_week or base_week
            if (
                kind == "pbp-manifest"
                and isinstance(payload, dict)
                and snapshot_digest is not None
                and (season, week) == snapshot_sw
                and payload.get("snapshotFile") == "pbp-snapshot.json"
            ):
                payload = {**payload, "snapshotSha256": snapshot_digest}
            archive = kind in SNAPSHOT_KINDS and season > 0 and week > 0
            digest, changed = store.upsert_document_if_changed(
                slug,
                kind,
                payload,
                season=season,
                week=week,
                archive_snapshot=archive,
            )
            if kind == "pbp-snapshot":
                snapshot_digest = digest
                snapshot_sw = (season, week)
            docs_count += 1
            if not changed:
                docs_skipped += 1
            if archive:
                snapshots_count += 1
            if kind == "sync-status":
                runs_count += _ingest_league_sync_runs(store, slug, payload)
    return selected, docs_count, snapshots_count, runs_count, docs_skipped


def _compute_atlas_bundle_sha256(atlas_dir: Path) -> str:
    """计算 atlas-index.json 与所有 players-*.json 分片的快速联合 sha256。"""
    hasher = hashlib.sha256()
    index_path = atlas_dir / "atlas-index.json"
    if index_path.is_file():
        hasher.update(b"atlas-index.json\0")
        hasher.update(index_path.read_bytes())
    for pos_file in sorted(atlas_dir.glob("players-*.json")):
        hasher.update(pos_file.name.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(pos_file.read_bytes())
    return hasher.hexdigest()


def _ingest_atlas(store: JfflStore, root: Path) -> tuple[int, int, int, bool]:
    atlas_dir = root / "preview-fusion" / "atlas" / "data"
    index_payload = _read_json(atlas_dir / "atlas-index.json")
    if not isinstance(index_payload, dict):
        return 0, 0, 0, False
    season, _ = _extract_season_week(index_payload)
    if season <= 0:
        return 0, 0, 0, False

    bundle_sha = _compute_atlas_bundle_sha256(atlas_dir)
    meta_key = f"atlas_bundle_sha:{season}"
    existing_meta = store.count_atlas_meta(season)
    existing_players = store.count_atlas_players(season)
    if store.get_meta(meta_key) == bundle_sha and existing_meta > 0 and existing_players > 0:
        return season, existing_meta, existing_players, True

    meta_count = 1
    players_count = 0
    store.upsert_atlas_meta(season, "index", index_payload)

    for pos_file in sorted(atlas_dir.glob("players-*.json")):
        bundle = _read_json(pos_file)
        if not isinstance(bundle, dict):
            continue
        pos = str(bundle.get("position") or pos_file.stem.removeprefix("players-")).upper()
        envelope = {k: v for k, v in bundle.items() if k != "players"}
        store.upsert_atlas_meta(season, f"pos:{pos}", envelope)
        meta_count += 1
        raw_players = bundle.get("players")
        if isinstance(raw_players, list):
            players = [p for p in raw_players if isinstance(p, dict)]
            players_count += store.upsert_atlas_players(season, players)

    store.set_meta(meta_key, bundle_sha)
    return season, meta_count, players_count, False


def ingest_workspace(
    root: Path,
    db_path: Path | None = None,
    *,
    leagues: Sequence[str] | None = None,
    include_atlas: bool = True,
) -> dict[str, Any]:
    """扫描工作区 JSON 数据并幂等导入 SQLite 数据库。"""
    t0 = time.monotonic()
    work_root = root.resolve()
    target_db = db_path.resolve() if db_path is not None else default_db_path(work_root)
    with JfflStore(target_db) as store:
        shared_docs, shared_skipped = _ingest_shared(store, work_root)
        slugs, league_docs, snapshots_written, sync_runs, league_skipped = _ingest_leagues(
            store,
            work_root,
            slugs=leagues,
        )
        if include_atlas:
            atlas_season, atlas_meta_count, atlas_players_count, atlas_skipped = _ingest_atlas(
                store, work_root
            )
        else:
            atlas_season, atlas_meta_count, atlas_players_count, atlas_skipped = 0, 0, 0, True
        store.set_meta("default_league", get_default_league_slug(work_root))
        store.set_meta("last_ingest_at", utc_now_iso())

    duration_sec = round(time.monotonic() - t0, 3)
    return {
        "status": "OK",
        "dbPath": str(target_db),
        "leagues": slugs,
        "sharedDocs": shared_docs,
        "leagueDocs": league_docs,
        "docsSkipped": shared_skipped + league_skipped,
        "snapshotsArchived": snapshots_written,
        "syncRuns": sync_runs,
        "atlasSeason": atlas_season or None,
        "atlasMeta": atlas_meta_count,
        "atlasPlayers": atlas_players_count,
        "atlasSkipped": atlas_skipped,
        "durationSec": duration_sec,
    }
