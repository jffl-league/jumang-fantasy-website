import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.deploy import edgeone, pack


def _seed_site(root: Path, week: int = 14) -> Path:
    site = root / "preview-fusion"
    (site / "assets").mkdir(parents=True)
    (site / "data").mkdir(parents=True)
    for rel in pack.FILES:
        if rel == "周报长图.png":
            (site / rel).write_bytes(b"\x89PNG\r\n\x1a\n")
        elif rel == "favicon.ico":
            (site / rel).write_bytes(b"\x00\x00\x01\x00\x01\x00")
        else:
            (site / rel).write_text("/* ok */\n", encoding="utf-8")
    (site / "assets" / "logo.png").write_bytes(b"png")
    (site / "data" / "league.json").write_text(json.dumps({"week": week}), encoding="utf-8")
    # Build-only scripts that must NOT be staged into EdgeOne upload dir
    (site / "build-long.cjs").write_text("// build script\n", encoding="utf-8")
    (site / "longreport.cjs").write_text("// template\n", encoding="utf-8")
    return site


def _last_sync_result(output: str) -> dict:
    for line in reversed(output.splitlines()):
        if line.startswith("SYNC_RESULT "):
            return json.loads(line[len("SYNC_RESULT ") :])
    raise AssertionError(f"Missing SYNC_RESULT line in output:\n{output}")


