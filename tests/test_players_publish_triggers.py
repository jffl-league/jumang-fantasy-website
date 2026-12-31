"""WB-04S.2 同步触发点离线测试：调度器（普通/分级）、图鉴同步与手动脚本（严格模式）。"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.players import publish
from src.sync_atlas import run_offpeak_atlas_pipeline
from tests import players_publish_fixture as fx

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_KEYS = ("JFFL_BASE_LIST_DIR", "JFFL_BASE_LIST_ROOT", "JFFL_BASE_LIST_MAX_AGE_HOURS")
NOW = publish._parse_iso_utc("2026-12-17T00:00:00Z")
assert NOW is not None
WEEK16_NOW = publish._parse_iso_utc("2026-12-24T00:00:00Z")
assert WEEK16_NOW is not None


class _TriggerCase(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04s2_trig_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.runtime = self.ws["runtime"]
        cached = self.repo / "_pbp_cache" / fx.PARQUET_NAME
        cached.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.ws["parquet"], cached)
        self.cached_parquet = cached
        self._patch_env = mock.patch.dict(
            os.environ, {"JFFL_BASE_LIST_DIR": str(self.runtime)}, clear=False
        )
        self._patch_env.start()

    def tearDown(self) -> None:
        self._patch_env.stop()
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _active(self) -> Path:
        return self.runtime / publish.BASE_LIST_FILENAME


class SchedulerTriggerTests(_TriggerCase):
    def _run_legacy(self, events: list[str]) -> dict[str, Any]:
        from src.server.scheduler import run_prod_sync_pipeline

        sync_payload = {
            "status": "SYNCED",
            "exitCode": 0,
            "changed": True,
            "leagues": {"alpha": {"steps": {"pbp": {"status": "BUILT", "week": 15}}}},
        }

        def fake_sub(cmd: list[str], **_kw: Any) -> Any:
            events.append("sync")
            return mock.Mock(
                returncode=0,
                stdout=f"SYNC_RESULT {json.dumps(sync_payload)}\n",
                stderr="",
            )

        def fake_ingest(_root: Path, db_path: Path) -> None:
            events.append(f"ingest:{db_path.name}")

        def fake_long(_root: Path, **_kw: Any) -> dict[str, Any]:
            events.append("long")
            return {"status": "BUILT", "built": ["alpha"]}

        real_hook = publish.publish_after_sync

        def wrapped(*args: Any, **kwargs: Any) -> dict[str, Any]:
            events.append("publish")
            return real_hook(*args, **kwargs)

        root = self.repo
        prod_db = self.base / "data" / "prod.db"
        dev_db = self.base / "data" / "dev.db"
        with (
            mock.patch("src.server.scheduler.subprocess.run", side_effect=fake_sub),
            mock.patch("src.server.scheduler.ingest_workspace", side_effect=fake_ingest),
            mock.patch("src.sync_long.render_all_long_reports", side_effect=fake_long),
            mock.patch("src.players.publish.publish_after_sync", side_effect=wrapped),
        ):
            return run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)

    def test_legacy_pipeline_publishes_after_long_reports(self) -> None:
        events: list[str] = []
        result = self._run_legacy(events)
        self.assertEqual(result["exitCode"], 0)
        self.assertEqual(events, ["sync", "ingest:prod.db", "ingest:dev.db", "long", "publish"])
        self.assertTrue(self._active().is_file())
        doc = json.loads(self._active().read_text(encoding="utf-8"))
        self.assertEqual((doc["season"], doc["week"]), (2026, 15))

    def test_legacy_pipeline_failure_does_not_publish(self) -> None:
        from src.server.scheduler import run_prod_sync_pipeline

        events: list[str] = []
        with (
            mock.patch(
                "src.server.scheduler.subprocess.run",
                return_value=mock.Mock(
                    returncode=2,
                    stdout='SYNC_RESULT {"status":"SYNC_FAILED","exitCode":2,"changed":false}\n',
                    stderr="",
                ),
            ),
            mock.patch("src.server.scheduler.ingest_workspace") as mock_ingest,
            mock.patch("src.players.publish.publish_after_sync") as mock_hook,
        ):
            result = run_prod_sync_pipeline(self.repo, self.base / "prod.db")
        self.assertEqual(result["exitCode"], 2)
        self.assertEqual(result["status"], "SYNC_FAILED")
        mock_ingest.assert_not_called()
        mock_hook.assert_not_called()
        self.assertFalse(self._active().exists())
        self.assertEqual(events, [])

    def test_legacy_pipeline_hook_exception_does_not_change_sync_result(self) -> None:
        from src.server.scheduler import run_prod_sync_pipeline

        with (
            mock.patch(
                "src.server.scheduler.subprocess.run",
                return_value=mock.Mock(
                    returncode=0,
                    stdout='SYNC_RESULT {"status":"SYNCED","exitCode":0,"changed":false}\n',
                    stderr="",
                ),
            ),
            mock.patch("src.server.scheduler.ingest_workspace"),
            mock.patch("src.players.publish.publish_after_sync", side_effect=RuntimeError("boom")),
        ):
            result = run_prod_sync_pipeline(self.repo, self.base / "prod.db")
        self.assertEqual(result["exitCode"], 0)
        self.assertEqual(result["status"], "SYNCED")
        self.assertFalse(result["changed"])
        self.assertFalse(self._active().exists())

    def test_staged_pipeline_publishes_once_on_success_and_not_when_tripped(self) -> None:
        from src.server.scheduler import _publish_base_list_nonblocking, run_prod_sync_pipeline

        events: list[str] = []

        class FakePopen:
            def __init__(self, cmd: list[str], **_kw: Any) -> None:
                self.returncode: int | None = None

            def communicate(self) -> tuple[str, str]:
                self.returncode = 0
                return 'SYNC_RESULT {"status":"SYNCED"}\n', ""

            def poll(self) -> int | None:
                return self.returncode

            def terminate(self) -> None:
                self.returncode = -15

            def wait(self, timeout: float | None = None) -> int:
                return -15 if self.returncode is None else self.returncode

        def fake_panel(cmd: list[str], **_kw: Any) -> Any:
            return mock.Mock(
                returncode=0,
                stdout='SYNC_RESULT {"status":"SYNCED","exitCode":0,"changed":true}\n',
                stderr="",
            )

        def fake_pbp(_root: Path, **_kw: Any) -> dict[str, Any]:
            events.append("pbp")
            return {
                "status": "BUILT",
                "exitCode": 0,
                "changed": True,
                "leagues": {"alpha": {"steps": {"pbp": {"status": "BUILT", "week": 15}}}},
            }

        def fake_long(_root: Path, **_kw: Any) -> dict[str, Any]:
            events.append("long")
            return {"status": "BUILT", "built": ["alpha"]}

        real_hook = publish.publish_after_sync

        def wrapped(*args: Any, **kwargs: Any) -> dict[str, Any]:
            events.append("publish")
            return real_hook(*args, **kwargs)

        prod_db = self.base / "data" / "prod.db"
        dev_db = self.base / "data" / "dev.db"
        with (
            mock.patch("src.server.scheduler.subprocess.Popen", side_effect=FakePopen),
            mock.patch("src.server.scheduler.subprocess.run", side_effect=fake_panel),
            mock.patch(
                "src.server.scheduler.ingest_workspace",
                side_effect=lambda _r, db_path: events.append(f"ingest:{Path(db_path).name}"),
            ),
            mock.patch("src.sync_pbp.run_all_pbp_refresh", side_effect=fake_pbp),
            mock.patch("src.sync_long.render_all_long_reports", side_effect=fake_long),
            mock.patch("src.players.publish.publish_after_sync", side_effect=wrapped),
        ):
            result = run_prod_sync_pipeline(
                self.repo,
                prod_db,
                mirror_db_path=dev_db,
                skip_atlas=True,
                staged_panel_pbp=True,
                season=2026,
            )
        self.assertEqual(result["exitCode"], 0)
        self.assertEqual(events.count("publish"), 1)
        self.assertEqual(events[-1], "publish")
        self.assertTrue(self._active().is_file())

        with (
            mock.patch("src.server.scheduler.subprocess.Popen", side_effect=FakePopen),
            mock.patch(
                "src.server.scheduler.subprocess.run",
                return_value=mock.Mock(
                    returncode=9,
                    stdout='SYNC_RESULT {"status":"RATE_LIMITED","circuitBreaker":{"tripped":true,"reason":"RATE_LIMITED"}}\n',
                    stderr="",
                ),
            ),
            mock.patch("src.server.scheduler.ingest_workspace"),
            mock.patch("src.players.publish.publish_after_sync") as mock_hook,
        ):
            tripped = run_prod_sync_pipeline(
                self.repo, prod_db, mirror_db_path=dev_db, staged_panel_pbp=True
            )
        self.assertTrue(tripped["circuitTripped"])
        mock_hook.assert_not_called()

        with (
            mock.patch("src.players.publish.publish_after_sync", side_effect=RuntimeError("boom")),
        ):
            direct = _publish_base_list_nonblocking(self.repo, prod_db)
        self.assertEqual(direct["status"], "failed")
        self.assertIn("hook_exception:RuntimeError", direct["reason"])

    def test_nonblocking_hook_publishes_without_db_write(self) -> None:
        from src.server.scheduler import _publish_base_list_nonblocking

        prod_db = self.base / "data" / "not-touched.db"
        result = _publish_base_list_nonblocking(self.repo, prod_db)
        self.assertEqual(result["status"], "published")
        self.assertFalse(prod_db.exists())


class AtlasTriggerTests(_TriggerCase):
    def _runner(self, atlas_rc: int, events: list[str]) -> Any:
        def fake_runner(cmd: list[str], _cwd: Path, _env: dict[str, str]) -> tuple[int, str, str]:
            if "--sync-cache-only" in cmd:
                events.append("prefetch")
                return 0, 'SYNC_RESULT {"status":"SYNCED","tables":"atlas"}\n', ""
            events.append("atlas")
            if atlas_rc != 0:
                return atlas_rc, 'ATLAS_BUILD_RESULT {"status":"EXPORT_ERROR"}\n', "boom\n"
            return 0, 'ATLAS_BUILD_RESULT {"status":"BUILT","changed":true}\n', ""

        return fake_runner

    def test_atlas_pipeline_publishes_after_ingest(self) -> None:
        events: list[str] = []
        real_hook = publish.publish_after_sync

        def wrapped(*args: Any, **kwargs: Any) -> dict[str, Any]:
            events.append("publish")
            return real_hook(*args, **kwargs)

        prod_db = self.base / "data" / "prod.db"
        dev_db = self.base / "data" / "dev.db"
        with (
            mock.patch(
                "src.sync_atlas.ingest_workspace",
                side_effect=lambda _r, db_path: events.append(f"ingest:{Path(db_path).name}"),
            ),
            mock.patch("src.players.publish.publish_after_sync", side_effect=wrapped),
        ):
            result = run_offpeak_atlas_pipeline(
                self.repo,
                prod_db,
                mirror_db_path=dev_db,
                season=2026,
                runner=self._runner(0, events),
            )
        self.assertEqual(result["status"], "BUILT")
        self.assertEqual(
            events, ["prefetch", "atlas", "ingest:prod.db", "ingest:dev.db", "publish"]
        )
        self.assertTrue(self._active().is_file())

    def test_atlas_pipeline_failure_or_hook_error_keeps_main_result(self) -> None:
        events: list[str] = []
        prod_db = self.base / "data" / "prod.db"
        with (
            mock.patch("src.sync_atlas.ingest_workspace"),
            mock.patch("src.players.publish.publish_after_sync") as mock_hook,
        ):
            failed = run_offpeak_atlas_pipeline(
                self.repo, prod_db, season=2026, runner=self._runner(5, events)
            )
        self.assertEqual(failed["status"], "ATLAS_FAILED")
        self.assertEqual(failed["exitCode"], 5)
        mock_hook.assert_not_called()
        self.assertFalse(self._active().exists())

        ok_events: list[str] = []
        with (
            mock.patch("src.sync_atlas.ingest_workspace"),
            mock.patch("src.players.publish.publish_after_sync", side_effect=RuntimeError("boom")),
        ):
            still_built = run_offpeak_atlas_pipeline(
                self.repo, prod_db, season=2026, runner=self._runner(0, ok_events)
            )
        self.assertEqual(still_built["status"], "BUILT")
        self.assertEqual(still_built["exitCode"], 0)


class SyncNowShellTests(_TriggerCase):
    def _write_executable(self, path: Path, content: str) -> Path:
        path.write_text(content, encoding="utf-8", newline="\n")
        try:
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass
        return path

    def _layout(self, name: str) -> dict[str, Path]:
        root = self.base / name
        (root / ".live-release").mkdir(parents=True)
        (root / "logs").mkdir(parents=True)
        (root / "data").mkdir(parents=True)
        (root / "data" / "prod.db").write_bytes(b"sqlite")
        (root / "data" / "dev.db").write_bytes(b"sqlite")
        fakebin = root / "fakebin"
        fakebin.mkdir()
        log = root / "fake_calls.log"
        self._write_executable(
            fakebin / "id",
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "-u" ]; then echo 1001; exit 0; fi\n'
            'if [ "$1" = "-un" ]; then echo jffl; exit 0; fi\n'
            "exit 0\n",
        )
        self._write_executable(fakebin / "flock", "#!/usr/bin/env bash\nexit 0\n")
        fake_py = self._write_executable(
            fakebin / "fake_python",
            "#!/usr/bin/env bash\n"
            'printf \'CALL %s\\n\' "$*" >> "$FAKE_LOG"\n'
            'printf \'ENV %s\\n\' "${JFFL_BASE_LIST_DIR:-}" >> "$FAKE_LOG"\n'
            'if [ "$1" = "-m" ] && [ "$2" = "src.cli" ] && [ "$3" = "sync" ]; then\n'
            '  printf \'SYNC_RESULT {"status":"SYNCED","exitCode":0,"changed":false}\\n\'\n'
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "-m" ] && [ "$2" = "src.players.publish" ]; then\n'
            '  exit "${FAKE_PUBLISH_RC:-0}"\n'
            "fi\n"
            'if [ "$1" = "-c" ]; then\n'
            '  case "$2" in\n'
            "    *record_external_sync_result*) printf '    [STATE] fake\\n' ;;\n"
            "    *) printf 'false\\n' ;;\n"
            "  esac\n"
            "  exit 0\n"
            "fi\n"
            "exit 0\n",
        )
        return {"root": root, "fakebin": fakebin, "log": log, "python": fake_py}

    def _run_sync_now(
        self, layout: dict[str, Path], *, publish_rc: int, extra_env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("JFFL_BASE_LIST_DIR", None)
        env.pop("JFFL_BASE_LIST_ROOT", None)
        env.update(
            {
                "PATH": f"{layout['fakebin'].as_posix()}:{env.get('PATH', '')}",
                "JFFL_ROOT": layout["root"].as_posix(),
                "JFFL_PYTHON": layout["python"].as_posix(),
                "JFFL_USER": "jffl",
                "FAKE_LOG": layout["log"].as_posix(),
                "FAKE_PUBLISH_RC": str(publish_rc),
            }
        )
        env.update({key: value for key, value in extra_env.items()})
        return subprocess.run(
            ["bash", "scripts/ops/sync-now.sh"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_sync_now_publishes_with_derived_or_explicit_runtime_dir(self) -> None:
        layout = self._layout("run_ok")
        base_root = self.base / "base-list-root"
        proc = self._run_sync_now(
            layout, publish_rc=0, extra_env={"JFFL_BASE_LIST_ROOT": base_root.as_posix()}
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[3.5/4] 刷新球员数据中心基础名单", proc.stdout)
        self.assertNotIn("[WARN] 基础名单发布步骤异常", proc.stderr)
        log_text = layout["log"].read_text(encoding="utf-8")
        self.assertIn("-m src.players.publish --root", log_text)
        self.assertIn("--env-name prod", log_text)
        expected_dir = f"{base_root.as_posix()}/prod"
        self.assertIn(f"ENV {expected_dir}", log_text)
        published_at = proc.stdout.index("[3.5/4] 刷新球员数据中心基础名单")
        long_at = proc.stdout.index("[3/4]")
        summary_at = proc.stdout.index("[4/4]")
        self.assertLess(long_at, published_at)
        self.assertLess(published_at, summary_at)

        layout2 = self._layout("run_override")
        custom_dir = (self.base / "custom" / "prod").as_posix()
        proc2 = self._run_sync_now(
            layout2, publish_rc=0, extra_env={"JFFL_BASE_LIST_DIR": custom_dir}
        )
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertIn(f"ENV {custom_dir}", layout2["log"].read_text(encoding="utf-8"))

    def test_sync_now_strict_mode_ignores_publish_failure(self) -> None:
        layout = self._layout("run_fail")
        proc = self._run_sync_now(layout, publish_rc=1, extra_env={})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[WARN] 基础名单发布步骤异常", proc.stderr)
        self.assertIn("[OK] 全量同步", proc.stdout)
        self.assertIn("[4/4] 同步后状态摘要", proc.stdout)
        log_text = layout["log"].read_text(encoding="utf-8")
        self.assertIn("/var/lib/jffl/base-list/prod", log_text)
        self.assertNotIn("set -e", log_text)


class PublishOnlyTriggerIsolationTests(unittest.TestCase):
    def test_ecosystem_default_matches_script_default(self) -> None:
        script = (REPO_ROOT / "scripts" / "ops" / "sync-now.sh").read_text(encoding="utf-8")
        self.assertIn(
            'JFFL_BASE_LIST_ROOT="${JFFL_BASE_LIST_ROOT:-/var/lib/jffl/base-list}"', script
        )
        self.assertIn(
            'JFFL_BASE_LIST_DIR="${JFFL_BASE_LIST_DIR:-$JFFL_BASE_LIST_ROOT/prod}"', script
        )
        self.assertIn("export JFFL_BASE_LIST_ROOT JFFL_BASE_LIST_DIR", script)
        ecosystem = (REPO_ROOT / "ecosystem.config.cjs").read_text(encoding="utf-8")
        self.assertIn("process.env.JFFL_BASE_LIST_ROOT || '/var/lib/jffl/base-list'", ecosystem)
        self.assertIn("path.join(BASE_LIST_ROOT, 'prod')", ecosystem)
        self.assertIn("path.join(BASE_LIST_ROOT, 'dev')", ecosystem)

    def test_sync_now_defines_single_heartbeat_helper(self) -> None:
        script_path = REPO_ROOT / "scripts" / "ops" / "sync-now.sh"
        script = script_path.read_text(encoding="utf-8")
        self.assertEqual(script.count("run_with_heartbeat() {"), 1)
        syntax = subprocess.run(
            ["bash", "-n", str(script_path)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)


if __name__ == "__main__":
    unittest.main()
