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


def _assert_no_inline_inputs_in_run(test_case: unittest.TestCase, text: str, name: str) -> None:
    """确保所有 workflow 的 run: 脚本块不直接插值 ${{ inputs.* }}。"""
    in_run_block = False
    run_indent = 0
    for line in text.splitlines():
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if in_run_block:
            if stripped and indent <= run_indent:
                in_run_block = False
            else:
                test_case.assertNotIn(
                    "${{ inputs.",
                    line,
                    f"{name}: Do not interpolate workflow inputs inside run shell block: {line}",
                )
        if re.match(r"run:\s*\|", stripped):
            in_run_block = True
            run_indent = indent
        elif stripped.startswith("run:"):
            test_case.assertNotIn("${{ inputs.", stripped, f"{name}: {stripped}")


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
        sync_file = WORKFLOW_DIR / "sync-data.yml"
        self.assertTrue(sync_file.is_file(), "Missing .github/workflows/sync-data.yml")
        text = sync_file.read_text(encoding="utf-8")

        # Wrapper sync-and-deploy.yml must NOT define a duplicate schedule
        wrapper_file = WORKFLOW_DIR / "sync-and-deploy.yml"
        self.assertTrue(wrapper_file.is_file(), "Missing .github/workflows/sync-and-deploy.yml")
        self.assertNotIn("schedule:", wrapper_file.read_text(encoding="utf-8"))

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
        workflow_names = (
            "ci.yml",
            "sync-data.yml",
            "deploy-site.yml",
            "sync-and-deploy.yml",
        )
        texts: dict[str, str] = {}
        for name in workflow_names:
            path = WORKFLOW_DIR / name
            self.assertTrue(path.is_file(), f"Missing .github/workflows/{name}")
            texts[name] = path.read_text(encoding="utf-8")

        # Shared hygiene across all 4 workflows
        deprecated_actions = (
            "actions/checkout@v4",
            "actions/setup-python@v5",
            "actions/setup-node@v4",
            "actions/cache@v4",
            "actions/upload-artifact@v4",
        )
        for name, text in texts.items():
            for bad in deprecated_actions:
                self.assertNotIn(bad, text, f"{name} uses deprecated {bad}")
            for forbidden in ("espn_s2=", "SWID=", "EDGEONE_API_TOKEN="):
                self.assertNotIn(forbidden, text, f"{name} contains hardcoded {forbidden}")
            _assert_no_inline_inputs_in_run(self, text, name)

        # 1) sync-data.yml: data sync, bootstrap, handoff artifact, no inline deploy
        sync_text = texts["sync-data.yml"]
        self.assertIn("python -m src.cli sync", sync_text)
        self.assertNotIn("--deploy", sync_text)
        self.assertIn("python -m src.cli bootstrap", sync_text)
        self.assertIn("inputs.mode != 'bootstrap'", sync_text)
        self.assertIn("github.ref_name != 'prod' && github.ref_name != 'main'", sync_text)
        self.assertIn("--all-leagues", sync_text)
        self.assertIn("INPUT_LEAGUE: ${{ inputs.league }}", sync_text)
        self.assertIn("ROOKIE_ESPN_SWID: ${{ secrets.ROOKIE_ESPN_SWID }}", sync_text)
        self.assertIn("ROOKIE_ESPN_S2: ${{ secrets.ROOKIE_ESPN_S2 }}", sync_text)
        self.assertIn("npm ci --omit=dev", sync_text)
        self.assertIn("--summary-json logs/sync-summary.json", sync_text)
        self.assertIn("--write-status", sync_text)
        self.assertIn("EVENT_NAME: ${{ github.event_name }}", sync_text)
        self.assertIn("--allow-delayed", sync_text)
        self.assertIn("path: logs/", sync_text)
        self.assertIn("sync-deploy-handoff", sync_text)
        self.assertIn("actions/upload-artifact@v7", sync_text)
        self.assertIn("fonts-noto-cjk", sync_text)
        self.assertIn("concurrency:", sync_text)
        self.assertIn("[skip ci]", sync_text)
        self.assertIn("secrets.GITHUB_TOKEN", sync_text)
        self.assertIn("secrets.ESPN_SWID", sync_text)
        self.assertIn("secrets.ESPN_S2", sync_text)

        # 2) deploy-site.yml: lightweight static site deploy (push prod, workflow_run, manual, reusable)
        deploy_text = texts["deploy-site.yml"]
        self.assertIn("push:", deploy_text)
        self.assertIn("preview-fusion/**", deploy_text)
        self.assertIn("vite.config.mjs", deploy_text)
        self.assertIn("workflow_run:", deploy_text)
        self.assertIn("Sync ESPN Data", deploy_text)
        self.assertIn("GH_REPO: ${{ github.repository }}", deploy_text)
        self.assertIn('--repo "$GH_REPO"', deploy_text)
        self.assertIn("::error::Failed to download sync-deploy-handoff", deploy_text)
        self.assertIn("workflow_dispatch:", deploy_text)
        self.assertIn("workflow_call:", deploy_text)
        self.assertIn("jffl-edgeone-deploy", deploy_text)
        self.assertIn("npm run build:web", deploy_text)
        self.assertIn("python -m src.cli deploy", deploy_text)
        self.assertIn("--site-dir dist", deploy_text)
        self.assertIn("secrets.EDGEONE_API_TOKEN", deploy_text)
        self.assertNotIn("chromium", deploy_text)
        self.assertNotIn("fonts-noto-cjk", deploy_text)
        self.assertNotIn("pip install", deploy_text)

        # 3) sync-and-deploy.yml: thin reusable wrapper preserving manual all-in-one inputs
        wrapper_text = texts["sync-and-deploy.yml"]
        self.assertIn("workflow_dispatch:", wrapper_text)
        self.assertNotIn("schedule:", wrapper_text)
        self.assertIn("./.github/workflows/sync-data.yml", wrapper_text)
        self.assertIn("./.github/workflows/deploy-site.yml", wrapper_text)
        for field in ("mode:", "league:", "dry_run:", "force:", "deploy_always:", "deploy_env:"):
            self.assertIn(field, wrapper_text)


if __name__ == "__main__":
    unittest.main()
