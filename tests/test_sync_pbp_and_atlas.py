"""离线单元测试：src.sync_pbp 与 src.sync_atlas。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.sync_atlas import run_offpeak_atlas_pipeline
from src.sync_pbp import run_all_pbp_refresh


def _make_root(base: Path) -> Path:
    cfg_dir = base / "config" / "leagues"
    cfg_dir.mkdir(parents=True)
    (base / "config" / "league.json").write_text(
        json.dumps({"defaultLeague": "elite", "defaultSeason": 2026}),
        encoding="utf-8",
    )
    (cfg_dir / "elite.json").write_text(
        json.dumps({"slug": "elite", "name": "Elite", "order": 0}),
        encoding="utf-8",
    )
    (cfg_dir / "rookie.json").write_text(
        json.dumps({"slug": "rookie", "name": "Rookie", "order": 10, "syncEnabled": True}),
        encoding="utf-8",
    )
    (cfg_dir / "salarycap.json").write_text(
        json.dumps({"slug": "salarycap", "name": "SalaryCap", "order": 20, "syncEnabled": True}),
        encoding="utf-8",
    )
    return base


class TestSyncPbp(unittest.TestCase):
    def test_all_leagues_built_no_change_and_skip_with_offline_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))
            calls: list[list[str]] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                calls.append(cmd)
                slug = cmd[cmd.index("--league") + 1]
                if slug == "elite":
                    return 0, 'SYNC_RESULT {"status":"BUILT","week":16}\n', ""
                if slug == "rookie":
                    return 0, 'SYNC_RESULT {"status":"NO_CHANGE","week":16}\n', ""
                return 0, 'SYNC_RESULT {"status":"SKIP_NO_GAMES","week":16}\n', ""

            res = run_all_pbp_refresh(
                root, offline=True, season=2026, runner=fake_runner, quiet=True
            )
            self.assertEqual(res["status"], "BUILT")
            self.assertEqual(res["exitCode"], 0)
            self.assertTrue(res["changed"])
            self.assertEqual(res["built"], ["elite"])
            self.assertEqual(res["unchanged"], ["rookie"])
            self.assertEqual(res["skipped"], ["salarycap"])
            self.assertEqual(res["leagues"]["elite"]["steps"]["pbp"]["status"], "BUILT")
            self.assertEqual(len(calls), 3)
            for cmd in calls:
                self.assertIn("--offline", cmd)
                self.assertIn("--season", cmd)

    def test_partial_failure_returns_nonzero_and_keeps_built_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                slug = cmd[cmd.index("--league") + 1]
                if slug == "elite":
                    return 0, 'SYNC_RESULT {"status":"BUILT","week":16}\n', ""
                if slug == "rookie":
                    return 5, 'SYNC_RESULT {"status":"EXPORT_ERROR","detail":"mismatch"}\n', ""
                return 0, 'SYNC_RESULT {"status":"NO_CHANGE","week":16}\n', ""

            res = run_all_pbp_refresh(root, runner=fake_runner, quiet=True)
            self.assertEqual(res["status"], "PARTIAL_FAILED")
            self.assertEqual(res["exitCode"], 5)
            self.assertTrue(res["changed"])
            self.assertEqual(res["failed"], ["rookie"])


class TestOffpeakAtlasPipeline(unittest.TestCase):
    def test_prefetch_then_offline_build_then_ingest_prod_and_dev(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            events: list[str] = []
            seen_cmds: list[list[str]] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                seen_cmds.append(list(cmd))
                if "--sync-cache-only" in cmd:
                    events.append("prefetch")
                    return 0, 'SYNC_RESULT {"status":"SYNCED","tables":"atlas"}\n', ""
                events.append("atlas")
                return 0, 'ATLAS_BUILD_RESULT {"status":"BUILT","changed":true}\n', ""

            with mock.patch(
                "src.sync_atlas.ingest_workspace",
                side_effect=lambda _r, db_path: events.append(f"ingest:{db_path.name}"),
            ):
                res = run_offpeak_atlas_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    season=2026,
                    runner=fake_runner,
                )

            self.assertEqual(res["status"], "BUILT")
            self.assertEqual(res["exitCode"], 0)
            self.assertTrue(res["changed"])
            self.assertEqual(events, ["prefetch", "atlas", "ingest:prod.db", "ingest:dev.db"])
            self.assertIn("atlas", seen_cmds[0])
            self.assertIn("--offline", seen_cmds[1])

    def test_no_change_skips_ingest_and_prefetch_failure_falls_back_online(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            prod_db.parent.mkdir(parents=True)
            prod_db.write_bytes(b"sqlite")
            dev_db.write_bytes(b"sqlite")
            seen_cmds: list[list[str]] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                seen_cmds.append(list(cmd))
                if "--sync-cache-only" in cmd:
                    return 4, 'SYNC_RESULT {"status":"NETWORK_ERROR"}\n', ""
                return 0, 'ATLAS_BUILD_RESULT {"status":"NO_CHANGE","changed":false}\n', ""

            with mock.patch("src.sync_atlas.ingest_workspace") as mock_ingest:
                res = run_offpeak_atlas_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    runner=fake_runner,
                )

            self.assertEqual(res["status"], "NO_CHANGE")
            self.assertFalse(res["changed"])
            self.assertNotIn("--offline", seen_cmds[1])
            mock_ingest.assert_not_called()

    def test_busy_lock_returns_busy_locked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))
            prod_db = Path(tmp) / "data" / "prod.db"
            with mock.patch("src.sync_atlas._acquire_sync_lock") as mock_lock:
                mock_lock.return_value.__enter__.return_value = False
                res = run_offpeak_atlas_pipeline(root, prod_db)
            self.assertEqual(res["status"], "BUSY_LOCKED")
            self.assertEqual(res["exitCode"], 0)
            self.assertFalse(res["changed"])

    def test_refresh_pbp_mode_runs_offline_pbp_and_degrades_nonblocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(Path(tmp))
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            prod_db.parent.mkdir(parents=True)
            prod_db.write_bytes(b"sqlite")
            dev_db.write_bytes(b"sqlite")
            events: list[str] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                if "--sync-cache-only" in cmd:
                    events.append("prefetch")
                    return 0, 'SYNC_RESULT {"status":"SYNCED","tables":"atlas"}\n', ""
                events.append("atlas")
                return 0, 'ATLAS_BUILD_RESULT {"status":"NO_CHANGE","changed":false}\n', ""

            # 1) Default refresh_pbp=False does NOT invoke run_all_pbp_refresh
            with (
                mock.patch("src.sync_pbp.run_all_pbp_refresh") as mock_pbp_off,
                mock.patch("src.sync_atlas.ingest_workspace") as mock_ing_off,
            ):
                res_off = run_offpeak_atlas_pipeline(
                    root, prod_db, mirror_db_path=dev_db, season=2026, runner=fake_runner
                )
            self.assertFalse(res_off["changed"])
            self.assertNotIn("pbpRefresh", res_off)
            mock_pbp_off.assert_not_called()
            mock_ing_off.assert_not_called()

            # 2) refresh_pbp=True with changed PBP triggers DB ingest even if atlas is NO_CHANGE
            events.clear()
            with (
                mock.patch(
                    "src.sync_pbp.run_all_pbp_refresh",
                    side_effect=lambda *_a, **kw: (
                        events.append(f"pbp:offline={kw.get('offline')}")
                        or {"status": "BUILT", "exitCode": 0, "changed": True, "built": ["elite"]}
                    ),
                ),
                mock.patch(
                    "src.sync_atlas.ingest_workspace",
                    side_effect=lambda _r, db_path: events.append(f"ingest:{db_path.name}"),
                ),
            ):
                res_on = run_offpeak_atlas_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    season=2026,
                    refresh_pbp=True,
                    runner=fake_runner,
                )
            self.assertEqual(res_on["exitCode"], 0)
            self.assertTrue(res_on["changed"])
            self.assertEqual(res_on["pbpRefresh"]["status"], "BUILT")
            self.assertEqual(
                events, ["prefetch", "atlas", "pbp:offline=True", "ingest:prod.db", "ingest:dev.db"]
            )

            # 3) PBP error degrades non-blocking without failing atlas pipeline
            with (
                mock.patch(
                    "src.sync_pbp.run_all_pbp_refresh",
                    return_value={"status": "PBP_FAILED", "exitCode": 2, "changed": False},
                ),
                mock.patch("src.sync_atlas.ingest_workspace") as mock_ing_err,
            ):
                res_err = run_offpeak_atlas_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    season=2026,
                    refresh_pbp=True,
                    runner=fake_runner,
                )
            self.assertEqual(res_err["exitCode"], 0)
            self.assertFalse(res_err["changed"])
            self.assertTrue(res_err["pbpRefresh"]["nonBlocking"])
            self.assertEqual(res_err["pbpRefresh"]["status"], "PBP_FAILED")
            mock_ing_err.assert_not_called()


if __name__ == "__main__":
    unittest.main()
