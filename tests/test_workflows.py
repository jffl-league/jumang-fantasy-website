import json
import re
import unittest
from datetime import UTC, datetime, timedelta

from src.common.config import REPO_ROOT
from src.common.constants import BJT
from src.espn.checkpoints import WINDOW_AFTER, find_checkpoint

WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"


def _expand_cron_to_bjt_slots(cron_expr: str) -> list[datetime]:
    """将标准 5 段 UTC cron 展开为参考周内的北京时间触发时刻（基于 2026-12-07 周一）。"""
    minute_s, hour_s, _dom, _mon, dow_s = cron_expr.split()
    minutes = [int(x) for x in minute_s.split(",")]
    hours = [int(x) for x in hour_s.split(",")]
    cron_days = [int(x) for x in dow_s.split(",")]
    # Anchor: 2026-12-07 00:00 UTC is Monday (py_wd=0, cron_wd=1)
    monday_utc = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    slots: list[datetime] = []
    for cron_wd in cron_days:
        py_wd = (cron_wd - 1) % 7
        for hh in hours:
            for mm in minutes:
                utc_dt = (monday_utc + timedelta(days=py_wd)).replace(hour=hh, minute=mm)
                slots.append(utc_dt.astimezone(BJT))
    return slots


class TestGitHubWorkflows(unittest.TestCase):
    def test_ci_workflow_runs_check_all_on_dev_and_prod(self) -> None:
        ci_file = WORKFLOW_DIR / "ci.yml"
        self.assertTrue(ci_file.is_file(), "Missing .github/workflows/ci.yml")
        text = ci_file.read_text(encoding="utf-8")
        self.assertIn("npm run check:all", text)
        self.assertIn("- dev", text)
        self.assertIn("- prod", text)
        self.assertIn("concurrency:", text)

    def test_sync_workflow_schedule_covers_checkpoints_and_avoids_peak_minutes(self) -> None:
        sync_file = WORKFLOW_DIR / "sync-and-deploy.yml"
        self.assertTrue(sync_file.is_file(), "Missing .github/workflows/sync-and-deploy.yml")
        text = sync_file.read_text(encoding="utf-8")

        crons = re.findall(r'cron:\s*"([^"]+)"', text)
        self.assertEqual(len(crons), 6)

        all_slots: list[datetime] = []
        for expr in crons:
            minute = int(expr.split()[0])
            self.assertNotIn(minute, (0, 30, 45), f"Avoid peak cron minute in {expr}")
            slots = _expand_cron_to_bjt_slots(expr)
            for dt in slots:
                self.assertIsNotNone(
                    find_checkpoint(dt), f"Cron {expr} fires outside checkpoint window at {dt}"
                )
            all_slots.extend(slots)

        cfg = json.loads((REPO_ROOT / "config" / "league.json").read_text(encoding="utf-8"))
        base_monday_bjt = datetime(2026, 12, 7, 0, 0, tzinfo=BJT)
        # Include +/-7d shifted reference copies so week-wrap checks work identically
        expanded_slots = [s + timedelta(days=shift) for s in all_slots for shift in (-7, 0, 7)]
        for cp in cfg["checkpoints"]:
            for py_wd, hh, mm in cp["times"]:
                target = (base_monday_bjt + timedelta(days=int(py_wd))).replace(
                    hour=int(hh), minute=int(mm)
                )
                matched = [s for s in expanded_slots if target <= s <= target + WINDOW_AFTER]
                self.assertTrue(
                    matched,
                    f"Checkpoint {cp['tag']} ({hh:02d}:{mm:02d} BJT) has no cron within window",
                )

    def test_sync_workflow_security_and_runtime_guards(self) -> None:
        sync_file = WORKFLOW_DIR / "sync-and-deploy.yml"
        ci_text = (WORKFLOW_DIR / "ci.yml").read_text(encoding="utf-8")
        text = sync_file.read_text(encoding="utf-8")

        # No deprecated Node 20 GitHub Action versions in either workflow
        deprecated_actions = (
            "actions/checkout@v4",
            "actions/setup-python@v5",
            "actions/setup-node@v4",
            "actions/cache@v4",
            "actions/upload-artifact@v4",
        )
        for bad in deprecated_actions:
            self.assertNotIn(bad, ci_text)
            self.assertNotIn(bad, text)

        # Required pipeline & observability elements
        self.assertIn("python -m src.cli sync", text)
        self.assertIn("python -m src.cli bootstrap", text)
        self.assertIn("mode:", text)
        self.assertIn("inputs.mode != 'bootstrap'", text)
        self.assertIn("github.ref_name != 'prod' && github.ref_name != 'main'", text)
        self.assertIn("--all-leagues", text)
        self.assertIn("INPUT_LEAGUE: ${{ inputs.league }}", text)
        self.assertIn("ROOKIE_ESPN_SWID: ${{ secrets.ROOKIE_ESPN_SWID }}", text)
        self.assertIn("ROOKIE_ESPN_S2: ${{ secrets.ROOKIE_ESPN_S2 }}", text)
        self.assertIn("npm ci --omit=dev", text)
        self.assertIn("--summary-json logs/sync-summary.json", text)
        self.assertIn("--write-status", text)
        self.assertIn("EVENT_NAME: ${{ github.event_name }}", text)
        self.assertIn("--allow-delayed", text)
        self.assertIn("path: logs/", text)
        self.assertIn("actions/upload-artifact@v7", text)
        self.assertIn("fonts-noto-cjk", text)
        self.assertIn("concurrency:", text)
        self.assertIn("[skip ci]", text)
        self.assertIn("deploy_env:", text)
        self.assertIn("github.ref_name == 'prod'", text)
        self.assertIn("secrets.GITHUB_TOKEN", text)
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
