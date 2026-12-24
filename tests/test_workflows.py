import re
import unittest

from src.common.config import REPO_ROOT

WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"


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
    def test_only_ci_workflow_remains(self) -> None:
        workflow_files = sorted(p.name for p in WORKFLOW_DIR.glob("*.yml"))
        self.assertEqual(workflow_files, ["ci.yml"])
        for removed in ("sync-data.yml", "deploy-site.yml", "sync-and-deploy.yml"):
            self.assertFalse((WORKFLOW_DIR / removed).exists(), f"{removed} should be removed")

    def test_ci_workflow_runs_check_all_on_dev_and_prod(self) -> None:
        ci_file = WORKFLOW_DIR / "ci.yml"
        self.assertTrue(ci_file.is_file(), "Missing .github/workflows/ci.yml")
        text = ci_file.read_text(encoding="utf-8")
        self.assertIn("npm run check:all", text)
        self.assertIn("- dev", text)
        self.assertIn("- prod", text)
        self.assertIn("push:", text)
        self.assertIn("pull_request:", text)
        self.assertIn("concurrency:", text)
        self.assertIn("permissions:", text)
        self.assertIn("contents: read", text)

    def test_ci_workflow_security_and_action_hygiene(self) -> None:
        ci_file = WORKFLOW_DIR / "ci.yml"
        text = ci_file.read_text(encoding="utf-8")
        deprecated_actions = (
            "actions/checkout@v4",
            "actions/setup-python@v5",
            "actions/setup-node@v4",
            "actions/cache@v4",
            "actions/upload-artifact@v4",
        )
        for bad in deprecated_actions:
            self.assertNotIn(bad, text, f"ci.yml uses deprecated {bad}")
        for forbidden in ("espn_s2=", "SWID=", "EDGEONE_API_TOKEN="):
            self.assertNotIn(forbidden, text, f"ci.yml contains hardcoded {forbidden}")
        _assert_no_inline_inputs_in_run(self, text, "ci.yml")


if __name__ == "__main__":
    unittest.main()