class TestEdgeOneDeploy(unittest.TestCase):
    def test_config_precedence_cli_over_env_over_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "league.json").write_text(
                json.dumps(
                    {
                        "deploy": {
                            "provider": "edgeone",
                            "projectName": "file-proj",
                            "domain": "example.cn",
                            "environment": "preview",
                            "area": "global",
                        }
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"EDGEONE_PROJECT_NAME": "env-proj", "EDGEONE_ENV": "production"},
                clear=False,
            ):
                cfg_env = edgeone.resolve_deploy_config(root)
                self.assertEqual(cfg_env["projectName"], "env-proj")
                self.assertEqual(cfg_env["environment"], "production")
                self.assertEqual(cfg_env["area"], "global")

                cfg_cli = edgeone.resolve_deploy_config(
                    root, project="cli-proj", environment="preview", area="china"
                )
                self.assertEqual(cfg_cli["projectName"], "cli-proj")
                self.assertEqual(cfg_cli["environment"], "preview")
                self.assertEqual(cfg_cli["area"], "chinese-mainland")

    def test_mask_command_and_stage_site_exclude_build_scripts(self) -> None:
        cmd = edgeone.build_deploy_command(
            Path("/tmp/stage"),
            "proj",
            "production",
            "chinese-mainland",
            "secret-tok-123",
            cli_bin="edgeone",
        )
        self.assertIn("--json", cmd)
        masked = edgeone.mask_command(cmd, "secret-tok-123")
        self.assertNotIn("secret-tok-123", " ".join(masked))
        t_idx = masked.index("-t")
        self.assertEqual(masked[t_idx + 1], "***")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_site(root)
            rel, missing, bad = pack.validate_site(site)
            self.assertEqual(missing, [])
            self.assertEqual(bad, [])
            stage = root / "stage"
            copied = pack.stage_site(site, stage, rel)
            self.assertGreater(copied, 0)
            self.assertTrue((stage / "index.html").is_file())
            self.assertTrue((stage / "favicon.ico").is_file())
            self.assertTrue((stage / "manifest.json").is_file())
            self.assertTrue((stage / "pwa.js").is_file())
            self.assertTrue((stage / "sw.js").is_file())
            self.assertTrue((stage / "data" / "league.json").is_file())
            self.assertTrue((stage / "assets" / "logo.png").is_file())
            self.assertTrue((stage / "周报长图.png").is_file())
            self.assertFalse((stage / "build-long.cjs").exists())
            self.assertFalse((stage / "longreport.cjs").exists())

    def test_deploy_missing_files_and_credential_risks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_site(root)
            (site / "index.html").unlink()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(root, dry_run=True)
            self.assertEqual(rc, 1)
            self.assertEqual(_last_sync_result(buf.getvalue())["status"], "MISSING_FILES")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_site(root)
            (site / "app.js").write_text("const tok = 'EDGEONE_API_TOKEN';\n", encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(root, dry_run=True)
            self.assertEqual(rc, 2)
            self.assertEqual(_last_sync_result(buf.getvalue())["status"], "CREDENTIAL_RISK")

    def test_deploy_dry_run_and_missing_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_site(root)
            called = False

            def _never_run(*_a, **_kw):
                nonlocal called
                called = True
                raise AssertionError("runner should not execute on dry-run")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(root, token="", dry_run=True, runner=_never_run)
            self.assertEqual(rc, 0)
            self.assertFalse(called)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "DRY_RUN")
            self.assertFalse(res["tokenPresent"])

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = edgeone.deploy_site(root, token="", dry_run=False, runner=_never_run)
            self.assertEqual(rc2, 3)
            self.assertEqual(_last_sync_result(buf2.getvalue())["status"], "TOKEN_MISSING")

    def test_deploy_runner_success_failure_and_redaction(self) -> None:
        secret = "tok-very-secret-xyz"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_site(root)
            captured_cmds: list[list[str]] = []

            def _ok_runner(cmd, **_kw):
                captured_cmds.append(cmd)
                stage_path = Path(cmd[cmd.index("deploy") + 1])
                self.assertTrue((stage_path / "index.html").is_file())
                self.assertFalse((stage_path / "build-long.cjs").exists())
                payload = json.dumps(
                    {
                        "status": "success",
                        "url": "https://preview-test.edgeone.dev",
                        "tokenLeak": secret,
                    }
                )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=f"Deployed with {secret} ok\n{payload}\n", stderr=""
                )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(root, token=secret, cli_bin="edgeone", runner=_ok_runner)
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertNotIn(secret, out)
            res = _last_sync_result(out)
            self.assertEqual(res["status"], "DEPLOYED")
            self.assertEqual(res["deployUrl"], "https://preview-test.edgeone.dev")
            self.assertEqual(len(captured_cmds), 1)

            def _fail_runner(cmd, **_kw):
                return subprocess.CompletedProcess(
                    cmd, 1, stdout="", stderr=f"auth failed for {secret}"
                )

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = edgeone.deploy_site(
                    root, token=secret, cli_bin="edgeone", runner=_fail_runner
                )
            self.assertEqual(rc2, 4)
            out2 = buf2.getvalue()
            self.assertNotIn(secret, out2)
            self.assertEqual(_last_sync_result(out2)["status"], "DEPLOY_FAILED")

    def test_deploy_zip_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_site(root, week=15)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(root, zip_only=True)
            self.assertEqual(rc, 0)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "PACKED")
            self.assertTrue((root / res["out"]).is_file())
            self.assertTrue(res["crc_ok"])

    def test_pack_supports_multi_league_subdirs_and_scans_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_site(root, week=15)
            rookie_dir = site / "data" / "rookie"
            rookie_dir.mkdir(parents=True)
            (site / "data" / "leagues.json").write_text('{"leagues":[]}\n', encoding="utf-8")
            (rookie_dir / "league.json").write_text('{"week": 15}\n', encoding="utf-8")
            (rookie_dir / "build-info.json").write_text('{"v": 1}\n', encoding="utf-8")
            (rookie_dir / "sync-status.json").write_text('{"status": "OK"}\n', encoding="utf-8")
            (rookie_dir / "周报长图.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            rel, missing, bad = pack.validate_site(site)
            self.assertEqual(missing, [])
            self.assertEqual(bad, [])
            for expected in (
                "data/leagues.json",
                "data/rookie/league.json",
                "data/rookie/build-info.json",
                "data/rookie/sync-status.json",
                "data/rookie/周报长图.png",
            ):
                self.assertIn(expected, rel)

            stage = root / "stage"
            pack.stage_site(site, stage, rel)
            self.assertTrue((stage / "data" / "rookie" / "周报长图.png").is_file())

            zip_res = pack.build_zip(site, root / "multi.zip", rel)
            self.assertTrue(zip_res["crc_ok"])
            self.assertIn("data/rookie/league.json", zip_res["names"])

            # Leak inside rookie subdir must be caught
            (rookie_dir / "league.json").write_text('{"leak": "ESPN_S2_VALUE"}\n', encoding="utf-8")
            _, _, bad_after = pack.validate_site(site)
            self.assertTrue(any("data/rookie/league.json:ESPN_S2" in item for item in bad_after))

    def test_deploy_retries_transient_522_and_does_not_retry_non_transient(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_site(root)
            calls_transient = 0

            def _flaky_runner(cmd, **_kw):
                nonlocal calls_transient
                calls_transient += 1
                if calls_transient == 1:
                    return subprocess.CompletedProcess(
                        cmd,
                        1,
                        stdout="check and set region failed: AxiosError: Request failed with status code 522\n",
                        stderr="",
                    )
                if calls_transient == 2:
                    return subprocess.CompletedProcess(
                        cmd,
                        1,
                        stdout="[callApi] DescribePagesCosTempToken failed: API request failed (522):\n",
                        stderr="",
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='{"status":"success","url":"https://preview-ok.edgeone.dev"}\n',
                    stderr="",
                )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = edgeone.deploy_site(
                    root,
                    token="tok",
                    cli_bin="edgeone",
                    runner=_flaky_runner,
                    max_retries=2,
                    retry_delay=0.0,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(calls_transient, 3)
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "DEPLOYED")
            self.assertEqual(res["attempts"], 3)

            calls_fatal = 0

            def _fatal_runner(cmd, **_kw):
                nonlocal calls_fatal
                calls_fatal += 1
                return subprocess.CompletedProcess(cmd, 1, stdout="Invalid token", stderr="")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = edgeone.deploy_site(
                    root,
                    token="tok",
                    cli_bin="edgeone",
                    runner=_fatal_runner,
                    max_retries=2,
                    retry_delay=0.0,
                )
            self.assertEqual(rc2, 4)
            self.assertEqual(calls_fatal, 1)

    def test_deploy_default_four_retries_and_timeout_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_site(root)
            calls = 0

            def _four_transient_then_ok(cmd, **kw):
                nonlocal calls
                calls += 1
                self.assertEqual(kw.get("timeout"), 180.0)
                if calls == 1:
                    return subprocess.CompletedProcess(
                        cmd, 1, stdout="", stderr="TypeError: fetch failed"
                    )
                if calls == 2:
                    return subprocess.CompletedProcess(
                        cmd,
                        1,
                        stdout="check and set region failed\nInvalid EDGEONE_PAGES_API_TOKEN",
                        stderr="",
                    )
                if calls == 3:
                    return subprocess.CompletedProcess(
                        cmd, 1, stdout="", stderr="Error: read ECONNRESET"
                    )
                if calls == 4:
                    raise subprocess.TimeoutExpired(cmd=cmd, timeout=180.0, stderr=b"hung")
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='{"status":"success","url":"https://retry4-ok.edgeone.dev"}\n',
                    stderr="",
                )

            buf = io.StringIO()
            with (
                mock.patch("src.deploy.edgeone.time.sleep") as mock_sleep,
                contextlib.redirect_stdout(buf),
            ):
                rc = edgeone.deploy_site(
                    root,
                    token="tok",
                    cli_bin="edgeone",
                    runner=_four_transient_then_ok,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(calls, 5)
            self.assertEqual(
                [c.args[0] for c in mock_sleep.call_args_list],
                [10.0, 20.0, 40.0, 60.0],
            )
            res = _last_sync_result(buf.getvalue())
            self.assertEqual(res["status"], "DEPLOYED")
            self.assertEqual(res["attempts"], 5)

            # Bare Invalid EDGEONE_PAGES_API_TOKEN performs at most 1 recheck retry
            auth_calls = 0

            def _bad_token_runner(cmd, **_kw):
                nonlocal auth_calls
                auth_calls += 1
                return subprocess.CompletedProcess(
                    cmd, 1, stdout="Invalid EDGEONE_PAGES_API_TOKEN", stderr=""
                )

            buf2 = io.StringIO()
            with (
                mock.patch("src.deploy.edgeone.time.sleep") as mock_sleep2,
                contextlib.redirect_stdout(buf2),
            ):
                rc2 = edgeone.deploy_site(
                    root,
                    token="tok",
                    cli_bin="edgeone",
                    runner=_bad_token_runner,
                )
            self.assertEqual(rc2, 4)
            self.assertEqual(auth_calls, 2)
            self.assertEqual([c.args[0] for c in mock_sleep2.call_args_list], [10.0])

            # Ambiguous Invalid EDGEONE_PAGES_API_TOKEN can recover on the single recheck
            recover_calls = 0

            def _recover_on_recheck_runner(cmd, **_kw):
                nonlocal recover_calls
                recover_calls += 1
                if recover_calls == 1:
                    return subprocess.CompletedProcess(
                        cmd, 1, stdout="Invalid EDGEONE_PAGES_API_TOKEN", stderr=""
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='{"status":"success","url":"https://recheck-ok.edgeone.dev"}\n',
                    stderr="",
                )

            buf3 = io.StringIO()
            with (
                mock.patch("src.deploy.edgeone.time.sleep") as mock_sleep3,
                contextlib.redirect_stdout(buf3),
            ):
                rc3 = edgeone.deploy_site(
                    root,
                    token="tok",
                    cli_bin="edgeone",
                    runner=_recover_on_recheck_runner,
                )
            self.assertEqual(rc3, 0)
            self.assertEqual(recover_calls, 2)
            self.assertEqual([c.args[0] for c in mock_sleep3.call_args_list], [10.0])


if __name__ == "__main__":
    unittest.main()
