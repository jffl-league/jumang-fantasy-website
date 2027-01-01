"""离线单元测试：active-job.json 心跳快照、流式子进程执行器、实时分片进度与运维脚本语法。"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from src.common import job_status as js
from src.pbp import nflverse
from src.server import scheduler as sched
from src.sync_atlas import run_offpeak_atlas_pipeline


class TestActiveJobAndAssess(unittest.TestCase):
    def test_no_path_does_not_write(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(js.ACTIVE_JOB_ENV, None)
            self.assertIsNone(js.update_active_job(stage="test", message="noop"))

    def test_scope_update_clear_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_file = Path(tmp) / "active-job.json"
            with js.active_job_scope(job_file, job="auto_sync", stage="init"):
                updated = js.update_active_job(
                    job_file,
                    stage="pbp.download",
                    substep="play_by_play_2026.parquet",
                    route="tunnel",
                    bytes_done=512 * 1024,
                    bytes_total=1024 * 1024,
                    speed_kbps=16.0,
                    inst_speed_kbps=20.0,
                    eta_sec=25.0,
                    message="downloading",
                )
                self.assertIsNotNone(updated)
                assert updated is not None
                self.assertEqual(updated["status"], "running")

                out = io.StringIO()
                with mock.patch("sys.stdout", out):
                    rc = js.main(["--file", str(job_file), "--stall-sec", "90"])
                self.assertEqual(rc, 0)
                text = out.getvalue()
                self.assertIn("[RUNNING]", text)
                self.assertIn("route=tunnel", text)
                self.assertIn("50%", text)
                self.assertIn("20KB/s", text)

            after = json.loads(job_file.read_text(encoding="utf-8"))
            self.assertEqual(after["status"], "idle")
            self.assertEqual(after["lastJob"], "auto_sync")
            self.assertEqual(after["lastStatus"], "completed")

    def test_assess_stalled_orphan_and_idle(self) -> None:
        now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
        stalled_doc = {
            "status": "running",
            "pid": 1234,
            "job": "auto_sync",
            "stage": "pbp.download",
            "startedAtUtc": (now - timedelta(minutes=10)).isoformat(timespec="seconds"),
            "updatedAtUtc": (now - timedelta(seconds=180)).isoformat(timespec="seconds"),
        }
        res_stalled = js.assess_active_job(
            stalled_doc, now_utc=now, stall_threshold_sec=90.0, pid_alive_fn=lambda _p: True
        )
        self.assertEqual(res_stalled["state"], "stalled")
        self.assertIn("[STALLED?]", res_stalled["summary"])

        res_orphan = js.assess_active_job(
            stalled_doc, now_utc=now, stall_threshold_sec=90.0, pid_alive_fn=lambda _p: False
        )
        self.assertEqual(res_orphan["state"], "orphan")
        self.assertIn("[EXITED/ORPHAN]", res_orphan["summary"])

        res_idle = js.assess_active_job({"status": "idle", "lastJob": "x", "lastStatus": "ok"})
        self.assertEqual(res_idle["state"], "idle")

    def test_update_ignores_stale_dead_pid_previous_state(self) -> None:
        old_time = datetime(2026, 12, 31, 10, 0, 0, tzinfo=UTC)
        new_time = datetime(2026, 12, 31, 10, 30, 0, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as tmp:
            job_file = Path(tmp) / "active-job.json"
            job_file.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "status": "running",
                        "pid": 999999,
                        "job": "old_dead_job",
                        "stage": "old_stage",
                        "substep": "old_sub",
                        "route": "tunnel",
                        "bytesDone": 1024,
                        "bytesTotal": 2048,
                        "message": "stale message",
                        "startedAtUtc": old_time.isoformat(timespec="seconds"),
                        "updatedAtUtc": old_time.isoformat(timespec="seconds"),
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("src.common.job_status._is_pid_alive", return_value=False):
                updated = js.update_active_job(
                    job_file,
                    stage="release",
                    substep="git fetch",
                    now_utc=new_time,
                )
            assert updated is not None
            self.assertEqual(updated["startedAtUtc"], new_time.isoformat(timespec="seconds"))
            self.assertEqual(updated["job"], "")
            self.assertEqual(updated["route"], "")
            self.assertIsNone(updated["bytesDone"])
            self.assertIsNone(updated["bytesTotal"])
            self.assertEqual(updated["message"], "")

    def test_format_eta(self) -> None:
        self.assertEqual(js.format_eta(None), "-")
        self.assertEqual(js.format_eta(42), "42s")
        self.assertEqual(js.format_eta(192), "3m12s")
        self.assertEqual(js.format_eta(3720), "1h02m")


class TestStreamingSubprocess(unittest.TestCase):
    def test_periodic_heartbeat_and_stdout_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            beats: list[tuple[float, str]] = []
            code = (
                "import sys, time;"
                "sys.stderr.write('step 1 downloading\\n'); sys.stderr.flush();"
                "time.sleep(0.28);"
                'sys.stdout.write(\'SYNC_RESULT {"status":"OK"}\\n\'); sys.stdout.flush();'
            )
            rc, out, err = js.run_subprocess_streaming(
                [sys.executable, "-c", code],
                Path(tmp),
                label="demo",
                heartbeat_sec=0.08,
                heartbeat_mode="periodic",
                on_heartbeat=lambda elapsed, line: beats.append((elapsed, line)),
            )
            self.assertEqual(rc, 0)
            self.assertIn('SYNC_RESULT {"status":"OK"}', out)
            self.assertIn("step 1 downloading", err)
            self.assertGreaterEqual(len(beats), 1)
            self.assertIn("step 1 downloading", beats[-1][1])

    def test_timeout_returns_124(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _out, err = js.run_subprocess_streaming(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                Path(tmp),
                label="slow_cmd",
                timeout=0.15,
            )
            self.assertEqual(rc, 124)
            self.assertIn("timed out", err)


class TestDownloadProgressAndPipelines(unittest.TestCase):
    def test_range_chunked_emits_mid_chunk_progress_and_updates_active_job(self) -> None:
        payload = b"A" * (64 * 1024) + b"B" * (64 * 1024)

        class _ChunkResp:
            status_code = 206
            headers: dict[str, str] = {}

            def raise_for_status(self) -> None:
                pass

            def iter_content(self, _size: int = 65536):
                yield payload[: 64 * 1024]
                yield payload[64 * 1024 :]

            def close(self) -> None:
                pass

        class _Sess:
            def get(self, _url, **_kw):
                return _ChunkResp()

            def close(self) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tmp_file = root / "test.parquet.tmp"
            job_file = root / "active-job.json"
            progress_lines: list[str] = []
            with (
                mock.patch.dict(os.environ, {js.ACTIVE_JOB_ENV: str(job_file)}, clear=False),
                mock.patch.object(nflverse, "_progress", side_effect=progress_lines.append),
            ):
                written = nflverse._download_range_chunked(
                    "https://example.com/test.parquet",
                    tmp_file,
                    len(payload),
                    session=_Sess(),
                    label="test.parquet",
                    route_label="tunnel",
                    workers=1,
                    chunk_bytes=len(payload),
                    progress_interval=0.0,
                )
            self.assertEqual(written, len(payload))
            self.assertGreaterEqual(len(progress_lines), 2)
            self.assertTrue(
                any("[tunnel]" in ln and "inst " in ln and "ETA " in ln for ln in progress_lines)
            )
            doc = json.loads(job_file.read_text(encoding="utf-8"))
            self.assertEqual(doc["route"], "tunnel")
            self.assertEqual(doc["bytesTotal"], len(payload))

    def test_stream_to_file_emits_route_and_speed(self) -> None:
        class _Resp:
            def iter_content(self, _size: int = 65536):
                yield b"12345"
                yield b"67890"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_file = Path(tmp) / "a.bin"
            progress_lines: list[str] = []
            with mock.patch.object(nflverse, "_progress", side_effect=progress_lines.append):
                got = nflverse._stream_to_file(
                    _Resp(),
                    tmp_file,
                    10,
                    label="a.bin",
                    route_label="direct",
                    progress_interval=0.0,
                )
            self.assertEqual(got, 10)
            self.assertTrue(any("[direct]" in ln and "avg " in ln for ln in progress_lines))

    def test_atlas_pipeline_clears_active_job_on_finish(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "data" / "prod.db"
            job_file = root / "data" / "active-job.json"
            db.parent.mkdir(parents=True, exist_ok=True)
            calls: list[list[str]] = []

            def _fake_runner(cmd: list[str], _cwd: Path, env: dict[str, str]):
                calls.append(cmd)
                self.assertEqual(env.get(js.ACTIVE_JOB_ENV), str(job_file))
                self.assertEqual(env.get("JFFL_STREAM_PROGRESS"), "1")
                if "atlas" in cmd:
                    return 0, 'ATLAS_RESULT {"status":"NO_CHANGE","changed":false}\n', ""
                return 0, 'SYNC_RESULT {"status":"OK"}\n', ""

            with mock.patch("src.sync_atlas.ingest_workspace"):
                res = run_offpeak_atlas_pipeline(
                    root,
                    db,
                    runner=_fake_runner,
                    active_job_path=job_file,
                )
            self.assertEqual(res["exitCode"], 0)
            self.assertEqual(len(calls), 2)
            doc = json.loads(job_file.read_text(encoding="utf-8"))
            self.assertEqual(doc["status"], "idle")

    def test_scheduler_sets_active_job_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "data" / "prod.db"
            db.parent.mkdir(parents=True, exist_ok=True)
            s = sched.AutoSyncScheduler(root=root, db_path=db, enabled=False, season=2026)
            self.assertEqual(s.active_job_file.name, "active-job.json")

    def test_ops_shell_scripts_syntax_valid(self) -> None:
        repo = Path(__file__).resolve().parent.parent
        for rel in (
            "scripts/ops/status.sh",
            "scripts/ops/sync-now.sh",
            "scripts/ops/deploy-prod.sh",
            "scripts/ops/deploy-dev.sh",
        ):
            proc = subprocess.run(
                ["bash", "-n", str(repo / rel)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{rel}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
