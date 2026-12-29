import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from src import cli, sync
from src.common.summary import render_step_summary_markdown, write_summary_outputs


def _last_sync_result(output: str) -> dict:
    for line in reversed(output.splitlines()):
        if line.startswith("SYNC_RESULT "):
            return json.loads(line[len("SYNC_RESULT ") :])
    raise AssertionError(f"Missing SYNC_RESULT in:\n{output}")


def _make_args(root: Path, **overrides) -> argparse.Namespace:
    defaults = {
        "root": str(root),
        "season": 2026,
        "week": 14,
        "league_id": None,
        "checkpoint": None,
        "force": False,
        "dry_run": False,
        "skip_fetch": False,
        "skip_pbp": False,
        "skip_long": False,
        "pack": False,
        "deploy": False,
        "deploy_always": False,
        "project": None,
        "env": None,
        "area": None,
        "summary_json": None,
        "write_status": False,
        "json_only": True,
    }
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


class TestCliAndSync(unittest.TestCase):
    def test_cli_check_self_test_and_unknown_command(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["check", "--self-test", "--json-only"])
        self.assertEqual(rc, 0)
        self.assertIn("SELF_TEST_PASS", buf.getvalue())

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            bad_rc = cli.main(["nonexistent-cmd"])
        self.assertEqual(bad_rc, 2)
        self.assertIn("未知子命令", err.getvalue())

    def test_sync_short_circuits_outside_checkpoint_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls: list[list[str]] = []

            def _runner(cmd, _cwd):
                calls.append(cmd)
                return 0, 'SYNC_RESULT {"status": "SKIP_OUTSIDE_WINDOW", "exitCode": 0}\n', ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(_make_args(root, deploy=True), runner=_runner)
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][2:4], ["src.cli", "fetch"])
            self.assertEqual(_last_sync_result(buf.getvalue())["status"], "SKIP_OUTSIDE_WINDOW")

    def test_sync_no_change_skips_deploy_unless_deploy_always(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "espn_raw").mkdir()
            (root / "espn_raw" / "espn_2026_w14.json").write_text("{}", encoding="utf-8")

            def _no_change_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                    if sub in ("build", "pbp"):
                        return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(_make_args(root, deploy=True), runner=_no_change_runner)
            self.assertEqual(rc, 0)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "NO_CHANGE")
            self.assertFalse(res["deployed"])
            self.assertEqual(res["steps"]["deploy"]["status"], "SKIPPED_NO_CHANGE")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = sync.run_sync(
                    _make_args(root, deploy=True, deploy_always=True),
                    runner=_no_change_runner,
                )
            self.assertEqual(rc2, 0)
            res2 = _last_sync_result(buf2.getvalue())
            self.assertEqual(res2["status"], "SYNCED")
            self.assertTrue(res2["deployed"])

    def test_sync_long_built_triggers_deploy_even_if_data_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ran: list[str] = []

            def _long_built_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    ran.append(sub)
                    if sub in ("build", "pbp"):
                        return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                else:
                    ran.append("long")
                    return 0, "BUILT v=1 2040x30218 4123456 bytes\n", ""
                raise AssertionError(f"unexpected cmd {cmd}")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(root, skip_fetch=True, deploy=True),
                    runner=_long_built_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(ran, ["build", "pbp", "long", "deploy"])
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertTrue(res["changed"])
            self.assertTrue(res["deployed"])

    def test_sync_full_pipeline_when_built_and_stops_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ran: list[str] = []

            def _built_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    ran.append(sub)
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "D"}\n', ""
                    if sub == "build":
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "pbp":
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                else:
                    ran.append("long")
                    return 0, "BUILT\n", ""
                raise AssertionError(f"unexpected cmd {cmd}")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(_make_args(root, deploy=True), runner=_built_runner)
            self.assertEqual(rc, 0)
            self.assertEqual(ran, ["fetch", "build", "pbp", "long", "deploy"])
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertTrue(res["changed"])
            self.assertTrue(res["deployed"])

            # Failure in build aborts pipeline before pbp/long/deploy
            ran_fail: list[str] = []

            def _fail_build_runner(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else "long"
                ran_fail.append(sub)
                if sub == "build":
                    return 2, 'SYNC_RESULT {"status": "INCONSISTENT", "exitCode": 2}\n', ""
                return 0, 'SYNC_RESULT {"status": "FETCHED"}\n', ""

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = sync.run_sync(_make_args(root, deploy=True), runner=_fail_build_runner)
            self.assertEqual(rc2, 2)
            self.assertEqual(ran_fail, ["fetch", "build"])
            self.assertEqual(_last_sync_result(buf2.getvalue())["status"], "BUILD_FAILED")

    def test_summary_markdown_and_cli_summary_json_written_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary_json = root / "logs" / "sync-summary.json"
            step_md = root / "step_summary.md"

            def _fail_fetch(_cmd, _cwd):
                return (
                    4,
                    'SYNC_RESULT {"status": "AUTH_FAILED", "detail": "Cookie expired", "exitCode": 4}\n',
                    "",
                )

            buf = io.StringIO()
            args = _make_args(root, summary_json=str(summary_json))
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(args, runner=_fail_fetch)
            self.assertEqual(rc, 4)
            self.assertTrue(summary_json.is_file())
            saved = json.loads(summary_json.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "FETCH_FAILED")
            self.assertIn("durationSec", saved["steps"]["fetch"])

            md = render_step_summary_markdown(
                saved, event_name="schedule", run_url="https://example.com/run/1"
            )
            self.assertIn("❌", md)
            self.assertIn("FETCH_FAILED", md)
            self.assertIn("Cookie expired", md)

            write_summary_outputs(saved, step_summary_path=step_md, event_name="workflow_dispatch")
            md_written = step_md.read_text(encoding="utf-8")
            self.assertIn("workflow_dispatch", md_written)
            self.assertIn("调度漂移=", md_written)
            self.assertTrue((root / "logs" / "sync-history.jsonl").is_file())
            self.assertFalse((root / "preview-fusion" / "data" / "sync-status.json").exists())

            # With --write-status, SKIP_OUTSIDE_WINDOW skips status file, while BUILT updates it
            status_path = root / "preview-fusion" / "data" / "sync-status.json"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_skip = sync.run_sync(
                    _make_args(root, write_status=True),
                    runner=lambda _c, _d: (
                        0,
                        'SYNC_RESULT {"status": "SKIP_OUTSIDE_WINDOW", "exitCode": 0}\n',
                        "",
                    ),
                )
            self.assertEqual(rc_skip, 0)
            self.assertFalse(status_path.exists())

            with contextlib.redirect_stdout(io.StringIO()):
                rc_built = sync.run_sync(
                    _make_args(
                        root, skip_fetch=True, skip_pbp=True, skip_long=True, write_status=True
                    ),
                    runner=lambda _c, _d: (
                        0,
                        'SYNC_RESULT {"status": "BUILT", "exitCode": 0}\n',
                        "",
                    ),
                )
            self.assertEqual(rc_built, 0)
            self.assertTrue(status_path.is_file())

    def test_sync_dry_run_forwards_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "espn_raw").mkdir()
            (root / "espn_raw" / "espn_2026_w14.json").write_text("{}", encoding="utf-8")
            seen_cmds: list[list[str]] = []

            def _dry_runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    return 0, 'SYNC_RESULT {"status": "DRY_RUN", "exitCode": 0}\n', ""
                return 0, "DRY_RUN\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(root, dry_run=True, deploy=True, skip_fetch=True),
                    runner=_dry_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(_last_sync_result(buf.getvalue())["status"], "DRY_RUN")
            self.assertTrue(all("--dry-run" in c for c in seen_cmds))

    def test_sync_allow_delayed_only_forwarded_to_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "D"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            args = _make_args(root)
            args.allow_delayed = True
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(args, runner=_runner)
            self.assertEqual(rc, 0)
            fetch_cmd = seen_cmds[0]
            self.assertIn("fetch", fetch_cmd)
            self.assertIn("--allow-delayed", fetch_cmd)
            for other_cmd in seen_cmds[1:]:
                self.assertNotIn("--allow-delayed", other_cmd)
                self.assertNotIn("--force", other_cmd)

    @staticmethod
    def _seed_two_league_workspace(root: Path, *, rookie_enabled: bool = True) -> None:
        cfg_dir = root / "config"
        (cfg_dir / "rules").mkdir(parents=True, exist_ok=True)
        (cfg_dir / "leagues").mkdir(parents=True, exist_ok=True)
        (cfg_dir / "rules" / "common.json").write_text(
            json.dumps({"provider": "espn", "defaultSeason": 2026, "defaultWeek": 14}),
            encoding="utf-8",
        )
        (cfg_dir / "league.json").write_text(
            json.dumps({"defaultLeague": "elite", "leagues": ["elite", "rookie"]}),
            encoding="utf-8",
        )
        (cfg_dir / "leagues" / "elite.json").write_text(
            json.dumps({"slug": "elite", "defaultLeagueId": 1669256142, "syncEnabled": True}),
            encoding="utf-8",
        )
        (cfg_dir / "leagues" / "rookie.json").write_text(
            json.dumps(
                {"slug": "rookie", "defaultLeagueId": 474092901, "syncEnabled": rookie_enabled}
            ),
            encoding="utf-8",
        )
        for rel_dir, lid in (
            ("preview-fusion/data", 1669256142),
            ("preview-fusion/data/rookie", 474092901),
        ):
            d = root / rel_dir
            d.mkdir(parents=True, exist_ok=True)
            (d / "league.json").write_text(
                json.dumps({"leagueId": lid, "season": 2026, "week": 14}),
                encoding="utf-8",
            )

    def test_sync_all_leagues_runs_enabled_and_deploys_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                    if sub in ("build", "pbp"):
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                return 0, "BUILT\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(root, all_leagues=True, deploy=True),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertEqual(res["mode"], "all-leagues")
            self.assertTrue(res["deployed"])
            self.assertEqual(set(res["leagues"].keys()), {"elite", "rookie"})
            self.assertEqual(res["leagues"]["elite"]["status"], "SYNCED")
            self.assertEqual(res["leagues"]["rookie"]["status"], "SYNCED")
            deploy_cmds = [
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "deploy"
            ]
            self.assertEqual(len(deploy_cmds), 1)
            self.assertTrue((root / "preview-fusion" / "data" / "leagues.json").is_file())

    def test_sync_all_leagues_skips_disabled_and_isolates_partial_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=False)

            buf_disabled = io.StringIO()
            with contextlib.redirect_stdout(buf_disabled):
                rc_dis = sync.run_sync(
                    _make_args(
                        root, all_leagues=True, skip_fetch=True, skip_pbp=True, skip_long=True
                    ),
                    runner=lambda _c, _d: (0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""),
                )
            self.assertEqual(rc_dis, 0)
            res_dis = _last_sync_result(buf_disabled.getvalue())
            self.assertEqual(res_dis["leagues"]["rookie"]["status"], "SKIPPED_DISABLED")

            # Now enable rookie, fail rookie auth while elite builds & deploys once
            self._seed_two_league_workspace(root, rookie_enabled=True)
            deploy_count = 0

            def _partial_runner(cmd, _cwd):
                nonlocal deploy_count
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        if "rookie" in cmd:
                            return (
                                4,
                                'SYNC_RESULT {"status": "AUTH_FAILED", "detail": "Cookie expired", "exitCode": 4}\n',
                                "",
                            )
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                    if sub == "build":
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "deploy":
                        deploy_count += 1
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf_part = io.StringIO()
            with contextlib.redirect_stdout(buf_part):
                rc_part = sync.run_sync(
                    _make_args(root, all_leagues=True, deploy=True, skip_pbp=True, skip_long=True),
                    runner=_partial_runner,
                )
            self.assertEqual(rc_part, 4)
            res_part = _last_sync_result(buf_part.getvalue())
            self.assertEqual(res_part["status"], "PARTIAL_FAILED")
            self.assertEqual(deploy_count, 1)
            self.assertTrue(res_part["deployed"])
            self.assertEqual(res_part["leagues"]["elite"]["status"], "SYNCED")
            self.assertEqual(res_part["leagues"]["rookie"]["status"], "FETCH_FAILED")

            md = render_step_summary_markdown(res_part)
            self.assertIn("| `elite` |", md)
            self.assertIn("| `rookie` |", md)
            self.assertIn("PARTIAL_FAILED", md)

            # Mutually exclusive flags check
            buf_err = io.StringIO()
            with contextlib.redirect_stdout(buf_err):
                rc_err = sync.run_sync(
                    _make_args(root, all_leagues=True, league="elite"),
                    runner=_partial_runner,
                )
            self.assertEqual(rc_err, 2)
            self.assertEqual(_last_sync_result(buf_err.getvalue())["status"], "INVALID_CONFIG")

    def test_sync_skips_long_when_pbp_skip_no_games_and_missing_or_stale_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            ran_cmds: list[list[str]] = []

            def _skip_pbp_runner(cmd, _cwd):
                ran_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "pbp":
                        return 0, 'SYNC_RESULT {"status": "SKIP_NO_GAMES", "week": 15}\n', ""
                    return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                raise AssertionError(f"build-long should have been skipped: {cmd}")

            # 1) Rookie has no pbp-snapshot.json -> SKIPPED_NO_PBP
            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc1 = sync.run_sync(
                    _make_args(root, league="rookie", week=15, skip_fetch=True),
                    runner=_skip_pbp_runner,
                )
            self.assertEqual(rc1, 0)
            res1 = _last_sync_result(buf1.getvalue())
            self.assertEqual(res1["steps"]["long"]["status"], "SKIPPED_NO_PBP")

            # 2) Rookie has prior-week W14 pbp snapshot when target is W15 -> SKIPPED_STALE_PBP
            rk_dir = root / "preview-fusion" / "data" / "rookie"
            (rk_dir / "pbp-snapshot.json").write_text('{"week": 14}', encoding="utf-8")
            (rk_dir / "pbp-manifest.json").write_text('{"week": 14}', encoding="utf-8")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = sync.run_sync(
                    _make_args(root, league="rookie", week=15, skip_fetch=True),
                    runner=_skip_pbp_runner,
                )
            self.assertEqual(rc2, 0)
            res2 = _last_sync_result(buf2.getvalue())
            self.assertEqual(res2["steps"]["long"]["status"], "SKIPPED_STALE_PBP")

    def test_sync_all_leagues_runs_atlas_without_force_and_triggers_deploy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            atlas_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "atlas":
                        atlas_cmds.append(cmd)
                        return (
                            0,
                            '{"status": "BUILT", "changed": true, "totalPlayers": 858, "weeksReg": [1, 15], "degradedFeatures": []}\n',
                            "",
                        )
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        force=True,
                        deploy=True,
                        skip_fetch=True,
                        skip_pbp=True,
                        skip_long=True,
                    ),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(atlas_cmds), 1)
            self.assertIn("build", atlas_cmds[0])
            self.assertNotIn("--force", atlas_cmds[0])
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertTrue(res["changed"])
            self.assertTrue(res["deployed"])
            self.assertEqual(res["steps"]["atlas"]["status"], "BUILT")
            self.assertEqual(res["steps"]["atlas"]["totalPlayers"], 858)

            md = render_step_summary_markdown(res)
            self.assertIn("| `atlas` |", md)
            self.assertIn("858人", md)
            self.assertIn("W1–W15", md)

    def test_sync_all_leagues_atlas_failure_is_non_blocking_and_skip_atlas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            deploy_count = 0

            def _warn_runner(cmd, _cwd):
                nonlocal deploy_count
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "atlas":
                        return 1, '{"status": "ATLAS_FAILED", "detail": "upstream 502"}\n', ""
                    if sub == "build":
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "deploy":
                        deploy_count += 1
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        deploy=True,
                        skip_fetch=True,
                        skip_pbp=True,
                        skip_long=True,
                    ),
                    runner=_warn_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(deploy_count, 1)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertTrue(res["deployed"])
            self.assertEqual(res["steps"]["atlas"]["status"], "ATLAS_WARN")
            self.assertTrue(res["steps"]["atlas"]["nonBlocking"])

            # --skip-atlas omits the atlas step completely
            buf_skip = io.StringIO()
            with contextlib.redirect_stdout(buf_skip):
                rc_skip = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        skip_atlas=True,
                        skip_fetch=True,
                        skip_pbp=True,
                        skip_long=True,
                    ),
                    runner=_warn_runner,
                )
            self.assertEqual(rc_skip, 0)
            self.assertNotIn("atlas", _last_sync_result(buf_skip.getvalue())["steps"])

    def test_sync_long_non_guard_failure_degrades_to_warn_and_guard_still_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            ran_cmds: list[str] = []

            def _sigabrt_long_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    ran_cmds.append(sub)
                    if sub in ("build", "pbp"):
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    if sub == "atlas":
                        return 0, '{"status": "NO_CHANGE", "changed": false}\n', ""
                    if sub == "deploy":
                        return 0, 'SYNC_RESULT {"status": "DEPLOYED"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                ran_cmds.append("long")
                return -6, "", "Fatal error: SIGABRT in libvips\n"

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        deploy=True,
                        skip_fetch=True,
                    ),
                    runner=_sigabrt_long_runner,
                )
            self.assertEqual(rc, 0)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "SYNCED")
            self.assertTrue(res["changed"])
            self.assertTrue(res["deployed"])
            self.assertIn("atlas", ran_cmds)
            self.assertIn("deploy", ran_cmds)
            for slug in ("elite", "rookie"):
                long_step = res["leagues"][slug]["steps"]["long"]
                self.assertEqual(long_step["status"], "LONG_WARN")
                self.assertTrue(long_step["nonBlocking"])
                self.assertEqual(long_step["exitCode"], -6)

            def _guard_fail_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub in ("build", "pbp"):
                        return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 1, "", "BUILD_FAIL 事件质量守卫：1 项不合格，阻断构建与部署\n"

            buf_guard = io.StringIO()
            with contextlib.redirect_stdout(buf_guard):
                rc_guard = sync.run_sync(
                    _make_args(root, league="elite", skip_fetch=True),
                    runner=_guard_fail_runner,
                )
            self.assertEqual(rc_guard, 1)
            res_guard = _last_sync_result(buf_guard.getvalue())
            self.assertEqual(res_guard["status"], "LONG_FAILED")
            self.assertEqual(res_guard["steps"]["long"]["exitCode"], 1)

    def test_clean_subprocess_env_strips_pm2_ipc_vars(self) -> None:
        import os
        import sys
        from unittest import mock

        from src.common.config import clean_subprocess_env

        cleaned = clean_subprocess_env(
            {
                "PATH": "/usr/bin",
                "NODE_CHANNEL_FD": "3",
                "NODE_CHANNEL_SERIALIZATION_MODE": "json",
                "KEEP_ME": "yes",
            }
        )
        self.assertNotIn("NODE_CHANNEL_FD", cleaned)
        self.assertNotIn("NODE_CHANNEL_SERIALIZATION_MODE", cleaned)
        self.assertEqual(cleaned["PATH"], "/usr/bin")
        self.assertEqual(cleaned["KEEP_ME"], "yes")

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(
                os.environ,
                {
                    "NODE_CHANNEL_FD": "3",
                    "NODE_CHANNEL_SERIALIZATION_MODE": "json",
                    "JFFL_TEST_KEEP": "1",
                },
                clear=False,
            ),
        ):
            rc, out, err = sync.default_step_runner(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json, os; print(json.dumps({"
                        "'fd': 'NODE_CHANNEL_FD' in os.environ, "
                        "'mode': 'NODE_CHANNEL_SERIALIZATION_MODE' in os.environ, "
                        "'keep': os.environ.get('JFFL_TEST_KEEP')}))"
                    ),
                ],
                Path(tmp),
            )
            self.assertEqual(rc, 0, msg=err)
            payload = json.loads(out.strip())
            self.assertEqual(payload, {"fd": False, "mode": False, "keep": "1"})

    def test_sync_all_leagues_prefetches_shared_nflverse_once_and_uses_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            prefetch_cmds: list[list[str]] = []
            pbp_cmds: list[list[str]] = []
            atlas_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "pbp" and "--sync-cache-only" in cmd:
                        prefetch_cmds.append(cmd)
                        return (
                            0,
                            'SYNC_RESULT {"status": "CACHED", "tables": "atlas", "downloaded": [], "cached": ["pbp", "games", "players"]}\n',
                            "",
                        )
                    if sub == "pbp":
                        pbp_cmds.append(cmd)
                        return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                    if sub == "atlas":
                        atlas_cmds.append(cmd)
                        return 0, '{"status": "NO_CHANGE", "changed": false}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(root, all_leagues=True, force=True, skip_fetch=True, skip_long=True),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(prefetch_cmds), 1)
            self.assertIn("atlas", prefetch_cmds[0])
            self.assertNotIn("--force", prefetch_cmds[0])
            self.assertEqual(len(pbp_cmds), 2)
            self.assertTrue(all("--offline" in c for c in pbp_cmds))
            self.assertEqual(len(atlas_cmds), 1)
            self.assertIn("--offline", atlas_cmds[0])
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["steps"]["nflverse"]["status"], "CACHED")
            md = render_step_summary_markdown(res)
            self.assertIn("| `nflverse` |", md)

            # --skip-atlas prefetches core tables only
            prefetch_cmds.clear()
            pbp_cmds.clear()
            atlas_cmds.clear()
            buf_core = io.StringIO()
            with contextlib.redirect_stdout(buf_core):
                rc_core = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        skip_fetch=True,
                        skip_long=True,
                        skip_atlas=True,
                    ),
                    runner=_runner,
                )
            self.assertEqual(rc_core, 0)
            self.assertEqual(len(prefetch_cmds), 1)
            self.assertIn("core", prefetch_cmds[0])
            self.assertTrue(all("--offline" in c for c in pbp_cmds))
            self.assertEqual(atlas_cmds, [])

    def test_sync_all_leagues_skips_prefetch_outside_window_and_falls_back_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            prefetch_calls = 0

            def _outside_runner(cmd, _cwd):
                nonlocal prefetch_calls
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "pbp" and "--sync-cache-only" in cmd:
                        prefetch_calls += 1
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "SKIP_OUTSIDE_WINDOW"}\n', ""
                return 0, "", ""

            buf_out = io.StringIO()
            with contextlib.redirect_stdout(buf_out):
                rc_out = sync.run_sync(
                    _make_args(root, all_leagues=True),
                    runner=_outside_runner,
                )
            self.assertEqual(rc_out, 0)
            self.assertEqual(prefetch_calls, 0)
            self.assertNotIn("nflverse", _last_sync_result(buf_out.getvalue())["steps"])

            # Prefetch failure falls back gracefully to non-offline downstream pbp/atlas
            pbp_cmds: list[list[str]] = []
            atlas_cmds: list[list[str]] = []

            def _fail_prefetch_runner(cmd, _cwd):
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "pbp" and "--sync-cache-only" in cmd:
                        return 4, 'SYNC_RESULT {"status": "NETWORK_ERROR", "exitCode": 4}\n', ""
                    if sub == "pbp":
                        pbp_cmds.append(cmd)
                        return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                    if sub == "atlas":
                        atlas_cmds.append(cmd)
                        return 0, '{"status": "NO_CHANGE", "changed": false}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf_fb = io.StringIO()
            with contextlib.redirect_stdout(buf_fb):
                rc_fb = sync.run_sync(
                    _make_args(root, all_leagues=True, skip_fetch=True, skip_long=True),
                    runner=_fail_prefetch_runner,
                )
            self.assertEqual(rc_fb, 0)
            self.assertEqual(len(pbp_cmds), 2)
            self.assertTrue(all("--offline" not in c for c in pbp_cmds))
            self.assertEqual(len(atlas_cmds), 1)
            self.assertNotIn("--offline", atlas_cmds[0])
            res_fb = _last_sync_result(buf_fb.getvalue())
            self.assertEqual(res_fb["steps"]["nflverse"]["status"], "NETWORK_ERROR")
            self.assertTrue(res_fb["steps"]["nflverse"]["nonBlocking"])

    def test_sync_ignore_window_only_skips_fetch_window_and_preserves_downstream_caches(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "D"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(
                    _make_args(root, ignore_window=True, force=False),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            fetch_cmd = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "fetch"
            )
            pbp_cmd = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "pbp"
            )
            long_cmd = next(c for c in seen_cmds if "src.cli" not in c)
            self.assertIn("--force", fetch_cmd)
            self.assertNotIn("--force", pbp_cmd)
            self.assertNotIn("--force", long_cmd)

            seen_cmds.clear()
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = sync.run_sync(
                    _make_args(root, force=True),
                    runner=_runner,
                )
            self.assertEqual(rc2, 0)
            fetch_cmd2 = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "fetch"
            )
            pbp_cmd2 = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "pbp"
            )
            long_cmd2 = next(c for c in seen_cmds if "src.cli" not in c)
            self.assertIn("--force", fetch_cmd2)
            self.assertIn("--force", pbp_cmd2)
            self.assertIn("--force", long_cmd2)

    def test_sync_all_leagues_shares_public_file_and_cleans_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            shared_paths: list[str] = []

            def _runner(cmd, _cwd):
                if "src.cli" in cmd and cmd[cmd.index("src.cli") + 1] == "fetch":
                    idx = cmd.index("--shared-public-file")
                    shared_paths.append(cmd[idx + 1])
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""

            with contextlib.redirect_stdout(io.StringIO()):
                rc = sync.run_sync(
                    _make_args(
                        root, all_leagues=True, skip_pbp=True, skip_long=True, skip_atlas=True
                    ),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(shared_paths), 2)
            self.assertEqual(shared_paths[0], shared_paths[1])
            self.assertFalse(Path(shared_paths[0]).exists())

    def test_sync_forwards_explicit_checkpoint_to_fetch_and_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(list(cmd))
                if "src.cli" in cmd and cmd[cmd.index("src.cli") + 1] == "fetch":
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "F"}\n', ""
                return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""

            with contextlib.redirect_stdout(io.StringIO()):
                rc = sync.run_sync(
                    _make_args(
                        root,
                        checkpoint="F",
                        ignore_window=True,
                        skip_pbp=True,
                        skip_long=True,
                    ),
                    runner=_runner,
                )
            self.assertEqual(rc, 0)
            fetch_cmd = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "fetch"
            )
            build_cmd = next(
                c for c in seen_cmds if "src.cli" in c and c[c.index("src.cli") + 1] == "build"
            )
            self.assertEqual(fetch_cmd[fetch_cmd.index("--checkpoint") + 1], "F")
            self.assertEqual(build_cmd[build_cmd.index("--checkpoint") + 1], "F")

    def test_default_step_runner_emits_alive_heartbeat_to_stderr_only(self) -> None:
        import os
        import sys
        from unittest import mock

        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            mock.patch.dict(
                os.environ,
                {"JFFL_STREAM_PROGRESS": "1", "JFFL_HEARTBEAT_SEC": "0.05"},
                clear=False,
            ),
            contextlib.redirect_stdout(out_buf),
            contextlib.redirect_stderr(err_buf),
        ):
            rc, out, _err = sync.default_step_runner(
                [sys.executable, "-c", "import time; time.sleep(0.18); print('SYNC_RESULT {}')"],
                Path.cwd(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "SYNC_RESULT {}")
        self.assertEqual(out_buf.getvalue(), "")
        self.assertIn("[ALIVE ", err_buf.getvalue())
        self.assertIn("仍在运行中", err_buf.getvalue())

    def test_sync_all_leagues_ingests_per_league_before_next_league_starts(self) -> None:
        from src.db.store import JfflStore

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_two_league_workspace(root, rookie_enabled=True)
            prod_db = root / "data" / "prod.db"
            dev_db = root / "data" / "dev.db"
            # Write valid minimal league.json files for both leagues
            elite_dir = root / "preview-fusion" / "data"
            rookie_dir = root / "preview-fusion" / "data" / "rookie"
            elite_dir.mkdir(parents=True, exist_ok=True)
            rookie_dir.mkdir(parents=True, exist_ok=True)
            (elite_dir / "league.json").write_text(
                json.dumps({"season": 2026, "week": 16, "leagueId": 1}),
                encoding="utf-8",
            )
            (rookie_dir / "league.json").write_text(
                json.dumps({"season": 2026, "week": 16, "leagueId": 2}),
                encoding="utf-8",
            )
            elite_in_db_when_rookie_started: list[bool] = []

            def _runner(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else ""
                league = cmd[cmd.index("--league") + 1] if "--league" in cmd else ""
                if sub == "fetch" and league == "rookie":
                    if prod_db.is_file():
                        with JfflStore(prod_db) as store:
                            elite_in_db_when_rookie_started.append(
                                store.get_document("elite", "league") is not None
                            )
                    else:
                        elite_in_db_when_rookie_started.append(False)
                    return 6, 'SYNC_RESULT {"status": "NETWORK_ERROR"}\n', ""
                if sub == "fetch":
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "F"}\n', ""
                if sub == "build":
                    return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""

            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc = sync.run_sync(
                    _make_args(
                        root,
                        all_leagues=True,
                        skip_pbp=True,
                        skip_long=True,
                        skip_atlas=True,
                        ingest_db=[str(prod_db), str(dev_db)],
                    ),
                    runner=_runner,
                )
            # Rookie failed -> PARTIAL_FAILED, but elite MUST already be in prod.db & dev.db
            self.assertEqual(rc, 6)
            self.assertEqual(elite_in_db_when_rookie_started, [True])
            res = _last_sync_result(out_buf.getvalue())
            self.assertEqual(res["status"], "PARTIAL_FAILED")
            self.assertEqual(res["leagues"]["elite"]["steps"]["ingest"]["status"], "INGESTED")
            for db_path in (prod_db, dev_db):
                with JfflStore(db_path) as store:
                    self.assertIsNotNone(store.get_document("elite", "league"))
                    self.assertIsNone(store.get_document("rookie", "league"))

    def test_single_sync_ingest_db_skips_when_no_change_and_db_exists(self) -> None:
        from src.db.store import JfflStore

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "league.json").write_text(
                json.dumps({"season": 2026, "week": 16, "leagueId": 1}),
                encoding="utf-8",
            )
            db_path = root / "data" / "single.db"

            def _runner_built(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else ""
                if sub == "fetch":
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "F"}\n', ""
                if sub == "build":
                    return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""

            out1 = io.StringIO()
            with contextlib.redirect_stdout(out1):
                rc1 = sync.run_sync(
                    _make_args(root, skip_pbp=True, skip_long=True, ingest_db=[str(db_path)]),
                    runner=_runner_built,
                )
            self.assertEqual(rc1, 0)
            self.assertEqual(
                _last_sync_result(out1.getvalue())["steps"]["ingest"]["status"], "INGESTED"
            )
            with JfflStore(db_path) as store:
                self.assertIsNotNone(store.get_document("elite", "league"))

            def _runner_noop(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else ""
                if sub == "fetch":
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "F"}\n', ""
                return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""

            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                rc2 = sync.run_sync(
                    _make_args(root, skip_pbp=True, skip_long=True, ingest_db=[str(db_path)]),
                    runner=_runner_noop,
                )
            self.assertEqual(rc2, 0)
            self.assertEqual(
                _last_sync_result(out2.getvalue())["steps"]["ingest"]["status"], "NO_CHANGE"
            )


if __name__ == "__main__":
    unittest.main()
