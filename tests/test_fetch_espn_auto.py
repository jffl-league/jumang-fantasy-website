import hashlib
import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from src.common.config import REPO_ROOT, load_dotenv_if_present
from src.common.constants import BJT
from src.common.protocol import redact
from src.espn import archive as espn_archive
from src.espn import cli as espn_cli
from src.espn.checkpoints import find_checkpoint, latest_past_checkpoint, next_checkpoint
from src.espn.credentials import cookie_problem, read_cookies


class TestCheckpointWindow(unittest.TestCase):
    def test_inside_checkpoint_windows_and_boundaries(self) -> None:
        # 2026-12-10 is Thursday -> Checkpoint A at 18:00 BJT
        thu_exact = datetime(2026, 12, 10, 18, 0, tzinfo=BJT)
        cp = find_checkpoint(thu_exact)
        self.assertIsNotNone(cp)
        assert cp is not None
        self.assertEqual(cp[0], "A")

        # 15 minutes before A is still inside window
        thu_before = thu_exact - timedelta(minutes=15)
        self.assertEqual(find_checkpoint(thu_before)[0], "A")  # type: ignore[index]

        # 16 minutes before A is outside window
        self.assertIsNone(find_checkpoint(thu_exact - timedelta(minutes=16)))

        # 2026-12-11 is Friday -> Checkpoint B at 12:55 BJT (+180m inclusive)
        fri_end = datetime(2026, 12, 11, 12, 55, tzinfo=BJT) + timedelta(minutes=180)
        cp_b = find_checkpoint(fri_end)
        self.assertIsNotNone(cp_b)
        assert cp_b is not None
        self.assertEqual(cp_b[0], "B")

    def test_outside_window_and_next_checkpoint(self) -> None:
        # Wednesday 09:00 BJT is outside all checkpoints; next is A (Thursday 18:00)
        wed_morning = datetime(2026, 12, 9, 9, 0, tzinfo=BJT)
        self.assertIsNone(find_checkpoint(wed_morning))
        nxt = next_checkpoint(wed_morning)
        self.assertIsNotNone(nxt)
        assert nxt is not None
        self.assertEqual(nxt[0], "A")

    def test_latest_past_checkpoint_and_allow_delayed_cli(self) -> None:
        # Monday 22:56 BJT (late after D 13:30) -> D
        mon_late = datetime(2026, 12, 14, 22, 56, tzinfo=BJT)
        cp_mon = latest_past_checkpoint(mon_late)
        self.assertIsNotNone(cp_mon)
        assert cp_mon is not None
        self.assertEqual(cp_mon[0], "D")

        # Tuesday 05:21 BJT (before E 12:30) -> D
        tue_early = datetime(2026, 12, 15, 5, 21, tzinfo=BJT)
        cp_tue = latest_past_checkpoint(tue_early)
        self.assertIsNotNone(cp_tue)
        assert cp_tue is not None
        self.assertEqual(cp_tue[0], "D")

        # Wednesday 09:00 BJT -> F (Tuesday 20:00)
        wed_morning = datetime(2026, 12, 9, 9, 0, tzinfo=BJT)
        cp_wed = latest_past_checkpoint(wed_morning)
        self.assertIsNotNone(cp_wed)
        assert cp_wed is not None
        self.assertEqual(cp_wed[0], "F")

        class _FakeDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return mon_late if tz is None else mon_late.astimezone(tz)

        with (
            mock.patch.object(espn_cli, "datetime", _FakeDateTime),
            mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, ["LAR @ SF"])),
        ):
            buf_skip = io.StringIO()
            with mock.patch("sys.stdout", buf_skip):
                rc_skip = espn_cli.main(["--root", str(REPO_ROOT), "--dry-run", "--json-only"])
            self.assertEqual(rc_skip, 0)
            res_skip = json.loads(
                next(
                    line.removeprefix("SYNC_RESULT ")
                    for line in buf_skip.getvalue().splitlines()
                    if line.startswith("SYNC_RESULT ")
                )
            )
            self.assertEqual(res_skip["status"], "SKIP_OUTSIDE_WINDOW")

            buf_delayed = io.StringIO()
            with mock.patch("sys.stdout", buf_delayed):
                rc_delayed = espn_cli.main(
                    ["--root", str(REPO_ROOT), "--dry-run", "--allow-delayed", "--json-only"]
                )
            self.assertEqual(rc_delayed, 0)
            res_delayed = json.loads(
                next(
                    line.removeprefix("SYNC_RESULT ")
                    for line in buf_delayed.getvalue().splitlines()
                    if line.startswith("SYNC_RESULT ")
                )
            )
            self.assertEqual(res_delayed["status"], "DRY_RUN_OK")
            self.assertEqual(res_delayed["checkpoint"], "D")
            self.assertTrue(res_delayed["delayed"])


