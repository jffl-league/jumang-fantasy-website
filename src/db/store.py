"""JFFL SQLite 数据访问封装（纯参数化 SQL、幂等写入与结构化检索）。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

from src.db.schema import SCHEMA_VERSION, connect, ensure_schema, utc_now_iso

SHARED_LEAGUE_SLUG = "_shared"

_LEAGUE_SORT_COLUMNS: dict[str, str] = {
    "elite": "elite_total",
    "rookie": "rookie_total",
    "salarycap": "salarycap_total",
}


@dataclass(frozen=True)
class StoredDocument:
    """存储在 league_documents / league_snapshots / atlas_meta 中的 JSON 文档记录。"""

    league_slug: str
    kind: str
    season: int
    week: int
    sha256: str
    payload_json: str
    updated_at: str

    def parsed(self) -> Any:
        return json.loads(self.payload_json)


def _canonical_json(payload: Any) -> tuple[str, str]:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, digest


def _to_float_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _extract_league_score(scores: dict[str, Any], league: str) -> tuple[float | None, float | None]:
    entry = scores.get(league)
    if not isinstance(entry, dict):
        return None, None
    return _to_float_or_none(entry.get("total")), _to_float_or_none(entry.get("ppg"))


def _row_to_document(row: sqlite3.Row) -> StoredDocument:
    return StoredDocument(
        league_slug=str(row["league_slug"]),
        kind=str(row["kind"]),
        season=int(row["season"]),
        week=int(row["week"]),
        sha256=str(row["sha256"]),
        payload_json=str(row["payload_json"]),
        updated_at=str(row["updated_at"]),
    )


class JfflStore:
    """面向 JFFL 站点的 SQLite (WAL) 存储封装。"""

    def __init__(self, db_path: Path, *, readonly: bool = False) -> None:
        self.db_path = db_path
        self.readonly = readonly
        self._conn = connect(db_path, readonly=readonly)
        if not readonly:
            ensure_schema(self._conn)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> JfflStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def set_meta(self, key: str, value: str) -> None:
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO meta (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    def get_meta(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row is not None else None

    def upsert_document(
        self,
        league_slug: str,
        kind: str,
        payload: Any,
        *,
        season: int = 0,
        week: int = 0,
        archive_snapshot: bool = False,
    ) -> str:
        digest, _changed = self.upsert_document_if_changed(
            league_slug,
            kind,
            payload,
            season=season,
            week=week,
            archive_snapshot=archive_snapshot,
        )
        return digest

    def upsert_document_if_changed(
        self,
        league_slug: str,
        kind: str,
        payload: Any,
        *,
        season: int = 0,
        week: int = 0,
        archive_snapshot: bool = False,
    ) -> tuple[str, bool]:
        raw, digest = _canonical_json(payload)
        int_season = int(season)
        int_week = int(week)
        row = self._conn.execute(
            "SELECT season, week, sha256 FROM league_documents WHERE league_slug = ? AND kind = ?",
            (league_slug, kind),
        ).fetchone()
        doc_unchanged = row is not None and (
            int(row["season"]),
            int(row["week"]),
            str(row["sha256"]),
        ) == (int_season, int_week, digest)

        need_snapshot = archive_snapshot and int_season > 0 and int_week > 0
        if need_snapshot:
            snap_row = self._conn.execute(
                """
                SELECT sha256 FROM league_snapshots
                WHERE league_slug = ? AND season = ? AND week = ? AND kind = ?
                """,
                (league_slug, int_season, int_week, kind),
            ).fetchone()
            snap_unchanged = snap_row is not None and str(snap_row["sha256"]) == digest
        else:
            snap_unchanged = True

        if doc_unchanged and snap_unchanged:
            return digest, False

        now = utc_now_iso()
        with self._conn:
            if not doc_unchanged:
                self._conn.execute(
                    """
                    INSERT INTO league_documents
                        (league_slug, kind, season, week, sha256, payload_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(league_slug, kind) DO UPDATE SET
                        season = excluded.season,
                        week = excluded.week,
                        sha256 = excluded.sha256,
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at
                    """,
                    (league_slug, kind, int_season, int_week, digest, raw, now),
                )
            if need_snapshot and not snap_unchanged:
                self._conn.execute(
                    """
                    INSERT INTO league_snapshots
                        (league_slug, season, week, kind, sha256, payload_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(league_slug, season, week, kind) DO UPDATE SET
                        sha256 = excluded.sha256,
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at
                    """,
                    (league_slug, int_season, int_week, kind, digest, raw, now),
                )
        return digest, True

    def upsert_atlas_meta(self, season: int, kind: str, payload: Any) -> str:
        raw, digest = _canonical_json(payload)
        now = utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO atlas_meta (season, kind, sha256, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(season, kind) DO UPDATE SET
                    sha256 = excluded.sha256,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (int(season), kind, digest, raw, now),
            )
        return digest

    def upsert_atlas_players(self, season: int, players: Sequence[dict[str, Any]]) -> int:
        now = utc_now_iso()
        rows: list[tuple[Any, ...]] = []
        for player in players:
            pid = str(player.get("id") or "").strip()
            if not pid:
                continue
            raw, _ = _canonical_json(player)
            raw_scores = player.get("scoresByLeague")
            scores: dict[str, Any] = raw_scores if isinstance(raw_scores, dict) else {}
            elite_total, elite_ppg = _extract_league_score(scores, "elite")
            rookie_total, rookie_ppg = _extract_league_score(scores, "rookie")
            sc_total, sc_ppg = _extract_league_score(scores, "salarycap")
            games_val = player.get("games")
            games = (
                int(games_val)
                if isinstance(games_val, (int, float)) and not isinstance(games_val, bool)
                else 0
            )
            rows.append(
                (
                    int(season),
                    pid,
                    str(player.get("name") or ""),
                    str(player.get("position") or "").upper(),
                    str(player.get("rawPosition") or "").upper(),
                    str(player.get("team") or "").upper(),
                    games,
                    elite_total,
                    elite_ppg,
                    rookie_total,
                    rookie_ppg,
                    sc_total,
                    sc_ppg,
                    raw,
                    now,
                )
            )
        if not rows:
            return 0
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO atlas_players (
                    season, player_id, name, position, raw_position, team, games,
                    elite_total, elite_ppg, rookie_total, rookie_ppg,
                    salarycap_total, salarycap_ppg, payload_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(season, player_id) DO UPDATE SET
                    name = excluded.name,
                    position = excluded.position,
                    raw_position = excluded.raw_position,
                    team = excluded.team,
                    games = excluded.games,
                    elite_total = excluded.elite_total,
                    elite_ppg = excluded.elite_ppg,
                    rookie_total = excluded.rookie_total,
                    rookie_ppg = excluded.rookie_ppg,
                    salarycap_total = excluded.salarycap_total,
                    salarycap_ppg = excluded.salarycap_ppg,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return len(rows)

    def upsert_sync_run(self, league_slug: str, run: dict[str, Any]) -> bool:
        run_id = str(run.get("runId") or "").strip()
        if not run_id:
            return False
        raw, _ = _canonical_json(run)
        existing_row = self._conn.execute(
            "SELECT summary_json FROM sync_runs WHERE league_slug = ? AND run_id = ?",
            (league_slug, run_id),
        ).fetchone()
        if existing_row is not None and str(existing_row["summary_json"]) == raw:
            return True
        exit_val = run.get("exitCode")
        exit_code = (
            int(exit_val)
            if isinstance(exit_val, (int, float)) and not isinstance(exit_val, bool)
            else 0
        )
        checkpoint = str(run["checkpoint"]) if run.get("checkpoint") is not None else None
        started_at = str(run["startedAt"]) if run.get("startedAt") is not None else None
        finished_at = str(run["finishedAt"]) if run.get("finishedAt") is not None else None
        duration_sec = _to_float_or_none(run.get("durationSec"))
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO sync_runs (
                    league_slug, run_id, trigger, status, exit_code, checkpoint,
                    started_at, finished_at, duration_sec, changed, deployed, summary_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(league_slug, run_id) DO UPDATE SET
                    trigger = excluded.trigger,
                    status = excluded.status,
                    exit_code = excluded.exit_code,
                    checkpoint = excluded.checkpoint,
                    started_at = excluded.started_at,
                    finished_at = excluded.finished_at,
                    duration_sec = excluded.duration_sec,
                    changed = excluded.changed,
                    deployed = excluded.deployed,
                    summary_json = excluded.summary_json
                """,
                (
                    league_slug,
                    run_id,
                    str(run.get("trigger") or "unknown"),
                    str(run.get("status") or "UNKNOWN"),
                    exit_code,
                    checkpoint,
                    started_at,
                    finished_at,
                    duration_sec,
                    1 if run.get("changed") else 0,
                    1 if run.get("deployed") else 0,
                    raw,
                ),
            )
        return True

    def get_document(self, league_slug: str, kind: str) -> StoredDocument | None:
        row = self._conn.execute(
            """
            SELECT league_slug, kind, season, week, sha256, payload_json, updated_at
            FROM league_documents
            WHERE league_slug = ? AND kind = ?
            """,
            (league_slug, kind),
        ).fetchone()
        return _row_to_document(row) if row is not None else None

    def get_snapshot(
        self, league_slug: str, season: int, week: int, kind: str
    ) -> StoredDocument | None:
        row = self._conn.execute(
            """
            SELECT league_slug, kind, season, week, sha256, payload_json, updated_at
            FROM league_snapshots
            WHERE league_slug = ? AND season = ? AND week = ? AND kind = ?
            """,
            (league_slug, int(season), int(week), kind),
        ).fetchone()
        return _row_to_document(row) if row is not None else None

    def list_snapshots(
        self,
        league_slug: str,
        *,
        season: int | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["league_slug = ?"]
        params: list[Any] = [league_slug]
        if season is not None:
            clauses.append("season = ?")
            params.append(int(season))
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where_sql = " AND ".join(clauses)
        rows = self._conn.execute(
            f"""
            SELECT season, week, kind, sha256, updated_at
            FROM league_snapshots
            WHERE {where_sql}
            ORDER BY season DESC, week DESC, kind ASC
            """,
            params,
        ).fetchall()
        return [
            {
                "season": int(r["season"]),
                "week": int(r["week"]),
                "kind": str(r["kind"]),
                "sha256": str(r["sha256"]),
                "updatedAt": str(r["updated_at"]),
            }
            for r in rows
        ]

    def latest_atlas_season(self) -> int | None:
        row = self._conn.execute("SELECT MAX(season) AS s FROM atlas_meta").fetchone()
        if row is None or row["s"] is None:
            return None
        return int(row["s"])

    def count_atlas_meta(self, season: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM atlas_meta WHERE season = ?",
            (int(season),),
        ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def count_atlas_players(self, season: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM atlas_players WHERE season = ?",
            (int(season),),
        ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def get_atlas_index(self, season: int | None = None) -> StoredDocument | None:
        target = self.latest_atlas_season() if season is None else int(season)
        if target is None:
            return None
        row = self._conn.execute(
            """
            SELECT season, kind, sha256, payload_json, updated_at
            FROM atlas_meta
            WHERE season = ? AND kind = 'index'
            """,
            (target,),
        ).fetchone()
        if row is None:
            return None
        return StoredDocument(
            league_slug=SHARED_LEAGUE_SLUG,
            kind="atlas-index",
            season=int(row["season"]),
            week=0,
            sha256=str(row["sha256"]),
            payload_json=str(row["payload_json"]),
            updated_at=str(row["updated_at"]),
        )

    def get_atlas_position_etag_digest(
        self, position: str, *, season: int | None = None
    ) -> tuple[int, str] | None:
        """基于 atlas_bundle_sha 快速计算位置分片 ETag 摘要（不读取 atlas_players）。"""
        target = self.latest_atlas_season() if season is None else int(season)
        if target is None:
            return None
        bundle_sha = self.get_meta(f"atlas_bundle_sha:{target}")
        if not bundle_sha:
            return None
        pos_upper = position.strip().upper()
        exists = self._conn.execute(
            "SELECT 1 FROM atlas_meta WHERE season = ? AND kind = ?",
            (target, f"pos:{pos_upper}"),
        ).fetchone()
        if exists is None:
            return None
        digest = hashlib.sha256(f"{bundle_sha}:{pos_upper}".encode()).hexdigest()
        return target, digest

    def get_atlas_position_bundle_raw(
        self, position: str, *, season: int | None = None
    ) -> tuple[str, str] | None:
        """零反序列化直接拼接位置分片 JSON 字符串，返回 (raw_json, etag_digest)。"""
        target = self.latest_atlas_season() if season is None else int(season)
        if target is None:
            return None
        pos_upper = position.strip().upper()
        meta_row = self._conn.execute(
            "SELECT payload_json FROM atlas_meta WHERE season = ? AND kind = ?",
            (target, f"pos:{pos_upper}"),
        ).fetchone()
        if meta_row is None:
            return None
        player_rows = self._conn.execute(
            """
            SELECT payload_json
            FROM atlas_players
            WHERE season = ? AND position = ?
            ORDER BY elite_total IS NULL, elite_total DESC, name ASC
            """,
            (target, pos_upper),
        ).fetchall()
        env_raw = str(meta_row["payload_json"]).strip()
        players_raw = ",".join(str(r["payload_json"]) for r in player_rows)
        if env_raw == "{}":
            raw_bundle = f'{{"players":[{players_raw}]}}'
        elif env_raw.startswith("{") and env_raw.endswith("}"):
            raw_bundle = f'{env_raw[:-1]},"players":[{players_raw}]}}'
        else:
            bundle = json.loads(env_raw)
            bundle["players"] = [json.loads(str(r["payload_json"])) for r in player_rows]
            raw_bundle = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"))
        bundle_sha = self.get_meta(f"atlas_bundle_sha:{target}")
        if bundle_sha:
            digest = hashlib.sha256(f"{bundle_sha}:{pos_upper}".encode()).hexdigest()
        else:
            digest = hashlib.sha256(raw_bundle.encode("utf-8")).hexdigest()
        return raw_bundle, digest

    def get_atlas_position_bundle(
        self, position: str, *, season: int | None = None
    ) -> dict[str, Any] | None:
        target = self.latest_atlas_season() if season is None else int(season)
        if target is None:
            return None
        pos_upper = position.strip().upper()
        meta_row = self._conn.execute(
            "SELECT payload_json FROM atlas_meta WHERE season = ? AND kind = ?",
            (target, f"pos:{pos_upper}"),
        ).fetchone()
        if meta_row is None:
            return None
        bundle = json.loads(str(meta_row["payload_json"]))
        player_rows = self._conn.execute(
            """
            SELECT payload_json
            FROM atlas_players
            WHERE season = ? AND position = ?
            ORDER BY elite_total IS NULL, elite_total DESC, name ASC
            """,
            (target, pos_upper),
        ).fetchall()
        bundle["players"] = [json.loads(str(r["payload_json"])) for r in player_rows]
        return bundle

    def query_atlas_players(
        self,
        *,
        season: int | None = None,
        position: str | None = None,
        raw_position: str | None = None,
        team: str | None = None,
        q: str | None = None,
        league: str = "elite",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        target = self.latest_atlas_season() if season is None else int(season)
        safe_limit = max(1, min(int(limit), 1000))
        safe_offset = max(0, int(offset))
        if target is None:
            return {
                "season": None,
                "total": 0,
                "limit": safe_limit,
                "offset": safe_offset,
                "players": [],
            }

        sort_col = _LEAGUE_SORT_COLUMNS.get(league.strip().lower(), "elite_total")
        clauses = ["season = ?"]
        params: list[Any] = [target]

        if position and position.strip():
            clauses.append("position = ?")
            params.append(position.strip().upper())
        if raw_position and raw_position.strip():
            clauses.append("raw_position = ?")
            params.append(raw_position.strip().upper())
        if team and team.strip():
            clauses.append("team = ?")
            params.append(team.strip().upper())
        if q and q.strip():
            clauses.append("name LIKE ?")
            params.append(f"%{q.strip()}%")

        where_sql = " AND ".join(clauses)
        total_row = self._conn.execute(
            f"SELECT COUNT(*) AS cnt FROM atlas_players WHERE {where_sql}",
            params,
        ).fetchone()
        total = int(total_row["cnt"]) if total_row is not None else 0

        rows = self._conn.execute(
            f"""
            SELECT payload_json
            FROM atlas_players
            WHERE {where_sql}
            ORDER BY {sort_col} IS NULL, {sort_col} DESC, name ASC
            LIMIT ? OFFSET ?
            """,
            [*params, safe_limit, safe_offset],
        ).fetchall()
        return {
            "season": target,
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "players": [json.loads(str(r["payload_json"])) for r in rows],
        }

    def get_atlas_player(
        self, player_id: str, *, season: int | None = None
    ) -> dict[str, Any] | None:
        target = self.latest_atlas_season() if season is None else int(season)
        if target is None:
            return None
        row = self._conn.execute(
            "SELECT payload_json FROM atlas_players WHERE season = ? AND player_id = ?",
            (target, player_id.strip()),
        ).fetchone()
        return json.loads(str(row["payload_json"])) if row is not None else None

    def list_sync_runs(
        self, league_slug: str | None = None, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        if league_slug:
            rows = self._conn.execute(
                """
                SELECT summary_json
                FROM sync_runs
                WHERE league_slug = ?
                ORDER BY started_at DESC, run_id DESC
                LIMIT ?
                """,
                (league_slug, safe_limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT summary_json
                FROM sync_runs
                ORDER BY started_at DESC, run_id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [json.loads(str(r["summary_json"])) for r in rows]

    def list_sync_runs_with_league(
        self, league_slug: str | None = None, *, limit: int = 30
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        if league_slug:
            rows = self._conn.execute(
                """
                SELECT league_slug, summary_json
                FROM sync_runs
                WHERE league_slug = ?
                ORDER BY started_at DESC, run_id DESC
                LIMIT ?
                """,
                (league_slug, safe_limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT league_slug, summary_json
                FROM sync_runs
                ORDER BY started_at DESC, run_id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            parsed = json.loads(str(r["summary_json"]))
            if isinstance(parsed, dict):
                if not parsed.get("league"):
                    parsed["league"] = str(r["league_slug"])
                results.append(parsed)
        return results

    def status_summary(self) -> dict[str, Any]:
        jm_row = self._conn.execute("PRAGMA journal_mode;").fetchone()
        journal_mode = str(jm_row[0]) if jm_row is not None else "unknown"
        counts: dict[str, int] = {}
        for table in (
            "league_documents",
            "league_snapshots",
            "atlas_meta",
            "atlas_players",
            "sync_runs",
        ):
            row = self._conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}").fetchone()
            counts[table] = int(row["cnt"]) if row is not None else 0

        league_rows = self._conn.execute(
            """
            SELECT league_slug, season, week, updated_at
            FROM league_documents
            WHERE kind = 'league'
            ORDER BY league_slug ASC
            """
        ).fetchall()
        leagues = [
            {
                "slug": str(r["league_slug"]),
                "season": int(r["season"]),
                "week": int(r["week"]),
                "updatedAt": str(r["updated_at"]),
            }
            for r in league_rows
        ]

        season_rows = self._conn.execute(
            "SELECT DISTINCT season FROM atlas_meta ORDER BY season DESC"
        ).fetchall()
        atlas_seasons = [int(r["season"]) for r in season_rows]
        size_bytes = self.db_path.stat().st_size if self.db_path.is_file() else 0

        return {
            "dbPath": str(self.db_path),
            "schemaVersion": int(self.get_meta("schema_version") or SCHEMA_VERSION),
            "journalMode": journal_mode,
            "sizeBytes": size_bytes,
            "counts": counts,
            "leagues": leagues,
            "atlasSeasons": atlas_seasons,
            "lastIngestAt": self.get_meta("last_ingest_at"),
        }
