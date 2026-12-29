"""离线单元测试：/api/ops/* 只读监控接口、口令鉴权、日志解析与脱敏。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.db import ingest_workspace
from src.pbp.nflverse import ASSET_NAME
from src.server import ServerConfig, create_app
from src.server.ops import (
    parse_auto_sync_log_line,
    read_ops_logs,
    verify_ops_token,
)
from src.server.scheduler import AutoSyncScheduler
from tests.test_db import _build_synthetic_workspace
from tests.test_server import _asgi_get


class TestOpsMonitorBackend(unittest.TestCase):
    def _build_app(
        self,
        tmp: str,
        *,
        ops_token: str | None = "secret-ops-token-xyz",
        pause_file: Path | None = None,
        with_scheduler: bool = False,
        env_name: str = "prod",
    ) -> tuple[Path, Path, Path, Any]:
        root = Path(tmp) / "ws"
        data_dir = root / "data"
        logs_dir = root / "logs"
        data_dir.mkdir(parents=True, exist_ok=True)
        logs_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "prod.db"
        site_dir = Path(tmp) / "dist"
        _build_synthetic_workspace(root)

        site_dir.mkdir(parents=True, exist_ok=True)
        (site_dir / "index.html").write_text("<html>home</html>", encoding="utf-8")
        (site_dir / "ops").mkdir(parents=True, exist_ok=True)
        (site_dir / "ops" / "index.html").write_text("<html>ops</html>", encoding="utf-8")

        ingest_workspace(root, db_path=db_path)

        # Synthetic PBP cache & sync-history.jsonl
        cache_dir = root / "_pbp_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / ASSET_NAME["games"]).write_bytes(b"PAR1fakegames")
        (cache_dir / "play_by_play_2026.parquet").write_bytes(b"PAR1fakepbp012345")

        jsonl_path = logs_dir / "sync-history.jsonl"
        jsonl_path.write_text(
            json.dumps(
                {
                    "runId": "jsonl-run-1",
                    "league": "all",
                    "trigger": "local",
                    "checkpoint": "D",
                    "status": "NO_CHANGE",
                    "exitCode": 0,
                    "startedAt": "2026-12-20T12:30:00+08:00",
                    "durationSec": 12.4,
                    "scheduleDriftMin": 1.5,
                    "steps": {"fetch": {"status": "OK", "exitCode": 0, "durationSec": 3.1}},
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        # Synthetic persisted scheduler state
        state_file = data_dir / "sync-scheduler-state.json"
        state_file.write_text(
            json.dumps(
                {
                    "lastSyncedGameday": "2026-12-14",
                    "lastPbpEtag": '"etag-abc123456789"',
                    "lastWeekOpenDate": "2026-12-17",
                    "lastWeekRolloverDate": "2026-12-22",
                    "lastAtlasSyncDate": "2026-12-24",
                    "lastStatCorrectionDate": "2026-12-17",
                    "cooldownReason": None,
                    "cooldownUntilUtc": None,
                    "lastRunAtUtc": "2026-12-15T06:00:00Z",
                    "lastRunStatus": "SYNCED",
                    "lastRunDetail": "2026-12-14 已完成",
                }
            ),
            encoding="utf-8",
        )

        cfg = ServerConfig(
            root=root,
            db_path=db_path,
            site_dir=site_dir,
            env_name=env_name,
            default_league="elite",
            auto_sync=False,
            pause_file=pause_file,
            ops_token=ops_token,
        )
        app = create_app(cfg)
        if with_scheduler:
            app.state.scheduler = AutoSyncScheduler(
                root=root,
                db_path=db_path,
                pause_file=pause_file,
                enabled=False,
            )
        return root, db_path, logs_dir, app

    def test_verify_ops_token_modes(self) -> None:
        self.assertEqual(verify_ops_token({}, None)[1], 503)
        self.assertEqual(verify_ops_token({}, "abc")[1], 401)
        self.assertEqual(verify_ops_token({"Authorization": "Bearer wrong"}, "abc")[1], 401)
        self.assertEqual(verify_ops_token({"Authorization": "Basic abc"}, "abc")[1], 401)
        self.assertEqual(
            verify_ops_token({"Authorization": "Bearer abc"}, "abc"), (True, 200, "OK")
        )
        self.assertEqual(verify_ops_token({"x-jffl-ops-token": "abc"}, "abc"), (True, 200, "OK"))

    def test_ops_endpoints_fail_closed_and_reject_query_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, disabled_app = self._build_app(tmp, ops_token=None)
            st, hdr, _ = _asgi_get(disabled_app, "/api/ops/overview")
            self.assertEqual(st, 503)
            self.assertEqual(hdr.get("cache-control"), "no-store")
            st_log, _, _ = _asgi_get(disabled_app, "/api/ops/logs")
            self.assertEqual(st_log, 503)

        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, app = self._build_app(tmp, ops_token="my-secret")
            # Query string token must be rejected
            st_q, hdr_q, _ = _asgi_get(app, "/api/ops/overview?token=my-secret")
            self.assertEqual(st_q, 401)
            self.assertEqual(hdr_q.get("cache-control"), "no-store")

            st_bad, _, _ = _asgi_get(
                app, "/api/ops/logs", headers={"Authorization": "Bearer wrong"}
            )
            self.assertEqual(st_bad, 401)

    def test_ops_overview_persisted_and_live_scheduler_and_pause(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pause = Path(tmp) / "sync.paused"
            pause.write_text("", encoding="utf-8")
            _, _, _, app = self._build_app(tmp, pause_file=pause, with_scheduler=False)

            st, hdr, body = _asgi_get(
                app,
                "/api/ops/overview?runs_limit=10",
                headers={"Authorization": "Bearer secret-ops-token-xyz"},
            )
            self.assertEqual(st, 200)
            self.assertEqual(hdr.get("cache-control"), "no-store")
            self.assertEqual(hdr.get("x-jffl-env"), "prod")

            data = json.loads(body.decode("utf-8"))
            self.assertTrue(data["service"]["paused"])
            self.assertEqual(data["scheduler"]["source"], "persisted_file")
            self.assertEqual(data["scheduler"]["lastSyncedGameday"], "2026-12-14")
            self.assertEqual(data["scheduler"]["lastWeekRolloverDate"], "2026-12-22")
            self.assertEqual(data["scheduler"]["lastAtlasSyncDate"], "2026-12-24")
            self.assertEqual(data["scheduler"]["lastStatCorrectionDate"], "2026-12-17")
            self.assertTrue(data["database"]["ready"])
            self.assertNotIn("dbPath", data["database"])
            self.assertEqual(data["database"]["dbName"], "prod.db")
            self.assertTrue(data["pbpCache"]["gamesReady"])
            self.assertEqual(data["pbpCache"]["fileCount"], 2)
            self.assertTrue(any(r["runId"] == "jsonl-run-1" for r in data["syncRuns"]))

        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, live_app = self._build_app(tmp, with_scheduler=True)
            st, _, body = _asgi_get(
                live_app,
                "/api/ops/overview",
                headers={"X-JFFL-Ops-Token": "secret-ops-token-xyz"},
            )
            self.assertEqual(st, 200)
            data = json.loads(body.decode("utf-8"))
            self.assertEqual(data["scheduler"]["source"], "live")
            self.assertEqual(data["scheduler"]["lastPbpEtag"], '"etag-abc123456789"')
            self.assertEqual(data["scheduler"]["lastWeekRolloverDate"], "2026-12-22")
            self.assertEqual(data["scheduler"]["lastAtlasSyncDate"], "2026-12-24")
            self.assertEqual(data["scheduler"]["lastStatCorrectionDate"], "2026-12-17")

    def test_ops_logs_parse_filter_missing_and_redact(self) -> None:
        parsed = parse_auto_sync_log_line(
            "[2026-12-21 10:00:01 BJT | 2026-12-21T02:00:01Z] [WARN] retry scheduled"
        )
        self.assertEqual(parsed["level"], "WARN")
        self.assertEqual(parsed["bjt"], "2026-12-21 10:00:01 BJT")
        self.assertEqual(parsed["utc"], "2026-12-21T02:00:01Z")
        self.assertEqual(parsed["message"], "retry scheduled")

        raw_parsed = parse_auto_sync_log_line("plain continuation line")
        self.assertEqual(raw_parsed["level"], "RAW")

        with tempfile.TemporaryDirectory() as tmp:
            _, _, logs_dir, app = self._build_app(tmp, ops_token="ops-tok-secret-999")
            # Missing log file handled cleanly
            st_empty, _, body_empty = _asgi_get(
                app,
                "/api/ops/logs",
                headers={"Authorization": "Bearer ops-tok-secret-999"},
            )
            self.assertEqual(st_empty, 200)
            empty_data = json.loads(body_empty.decode("utf-8"))
            self.assertFalse(empty_data["exists"])
            self.assertEqual(empty_data["entries"], [])

            log_file = logs_dir / "auto-sync.log"
            log_file.write_text(
                "\n".join(
                    [
                        "[2026-12-21 09:00:00 BJT | 2026-12-21T01:00:00Z] [INFO] scheduler started",
                        "[2026-12-21 09:05:00 BJT | 2026-12-21T01:05:00Z] [WARN] probe retry",
                        "[2026-12-21 09:10:00 BJT | 2026-12-21T01:10:00Z] [ERROR] leak=ops-tok-secret-999 espn=super-s2",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"JFFL_OPS_TOKEN": "ops-tok-secret-999", "ESPN_S2": "super-s2"},
                clear=False,
            ):
                st, hdr, body = _asgi_get(
                    app,
                    "/api/ops/logs?level=ERROR&q=leak&lines=50",
                    headers={"Authorization": "Bearer ops-tok-secret-999"},
                )
                self.assertEqual(st, 200)
                self.assertEqual(hdr.get("cache-control"), "no-store")
                payload = json.loads(body.decode("utf-8"))
                self.assertTrue(payload["exists"])
                self.assertEqual(payload["levelCounts"]["INFO"], 1)
                self.assertEqual(payload["levelCounts"]["WARN"], 1)
                self.assertEqual(payload["levelCounts"]["ERROR"], 1)
                self.assertEqual(payload["matched"], 1)
                entry_raw = payload["entries"][0]["raw"]
                self.assertNotIn("ops-tok-secret-999", entry_raw)
                self.assertNotIn("super-s2", entry_raw)
                self.assertIn("[REDACTED]", entry_raw)

                # Direct helper check for lines clamping
                direct = read_ops_logs(log_file, lines=2)
                self.assertEqual(len(direct["entries"]), 2)
                self.assertEqual(direct["entries"][0]["level"], "WARN")
                self.assertEqual(direct["entries"][1]["level"], "ERROR")


if __name__ == "__main__":
    unittest.main()
