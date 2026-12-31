"""离线单元测试：后端 CLI 与日志时间自动时区转换。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from src.common import job_status, time_fmt
from src.common import logging as log_cli
from src.common import network as net


class TestTimeFmt(unittest.TestCase):
    def test_resolve_display_tz_precedence_and_fallback(self) -> None:
        winter = datetime(2026, 12, 16, 1, 30, 0, tzinfo=UTC)
        summer = datetime(2026, 8, 26, 4, 0, 0, tzinfo=UTC)

        tz, short, display = time_fmt.resolve_display_tz(
            "America/Los_Angeles", env={"TZ": "Asia/Shanghai"}, ref_utc=winter
        )
        self.assertEqual(getattr(tz, "key", None), "America/Los_Angeles")
        self.assertEqual(short, "UTC-8")
        self.assertEqual(display, "America/Los_Angeles (UTC-8)")

        _, short_dst, display_dst = time_fmt.resolve_display_tz(
            env={"TZ": "America/Los_Angeles"}, ref_utc=summer
        )
        self.assertEqual(short_dst, "UTC-7")
        self.assertEqual(display_dst, "America/Los_Angeles (UTC-7)")

        _, short_utc, display_utc = time_fmt.resolve_display_tz("UTC", ref_utc=winter)
        self.assertEqual(short_utc, "UTC")
        self.assertEqual(display_utc, "UTC")

        # Invalid TZ name safely falls back to env / system TZ
        _, fallback_short, _ = time_fmt.resolve_display_tz(
            "Invalid/NoSuchZone", env={"TZ": "Asia/Shanghai"}, ref_utc=winter
        )
        self.assertEqual(fallback_short, "UTC+8")

    def test_format_local_timestamp_and_log_line_conversion(self) -> None:
        la = ZoneInfo("America/Los_Angeles")
        bjt = ZoneInfo("Asia/Shanghai")

        self.assertEqual(
            time_fmt.format_local_timestamp(
                "2026-12-16T01:30:05Z", tz=la, include_seconds=True, include_tz=True
            ),
            "2026/12/15 17:30:05 UTC-8",
        )
        self.assertEqual(
            time_fmt.format_local_timestamp(
                "2026-12-16T01:30:05Z", tz=bjt, include_seconds=False, include_tz=False
            ),
            "2026/12/16 09:30",
        )

        line = (
            "[2026-12-31 15:25:00 BJT | 2026-12-31T07:25:00Z] [INFO] nextCheck=2026-12-31T08:00:00Z"
        )
        converted = time_fmt.localize_log_line(line, tz=la)
        self.assertEqual(
            converted,
            "[2026/12/30 23:25:00 UTC-8] [INFO] nextCheck=2026/12/31 00:00:00 UTC-8",
        )


class TestCliLogsTimezone(unittest.TestCase):
    def test_cli_logs_history_network_and_autosync_localize_by_tz(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            logs_dir = root / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)

            # sync-history.jsonl
            (logs_dir / "sync-history.jsonl").write_text(
                json.dumps(
                    {
                        "startedAt": "2026-12-16T09:30:05+08:00",
                        "trigger": "schedule",
                        "checkpoint": "B",
                        "status": "SYNCED",
                        "durationSec": 12.3,
                        "exitCode": 0,
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            # auto-sync.log
            (logs_dir / "auto-sync.log").write_text(
                "[2026-12-16 09:30:05 BJT | 2026-12-16T01:30:05Z] [INFO] next=2026-12-16T02:00:00Z\n",
                encoding="utf-8",
            )

            # network-route.jsonl
            net.record_network_event(
                root,
                module="espn.cli",
                url="https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026",
                configured_mode="direct_first",
                final_route="direct",
                outcome="ok",
                duration_sec=1.2,
                now_utc=datetime(2026, 12, 16, 1, 30, 5, tzinfo=UTC),
            )

            # 1) sync history with --tz America/Los_Angeles
            out_hist = io.StringIO()
            with mock.patch("sys.stdout", out_hist):
                rc = log_cli.main(["--root", str(root), "--tz", "America/Los_Angeles"])
            self.assertEqual(rc, 0)
            hist_text = out_hist.getvalue()
            self.assertIn("时间(UTC-8)", hist_text)
            self.assertIn("2026/12/15 17:30:05", hist_text)

            # 2) --network --raw with --tz America/Los_Angeles
            out_raw = io.StringIO()
            with mock.patch("sys.stdout", out_raw):
                rc = log_cli.main(
                    ["--root", str(root), "--network", "--raw", "--tz", "America/Los_Angeles"]
                )
            self.assertEqual(rc, 0)
            raw_text = out_raw.getvalue()
            self.assertIn("时间(UTC-8)", raw_text)
            self.assertIn("2026/12/15 17:30:05", raw_text)

            # 3) --network --by-hour with --tz America/Los_Angeles (01:30 UTC -> hour 17 LA)
            out_hr = io.StringIO()
            with mock.patch("sys.stdout", out_hr):
                rc = log_cli.main(
                    ["--root", str(root), "--network", "--by-hour", "--tz", "America/Los_Angeles"]
                )
            self.assertEqual(rc, 0)
            hr_text = out_hr.getvalue()
            self.assertIn("时段(UTC-8)", hr_text)
            self.assertIn("17:00", hr_text)

            # 4) --auto-sync with TZ env var
            out_auto = io.StringIO()
            with (
                mock.patch.dict("os.environ", {"TZ": "America/Los_Angeles"}, clear=False),
                mock.patch("sys.stdout", out_auto),
            ):
                rc = log_cli.main(["--root", str(root), "--auto-sync", "--limit", "5"])
            self.assertEqual(rc, 0)
            self.assertIn(
                "[2026/12/15 17:30:05 UTC-8] [INFO] next=2026/12/15 18:00:00 UTC-8",
                out_auto.getvalue(),
            )

    def test_job_status_idle_localizes_finished_at(self) -> None:
        doc = {
            "status": "idle",
            "lastJob": "sync-all",
            "lastStatus": "completed",
            "finishedAtUtc": "2026-12-16T01:30:05Z",
        }
        res = job_status.assess_active_job(doc, tz=ZoneInfo("America/Los_Angeles"))
        self.assertIn("2026/12/15 17:30:05 UTC-8", res["summary"])


if __name__ == "__main__":
    unittest.main()
