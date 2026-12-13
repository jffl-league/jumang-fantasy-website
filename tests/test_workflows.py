import json
import re
import unittest

from src.common.config import REPO_ROOT

WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"


def _expected_utc_crons(checkpoints: list[dict]) -> set[str]:
    """根据 config/league.json 的北京时间 (UTC+8) 检查点计算预期 UTC cron 表达式集合。"""
    crons: set[str] = set()
    for cp in checkpoints:
        grouped: dict[tuple[int, int], list[int]] = {}
        for py_wd, bjt_hh, bjt_mm in cp["times"]:
            total_min = int(bjt_hh) * 60 + int(bjt_mm) - 8 * 60
            day_shift = 0
            if total_min < 0:
                total_min += 24 * 60
                day_shift = -1
            utc_hh, utc_mm = divmod(total_min, 60)
            utc_py_wd = (int(py_wd) + day_shift) % 7
            # Python weekday: Mon=0..Sun=6 -> cron weekday: Sun=0, Mon=1..Sat=6
            cron_wd = (utc_py_wd + 1) % 7
            grouped.setdefault((cron_wd, utc_mm), []).append(utc_hh)

        for (cron_wd, utc_mm), hours in grouped.items():
            hour_expr = ",".join(str(h) for h in sorted(set(hours)))
            crons.add(f"{utc_mm} {hour_expr} * * {cron_wd}")
    return crons


class TestGitHubWorkflows(unittest.TestCase):
    def test_ci_workflow_runs_check_all_on_dev_and_prod(self) -> None:
        ci_file = WORKFLOW_DIR / "ci.yml"
        self.assertTrue(ci_file.is_file(), "Missing .github/workflows/ci.yml")
        text = ci_file.read_text(encoding="utf-8")
        self.assertIn("npm run check:all", text)
        self.assertIn("- dev", text)
        self.assertIn("- prod", text)
        self.assertIn("concurrency:", text)

    def test_sync_workflow_schedule_matches_league_config(self) -> None:
        sync_file = WORKFLOW_DIR / "sync-and-deploy.yml"
        self.assertTrue(sync_file.is_file(), "Missing .github/workflows/sync-and-deploy.yml")
        text = sync_file.read_text(encoding="utf-8")

        cfg = json.loads((REPO_ROOT / "config" / "league.json").read_text(encoding="utf-8"))
        expected = _expected_utc_crons(cfg["checkpoints"])
        actual = set(re.findall(r'cron:\s*"([^"]+)"', text))
        self.assertEqual(actual, expected)

    def test_sync_workflow_security_and_runtime_guards(self) -> None:
        sync_file = WORKFLOW_DIR / "sync-and-deploy.yml"
        text = sync_file.read_text(encoding="utf-8")

        # Required pipeline elements
        self.assertIn("python -m src.cli sync", text)
        self.assertIn("fonts-noto-cjk", text)
        self.assertIn("concurrency:", text)
        self.assertIn("[skip ci]", text)
        self.assertIn("secrets.ESPN_SWID", text)
        self.assertIn("secrets.ESPN_S2", text)
        self.assertIn("secrets.EDGEONE_API_TOKEN", text)

        # Must pass inputs via env rather than interpolating directly in run: bash blocks
        in_run_block = False
        run_indent = 0
        for line in text.splitlines():
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if in_run_block:
                if stripped and indent <= run_indent:
                    in_run_block = False
                else:
                    self.assertNotIn(
                        "${{ inputs.",
                        line,
                        f"Do not interpolate workflow inputs inside run shell block: {line}",
                    )
            if re.match(r"run:\s*\|", stripped):
                in_run_block = True
                run_indent = indent
            elif stripped.startswith("run:"):
                self.assertNotIn("${{ inputs.", stripped)

        # No hardcoded credentials
        for forbidden in ("espn_s2=", "SWID=", "EDGEONE_API_TOKEN="):
            self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
