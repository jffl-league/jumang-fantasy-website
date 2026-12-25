"""离线单元测试：独立多盟周报长图后置渲染器 src.sync_long。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from src.sync_long import main as sync_long_main
from src.sync_long import render_all_long_reports


def _make_multi_league_root(base: Path) -> Path:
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
    # elite: W16 with matching W16 PBP snapshot -> render (default league, no --league flag)
    elite_dir = base / "preview-fusion" / "data"
    elite_dir.mkdir(parents=True)
    (elite_dir / "league.json").write_text(json.dumps({"week": 16}), encoding="utf-8")
    (elite_dir / "pbp-snapshot.json").write_text(json.dumps({"week": 16}), encoding="utf-8")
    (elite_dir / "pbp-manifest.json").write_text(json.dumps({"week": 16}), encoding="utf-8")

    # rookie: W16 with stale W15 PBP snapshot -> SKIPPED_STALE_PBP
    rookie_dir = elite_dir / "rookie"
    rookie_dir.mkdir(parents=True)
    (rookie_dir / "league.json").write_text(json.dumps({"week": 16}), encoding="utf-8")
    (rookie_dir / "pbp-snapshot.json").write_text(json.dumps({"week": 15}), encoding="utf-8")
    (rookie_dir / "pbp-manifest.json").write_text(json.dumps({"week": 15}), encoding="utf-8")

    # salarycap: W16 with no PBP snapshot -> SKIPPED_NO_PBP
    cap_dir = elite_dir / "salarycap"
    cap_dir.mkdir(parents=True)
    (cap_dir / "league.json").write_text(json.dumps({"week": 16}), encoding="utf-8")
    return base


class TestSyncLong(unittest.TestCase):
    def test_skips_missing_and_stale_pbp_and_renders_default_and_sub_league(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_multi_league_root(Path(tmp))
            # Update rookie to W16 so it renders with --league=rookie
            rookie_dir = root / "preview-fusion" / "data" / "rookie"
            (rookie_dir / "pbp-snapshot.json").write_text(
                json.dumps({"week": 16}), encoding="utf-8"
            )
            (rookie_dir / "pbp-manifest.json").write_text(
                json.dumps({"week": 16}), encoding="utf-8"
            )

            calls: list[list[str]] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                calls.append(cmd)
                if "--league=rookie" in cmd:
                    return 0, "NO_CHANGE", ""
                return 0, "BUILT 周报长图.png", ""

            res = render_all_long_reports(root, runner=fake_runner, quiet=True)
            self.assertEqual(res["status"], "BUILT")
            self.assertEqual(res["built"], ["elite"])
            self.assertEqual(res["unchanged"], ["rookie"])
            self.assertEqual(res["skipped"], ["salarycap"])
            self.assertEqual(res["leagues"]["salarycap"]["status"], "SKIPPED_NO_PBP")
            self.assertEqual(len(calls), 2)
            self.assertFalse(any(a.startswith("--league=") for a in calls[0]))
            self.assertIn("--league=rookie", calls[1])

    def test_stale_pbp_from_disk_and_leagues_report_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_multi_league_root(Path(tmp))
            calls: list[list[str]] = []

            def fake_runner(
                cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                calls.append(cmd)
                return 0, "NO_CHANGE", ""

            res = render_all_long_reports(
                root,
                leagues_report={
                    "elite": {"steps": {"pbp": {"status": "SKIP_NO_GAMES", "week": 17}}}
                },
                runner=fake_runner,
                quiet=True,
            )
            self.assertEqual(calls, [])
            self.assertEqual(res["status"], "SKIPPED")
            self.assertEqual(res["leagues"]["elite"]["status"], "SKIPPED_STALE_PBP")
            self.assertEqual(res["leagues"]["rookie"]["status"], "SKIPPED_STALE_PBP")
            self.assertEqual(res["leagues"]["salarycap"]["status"], "SKIPPED_NO_PBP")

    def test_warns_on_generic_error_and_blocks_on_guard_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_multi_league_root(Path(tmp))
            rookie_dir = root / "preview-fusion" / "data" / "rookie"
            (rookie_dir / "pbp-snapshot.json").write_text(
                json.dumps({"week": 16}), encoding="utf-8"
            )
            (rookie_dir / "pbp-manifest.json").write_text(
                json.dumps({"week": 16}), encoding="utf-8"
            )

            # Non-guard failure -> LONG_WARN, CLI exit 0
            def warn_runner(
                _cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                return -6, "", "sharp abort"

            buf = io.StringIO()
            with (
                mock.patch("src.sync_long._default_long_runner", side_effect=warn_runner),
                redirect_stdout(buf),
            ):
                rc = sync_long_main(["--root", str(root), "--json-only"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue().strip().removeprefix("LONG_RESULT "))
            self.assertEqual(payload["status"], "LONG_WARN")
            self.assertEqual(payload["warnings"], ["elite", "rookie"])
            self.assertEqual(payload["guardFailed"], [])

            # Guard failure -> LONG_GUARD_FAIL, CLI exit 1
            def guard_runner(
                _cmd: list[str], _cwd: Path, _env: dict[str, str]
            ) -> tuple[int, str, str]:
                return 1, "", "BUILD_FAIL 事件质量守卫失败"

            buf2 = io.StringIO()
            with (
                mock.patch("src.sync_long._default_long_runner", side_effect=guard_runner),
                redirect_stdout(buf2),
            ):
                rc2 = sync_long_main(["--root", str(root), "--json-only"])
            self.assertEqual(rc2, 1)
            payload2 = json.loads(buf2.getvalue().strip().removeprefix("LONG_RESULT "))
            self.assertEqual(payload2["status"], "LONG_GUARD_FAIL")
            self.assertEqual(payload2["guardFailed"], ["elite", "rookie"])


if __name__ == "__main__":
    unittest.main()
