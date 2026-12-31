"""自动化工程规范与仓库卫生门禁（随 unittest discover 与 CI 一并执行）。"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_PERSONAL_PATH_PATTERNS = (
    re.compile(r"/Users/[A-Za-z0-9._-]+/"),
    re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+\\"),
)

_SECRET_KEYS = ("ESPN_S2", "ESPN_SWID", "EDGEONE_API_TOKEN", "JFFL_OPS_TOKEN")


class TestRepoHygiene(unittest.TestCase):
    def test_no_stray_python_scripts_in_repo_root(self) -> None:
        root_py = sorted(p.name for p in REPO_ROOT.glob("*.py"))
        self.assertEqual(
            root_py,
            [],
            f"严禁在仓库根目录新增零散 .py 脚本，发现：{root_py}",
        )

    def test_multi_agent_rule_pointers_and_conciseness(self) -> None:
        agents_md = REPO_ROOT / "AGENTS.md"
        codebuddy_md = REPO_ROOT / "CODEBUDDY.md"
        codebuddy_rule = REPO_ROOT / ".codebuddy" / "rules" / "project-standards.mdc"

        self.assertTrue(agents_md.is_file(), "缺少权威规范主源 AGENTS.md")
        self.assertTrue(codebuddy_md.is_file(), "缺少 CODEBUDDY.md 引流入口")
        self.assertTrue(codebuddy_rule.is_file(), "缺少 .codebuddy/rules/project-standards.mdc")

        for pointer in (codebuddy_md, codebuddy_rule):
            text = pointer.read_text(encoding="utf-8")
            self.assertIn("AGENTS.md", text, f"{pointer.name} 必须引流至 AGENTS.md")
            line_count = len(text.splitlines())
            self.assertLessEqual(
                line_count,
                45,
                f"{pointer.name} 应保持极简引流槽（当前 {line_count} 行 > 45 行）",
            )

    def test_collaboration_guide_up_to_date(self) -> None:
        collab = (REPO_ROOT / "COLLABORATION.md").read_text(encoding="utf-8")
        self.assertIn("AGENTS.md", collab)
        self.assertIn("dev", collab)
        self.assertIn("prod", collab)
        self.assertNotIn("git push -u origin main", collab)
        self.assertNotIn("JFFL-Fantasy-Web", collab)

    def test_env_example_has_no_real_secrets(self) -> None:
        env_example = REPO_ROOT / ".env.example"
        self.assertTrue(env_example.is_file(), "缺少 .env.example")
        for line in env_example.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key in _SECRET_KEYS:
                self.assertEqual(
                    val,
                    "",
                    f".env.example 中的敏感键 {key} 必须留空，当前值非空",
                )

    def test_no_hardcoded_personal_paths_in_src_or_scripts(self) -> None:
        violations: list[str] = []
        for subdir in ("src", "scripts"):
            base = REPO_ROOT / subdir
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                if path.suffix not in (".py", ".sh", ".sql", ".json"):
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                for lineno, line in enumerate(text.splitlines(), start=1):
                    for pat in _PERSONAL_PATH_PATTERNS:
                        if pat.search(line):
                            rel = path.relative_to(REPO_ROOT)
                            violations.append(f"{rel}:{lineno}: {line.strip()[:80]}")
        self.assertEqual(violations, [], "发现个人绝对路径硬编码：\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
