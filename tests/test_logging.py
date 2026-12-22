import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from src import cli
from src.common import logging as sync_log
from src.common.constants import BJT
from src.deploy import pack


class TestLoggingAndObservability(unittest.TestCase):
    def test_sanitize_value_masks_env_secrets_and_sensitive_keys(self) -> None:
        raw = {
            "status": "FAILED",
            "detail": "bad auth secretVal123",
            "nested": [{"espn_s2": "cookie-value", "webhookUrl": "https://qyapi.weixin.qq.com/x"}],
            "token": "abc",
            "safeCount": 14,
        }
        cleaned = sync_log.sanitize_value(raw, ("secretVal123",))
        self.assertEqual(cleaned["detail"], "bad auth [REDACTED]")
        self.assertEqual(cleaned["nested"][0]["espn_s2"], "[REDACTED]")
        self.assertEqual(cleaned["nested"][0]["webhookUrl"], "[REDACTED]")
        self.assertEqual(cleaned["token"], "[REDACTED]")
        self.assertEqual(cleaned["safeCount"], 14)

    def test_compute_schedule_drift_in_window_and_delayed(self) -> None:
        # 2026-12-14 is Monday; checkpoint D is Mon 12:30 / 13:30 BJT
        in_win = sync_log.compute_schedule_drift(datetime(2026, 12, 14, 12, 37, tzinfo=BJT))
        self.assertEqual(in_win["checkpoint"], "D")
        self.assertTrue(in_win["inWindow"])
        self.assertEqual(in_win["targetAt"], "2026-12-14T12:30+08:00")
        self.assertEqual(in_win["scheduleDriftMin"], 7.0)

        delayed = sync_log.compute_schedule_drift(datetime(2026, 12, 14, 22, 56, tzinfo=BJT))
        self.assertEqual(delayed["checkpoint"], "D")
        self.assertFalse(delayed["inWindow"])
        self.assertEqual(delayed["targetAt"], "2026-12-14T13:30+08:00")
        self.assertEqual(delayed["scheduleDriftMin"], 566.0)

    def test_append_jsonl_history_rotates_and_loads_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_path = root / "logs" / "sync-history.jsonl"
            for idx in range(5):
                sync_log.append_jsonl_history(
                    log_path,
                    {
                        "runId": f"r{idx}",
                        "startedAt": f"2026-12-14T10:0{idx}:00+08:00",
                        "status": "NO_CHANGE",
                        "exitCode": 0,
                    },
                    max_entries=3,
                )
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            loaded = sync_log.load_history(root, source="jsonl")
            self.assertEqual([e["runId"] for e in loaded], ["r4", "r3", "r2"])

    def test_update_sync_status_file_preserves_last_success_and_passes_pack_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "preview-fusion"
            (site / "assets").mkdir(parents=True)
            (site / "data").mkdir(parents=True)
            for rel in pack.FILES:
                if rel == "周报长图.png":
                    (site / rel).write_bytes(b"\x89PNG\r\n\x1a\n")
                else:
                    (site / rel).write_text("/* ok */\n", encoding="utf-8")
            (site / "data" / "league.json").write_text('{"week": 14}', encoding="utf-8")

            status_path = site / "data" / "sync-status.json"
            with mock.patch.dict(
                os.environ,
                {"ESPN_S2": "super-secret-s2", "EDGEONE_API_TOKEN": "eo-tok-999"},
                clear=False,
            ):
                ok_entry = sync_log.build_log_entry(
                    {
                        "status": "SYNCED",
                        "exitCode": 0,
                        "changed": True,
                        "deployed": True,
                        "startedAt": "2026-12-14T12:37:00+08:00",
                        "finishedAt": "2026-12-14T12:38:00+08:00",
                        "durationSec": 60.0,
                        "checkpoint": "D",
                        "scheduleDriftMin": 7.0,
                        "steps": {
                            "deploy": {
                                "status": "DEPLOYED",
                                "exitCode": 0,
                                "deployUrl": "https://example.edgeone.dev",
                            }
                        },
                    },
                    trigger="schedule",
                    run_id="101",
                )
                sync_log.update_sync_status_file(status_path, ok_entry, max_entries=2)

                fail_entry = sync_log.build_log_entry(
                    {
                        "status": "PBP_FAILED",
                        "exitCode": 4,
                        "startedAt": "2026-12-14T13:37:00+08:00",
                        "finishedAt": "2026-12-14T13:37:20+08:00",
                        "durationSec": 20.0,
                        "checkpoint": "D",
                        "scheduleDriftMin": 7.0,
                        "steps": {
                            "pbp": {
                                "status": "NETWORK_ERROR",
                                "exitCode": 4,
                                "detail": "failed using super-secret-s2 and eo-tok-999",
                            }
                        },
                    },
                    trigger="workflow_dispatch",
                    run_id="102",
                )
                snap = sync_log.update_sync_status_file(status_path, fail_entry, max_entries=2)

            self.assertEqual(snap["lastSuccessAt"], "2026-12-14T12:38:00+08:00")
            self.assertEqual([h["runId"] for h in snap["history"]], ["102", "101"])
            raw_status = status_path.read_text(encoding="utf-8")
            self.assertNotIn("super-secret-s2", raw_status)
            self.assertNotIn("eo-tok-999", raw_status)

            # Must pass pack.py credential scan cleanly!
            _rel, missing, bad = pack.validate_site(site)
            self.assertEqual(missing, [])
            self.assertEqual(bad, [])

            # CLI `logs` queries both jsonl & status cleanly
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    ["logs", "--root", str(root), "--source", "status", "--failed-only", "--json"]
                )
            self.assertEqual(rc, 0)
            out_items = json.loads(buf.getvalue())
            self.assertEqual(len(out_items), 1)
            self.assertEqual(out_items[0]["runId"], "102")

            buf_tbl = io.StringIO()
            with contextlib.redirect_stdout(buf_tbl):
                rc2 = cli.main(["logs", "--root", str(root), "--source", "status"])
            self.assertEqual(rc2, 0)
            self.assertIn("PBP_FAILED", buf_tbl.getvalue())
            self.assertIn("+7.0m", buf_tbl.getvalue())

    def test_build_log_entry_extracts_multi_league_failure_details(self) -> None:
        with mock.patch.dict(os.environ, {"ESPN_S2": "ultra-secret-s2"}, clear=False):
            entry = sync_log.build_log_entry(
                {
                    "status": "PARTIAL_FAILED",
                    "exitCode": -6,
                    "changed": True,
                    "startedAt": "2026-12-22T14:32:59+08:00",
                    "finishedAt": "2026-12-22T14:46:14+08:00",
                    "durationSec": 795.09,
                    "leagues": {
                        "elite": {
                            "status": "LONG_FAILED",
                            "exitCode": -6,
                            "steps": {
                                "build": {"status": "BUILT", "exitCode": 0},
                                "long": {
                                    "status": "FAILED",
                                    "exitCode": -6,
                                    "stderr": "SIGABRT\nnear ultra-secret-s2",
                                },
                            },
                        },
                        "rookie": {
                            "status": "SYNCED",
                            "exitCode": 0,
                            "steps": {"build": {"status": "BUILT", "exitCode": 0}},
                        },
                    },
                    "steps": {
                        "manifest": {"status": "NO_CHANGE", "exitCode": 0},
                    },
                }
            )
        self.assertEqual(entry["failedStage"], "elite:long")
        self.assertIn("elite(long: SIGABRT near [REDACTED])", entry["error"])
        self.assertNotIn("ultra-secret-s2", entry["error"])


if __name__ == "__main__":
    unittest.main()
