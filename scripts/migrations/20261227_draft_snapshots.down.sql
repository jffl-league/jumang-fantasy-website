-- 回退脚本：仅在确认无快照数据依赖后执行；会删除 2027 选秀快照与冲突隔离表。
DROP INDEX IF EXISTS idx_draft_snapshots_lookup;
DROP TABLE IF EXISTS draft_snapshot_conflicts;
DROP TABLE IF EXISTS draft_snapshots;
