"""三盟 2026 已审核计分规则守卫与无默认模板失败演练（离线、临时目录隔离）。"""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.atlas.builder import build_atlas, load_league_scoring_map

BASELINE_FILE = Path(__file__).with_name("fixtures") / "scoring_2026_baseline.json"
SLUGS = ("elite", "rookie", "salarycap")


def _baseline() -> dict[str, Any]:
    return json.loads(BASELINE_FILE.read_text(encoding="utf-8"))


def _scoring_path(root: Path, slug: str) -> Path:
    sub = "" if slug == "elite" else slug
    return root / "preview-fusion" / "data" / sub / "scoring.json"


def _seed_workspace(root: Path, baseline: dict[str, Any]) -> None:
    (root / "config" / "rules").mkdir(parents=True, exist_ok=True)
    (root / "config" / "leagues").mkdir(parents=True, exist_ok=True)
    (root / "config" / "league.json").write_text(
        json.dumps(
            {"schemaVersion": 1, "defaultLeague": "elite", "season": 2026, "leagues": list(SLUGS)}
        ),
        encoding="utf-8",
    )
    (root / "config" / "rules" / "common.json").write_text(
        json.dumps({"schemaVersion": 1, "defaultSeason": 2026}), encoding="utf-8"
    )
    for slug in SLUGS:
        info = baseline["leagues"][slug]
        (root / "config" / "leagues" / f"{slug}.json").write_text(
            json.dumps(
                {
                    "slug": slug,
                    "name": info["leagueSlug"],
                    "shortName": slug,
                    "syncEnabled": True,
                    "defaultLeagueId": info["leagueId"],
                }
            ),
            encoding="utf-8",
        )
        path = _scoring_path(root, slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"schemaVersion": 1, **info}, ensure_ascii=False), encoding="utf-8"
        )


def _snapshot_hashes(directory: Path) -> dict[str, str]:
    if not directory.is_dir():
        return {}
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.iterdir())
        if p.is_file()
    }


class TestAtlasScoringGuard(unittest.TestCase):
    def test_three_leagues_full_rules_load_without_default_template(self) -> None:
        baseline = _baseline()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_workspace(root, baseline)
            scoring_map = load_league_scoring_map(root, 2026)
            self.assertEqual(set(scoring_map), set(SLUGS))
            expected_keys = set(baseline["leagues"]["elite"]["rules"])
            self.assertEqual(len(expected_keys), 69)
            for slug in SLUGS:
                entry = scoring_map[slug]
                expected = baseline["leagues"][slug]
                self.assertEqual(entry["source"], "scoring.json")
                self.assertNotIn("default", entry["source"])
                self.assertEqual(set(entry["rules"]), expected_keys)
                self.assertEqual(entry["rules"], expected["rules"])
                # 保留零、负数与小数（不因取整或默认值替换而失真）
                self.assertIn(0.0, entry["rules"].values())
                self.assertTrue(any(v < 0 for v in entry["rules"].values()))
                self.assertTrue(any(v != int(v) for v in entry["rules"].values()))

    def test_invalid_or_incomplete_inputs_abort_before_any_artifact_write(self) -> None:
        baseline = _baseline()
        elite = baseline["leagues"]["elite"]
        rules_39 = dict(list(elite["rules"].items())[:39])
        swapped = copy.deepcopy(elite["rules"])
        swapped["Pass TD Renamed"] = swapped.pop("Pass TD")
        raw_good = json.dumps({"schemaVersion": 1, **elite})

        cases: list[tuple[str, str | None]] = [
            ("missing_file", None),
            ("bad_json", "{broken"),
            ("only_39_items", json.dumps({"schemaVersion": 1, **{**elite, "rules": rules_39}})),
            (
                "69_items_with_swapped_key",
                json.dumps({"schemaVersion": 1, **{**elite, "rules": swapped}}),
            ),
            ("wrong_season", json.dumps({"schemaVersion": 1, **{**elite, "season": 2025}})),
            ("wrong_league", json.dumps({"schemaVersion": 1, **{**elite, "leagueSlug": "rookie"}})),
            ("duplicate_key", raw_good.replace('"Pass TD":', '"X": 1, "Pass TD":', 1)),
            ("boolean_value", raw_good.replace('"Pass TD": 6.0', '"Pass TD": true', 1)),
            ("missing_identity", json.dumps({"rules": elite["rules"]})),
        ]
        for label, content in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline)
                out_dir = root / "preview-fusion" / "atlas" / "data"
                out_dir.mkdir(parents=True)
                published = out_dir / "atlas-index.json"
                published.write_text('{"published": true}', encoding="utf-8")
                before = _snapshot_hashes(out_dir)
                target = _scoring_path(root, "elite")
                if content is None:
                    target.unlink()
                else:
                    target.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "elite/2026") as ctx:
                    with mock.patch("src.atlas.builder.inspect_season") as inspect:
                        build_atlas(root, 2026, offline=True)
                    inspect.assert_not_called()
                self.assertNotIn("default_jffl", str(ctx.exception))
                self.assertEqual(_snapshot_hashes(out_dir), before)

    def test_frontend_guards_missing_league_rules(self) -> None:
        app = (
            Path(__file__).resolve().parents[1] / "preview-fusion" / "atlas" / "app.js"
        ).read_text(encoding="utf-8")
        self.assertIn("当前联盟计分规则暂不可用", app)
        self.assertIn("已选联盟但规则缺失时禁止静默回退", app)
        self.assertIn("!Object.keys(rules).length) return {}", app)


if __name__ == "__main__":
    unittest.main()
