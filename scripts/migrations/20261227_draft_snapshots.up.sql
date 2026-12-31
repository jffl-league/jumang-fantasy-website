-- WB-04B.3 / 20261227 追加式迁移：2027 选秀快照两张新表。
-- 兼容性：仅 CREATE TABLE/INDEX IF NOT EXISTS，不修改既有表，schema_version 保持 1。
-- ingest 通过 src/db/schema.py 的 SCHEMA_SQL 自动建表，无需重复执行。
-- 副本演练：sqlite3 data/jffl.db < scripts/migrations/20261227_draft_snapshots.up.sql
-- 演练要求：仅在临时库执行；生产/Dev 迁移由后续发布流程单独授权。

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