class TestCredentialsAndDotenv(unittest.TestCase):
    def test_load_dotenv_missing_returns_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"JFFL_ENV_DIR": ""}, clear=False):
                self.assertFalse(load_dotenv_if_present(Path(tmp)))

    def test_load_dotenv_parses_and_preserves_env_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "\n".join(
                    [
                        "# comment line",
                        "",
                        "ESPN_SWID='%7BFROM-DOTENV%7D'",
                        'export ESPN_S2="from-dotenv-s2"',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"ESPN_SWID": "%7BFROM-OS%7D", "JFFL_ENV_DIR": ""}, clear=True
            ):
                loaded = load_dotenv_if_present(root)
                self.assertTrue(loaded)
                # Pre-existing OS env must win over .env
                self.assertEqual(os.environ["ESPN_SWID"], "%7BFROM-OS%7D")
                # Missing key falls back to .env
                self.assertEqual(os.environ["ESPN_S2"], "from-dotenv-s2")
                swid, s2 = read_cookies()
                self.assertEqual(swid, "{FROM-OS}")
                self.assertEqual(s2, "from-dotenv-s2")

    def test_load_dotenv_three_tier_precedence_and_env_d_ordering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "env.d"
            root.mkdir()
            env_d.mkdir()
            (env_d / "01-main.env").write_text(
                "\n".join(
                    [
                        "ESPN_SWID=from-01",
                        "ESPN_S2=from-01-s2",
                        "EDGEONE_API_TOKEN=",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (env_d / "02-override.env").write_text(
                "ESPN_S2=from-02-s2\n",
                encoding="utf-8",
            )
            (root / ".env").write_text(
                "\n".join(
                    [
                        "ESPN_SWID=from-local",
                        "ESPN_S2=from-local-s2",
                        "EDGEONE_API_TOKEN=from-local-token",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"ESPN_SWID": "from-os"}, clear=True):
                loaded = load_dotenv_if_present(root, env_dir=env_d)
                self.assertTrue(loaded)
                # Tier 1: os.environ wins over env.d and .env
                self.assertEqual(os.environ["ESPN_SWID"], "from-os")
                # Tier 2: env.d wins over .env, and later filename overrides earlier
                self.assertEqual(os.environ["ESPN_S2"], "from-02-s2")
                # Empty placeholder in env.d does not block Tier 3 fallback
                self.assertEqual(os.environ["EDGEONE_API_TOKEN"], "from-local-token")

    def test_load_dotenv_uses_jffl_env_dir_env_var(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "custom_env_d"
            root.mkdir()
            env_d.mkdir()
            (env_d / "main.env").write_text("ESPN_S2=from-env-dir-var\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"JFFL_ENV_DIR": str(env_d)}, clear=True):
                loaded = load_dotenv_if_present(root)
                self.assertTrue(loaded)
                self.assertEqual(os.environ["ESPN_S2"], "from-env-dir-var")

    def test_load_dotenv_skips_unreadable_env_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "locked_env_d"
            root.mkdir()
            env_d.mkdir()
            (root / ".env").write_text("ESPN_S2=from-local-fallback\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch.object(Path, "glob", side_effect=PermissionError("denied")),
            ):
                loaded = load_dotenv_if_present(root, env_dir=env_d)
                self.assertTrue(loaded)
                self.assertEqual(os.environ["ESPN_S2"], "from-local-fallback")

    def test_cookie_problem_and_redact(self) -> None:
        self.assertIsNone(cookie_problem("{ABC-123}", "valid_s2_token"))
        err = cookie_problem("请填入Cookie", "abc")
        self.assertIsNotNone(err)
        assert err is not None
        self.assertIn("非 ASCII", err)

        redacted = redact("SWID=secret1; espn_s2=secret2", "secret1", "secret2")
        self.assertEqual(redacted, "SWID=[REDACTED]; espn_s2=[REDACTED]")


class TestArchivePayload(unittest.TestCase):
    def test_archive_payload_writes_and_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_dir = root / "espn_raw"
            raw_dir.mkdir()
            # Pre-seed 3 older archives with distinct mtimes
            for idx in range(3):
                p = raw_dir / f"espn_2026w14_old{idx}_20261201T00000{idx}Z.json"
                p.write_bytes(b"{}")
                os.utime(p, (1000 + idx, 1000 + idx))

            payload = b'{"teams":[],"schedule":[]}'
            now_utc = datetime(2026, 12, 11, 7, 0, 0, tzinfo=UTC)
            with mock.patch.object(espn_archive, "KEEP_ARCHIVES", 2):
                archived_path, digest = espn_archive.archive_payload(
                    root, 2026, 14, payload, now_utc
                )

            self.assertTrue(archived_path.exists())
            self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
            remaining = list(raw_dir.glob("espn_*w*.json"))
            self.assertEqual(len(remaining), 2)
            self.assertIn(archived_path, remaining)


if __name__ == "__main__":
    unittest.main()
