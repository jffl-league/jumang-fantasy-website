"""SQLite (WAL) 数据库连接管理、路径解析与幂等建表。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS league_documents (
    league_slug TEXT NOT NULL,
    kind TEXT NOT NULL,
    season INTEGER NOT NULL DEFAULT 0,
    week INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, kind)
);

CREATE TABLE IF NOT EXISTS league_snapshots (
    league_slug TEXT NOT NULL,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, week, kind)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_league_season
    ON league_snapshots (league_slug, season, week DESC);

CREATE TABLE IF NOT EXISTS atlas_meta (
    season INTEGER NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (season, kind)
);

CREATE TABLE IF NOT EXISTS atlas_players (
    season INTEGER NOT NULL,
    player_id TEXT NOT NULL,
    name TEXT NOT NULL,
    position TEXT NOT NULL,
    raw_position TEXT NOT NULL,
    team TEXT NOT NULL,
    games INTEGER NOT NULL DEFAULT 0,
    elite_total REAL,
    elite_ppg REAL,
    rookie_total REAL,
    rookie_ppg REAL,
    salarycap_total REAL,
    salarycap_ppg REAL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (season, player_id)
);

CREATE INDEX IF NOT EXISTS idx_atlas_players_pos_score
    ON atlas_players (season, position, elite_total DESC);

CREATE INDEX IF NOT EXISTS idx_atlas_players_team
    ON atlas_players (season, team);

CREATE INDEX IF NOT EXISTS idx_atlas_players_name
    ON atlas_players (season, name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS sync_runs (
    league_slug TEXT NOT NULL,
    run_id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL,
    exit_code INTEGER NOT NULL,
    checkpoint TEXT,
    started_at TEXT,
    finished_at TEXT,
    duration_sec REAL,
    changed INTEGER NOT NULL DEFAULT 0,
    deployed INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL,
    PRIMARY KEY (league_slug, run_id)
);

CREATE INDEX IF NOT EXISTS idx_sync_runs_league_started
    ON sync_runs (league_slug, started_at DESC);

-- WB-04B.3：2027 选秀快照（追加式；仅新增表，不改既有表结构，向后兼容 schema_version=1）
CREATE TABLE IF NOT EXISTS draft_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    season INTEGER NOT NULL,
    league_id TEXT NOT NULL,
    draft_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    scoring_profile TEXT NOT NULL,
    captured_at_utc TEXT NOT NULL,
    source_as_of TEXT,
    content_hash TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    market_record_count INTEGER NOT NULL DEFAULT 0,
    publish_status TEXT NOT NULL,
    display_scope_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    revision_of TEXT,
    imported_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_draft_snapshots_lookup
    ON draft_snapshots (season, league_id, source_id, captured_at_utc DESC);

CREATE TABLE IF NOT EXISTS draft_snapshot_conflicts (
    conflict_id INTEGER PRIMARY KEY AUTOINCREMENT,
    season INTEGER,
    league_id TEXT,
    source_id TEXT,
    existing_snapshot_id TEXT,
    incoming_snapshot_id TEXT,
    existing_hash TEXT,
    incoming_hash TEXT,
    detail_json TEXT NOT NULL,
    quarantined_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    """返回当前 UTC 时间 ISO-8601 字符串。"""
    from src.common.time_fmt import utc_now_iso as _utc_now_iso

    return _utc_now_iso(z_suffix=False)


def default_db_path(root: Path) -> Path:
    """解析默认 SQLite 文件路径（优先读取 JFFL_DB_PATH 环境变量）。"""
    env_override = os.environ.get("JFFL_DB_PATH", "").strip()
    if env_override:
        return Path(env_override)
    return root / "data" / "jffl.db"


def connect(db_path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    """打开 SQLite 连接；readonly=True 时仅开启 query_only，不建目录不触发写锁。"""
    if readonly:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA query_only=ON;")
        return conn
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """幂等创建所有表与索引，并记录 schema_version。"""
    conn.executescript(SCHEMA_SQL)
    now = utc_now_iso()
    with conn:
        conn.execute(
            """
            INSERT INTO meta (key, value, updated_at)
            VALUES ('schema_version', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (str(SCHEMA_VERSION), now),
        )
