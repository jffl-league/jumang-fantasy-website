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

import src.atlas.builder as atlas_builder
from src.atlas.builder import build_atlas, load_league_scoring_map

BASELINE_FILE = Path(__file__).with_name("fixtures") / "scoring_2026_baseline.json"
SLUGS = ("elite", "rookie", "salarycap")


def _baseline() -> dict[str, Any]:
    return json.loads(BASELINE_FILE.read_text(encoding="utf-8"))


def _scoring_path(root: Path, slug: str) -> Path:
    sub = "" if slug == "elite" else slug
    return root / "preview-fusion" / "data" / sub / "scoring.json"


def _seed_workspace(
    root: Path,
    baseline: dict[str, Any],
    *,
    season: int = 2026,
    extra_rules: dict[str, dict[str, float]] | None = None,
    extra_first: bool = False,
) -> None:
    extra_rules = extra_rules or {}
    slugs = list(extra_rules) + list(SLUGS) if extra_first else list(SLUGS) + list(extra_rules)
    (root / "config" / "rules").mkdir(parents=True, exist_ok=True)
    (root / "config" / "leagues").mkdir(parents=True, exist_ok=True)
    (root / "config" / "league.json").write_text(
        json.dumps(
            {"schemaVersion": 1, "defaultLeague": "elite", "season": season, "leagues": slugs}
        ),
        encoding="utf-8",
    )
    (root / "config" / "rules" / "common.json").write_text(
        json.dumps({"schemaVersion": 1, "defaultSeason": season}), encoding="utf-8"
    )
    for slug in SLUGS:
        info = {**baseline["leagues"][slug], "season": season}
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
    for offset, (slug, rules) in enumerate(extra_rules.items(), start=1):
        league_id = 900_000 + offset
        (root / "config" / "leagues" / f"{slug}.json").write_text(
            json.dumps(
                {
                    "slug": slug,
                    "name": slug,
                    "shortName": slug,
                    "syncEnabled": True,
                    "defaultLeagueId": league_id,
                }
            ),
            encoding="utf-8",
        )
        path = _scoring_path(root, slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "leagueSlug": slug,
                    "slug": slug,
                    "leagueId": league_id,
                    "season": season,
                    "rules": rules,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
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

    def test_verified_league_missing_identity_is_rejected_at_both_layers(self) -> None:
        baseline = _baseline()
        elite = baseline["leagues"]["elite"]
        rules_39 = dict(list(elite["rules"].items())[:39])
        approved_keys = frozenset(elite["rules"])

        # 1) 校验函数自身：已审核联盟即使未传入配置 leagueId，也不得以 full_identity=False 跳过身份与 69 项校验
        with self.assertRaisesRegex(ValueError, "missing identity fields"):
            atlas_builder._validate_scoring_doc(
                {"rules": rules_39},
                slug="elite",
                season=2026,
                league_id=None,
                approved_keys=approved_keys,
            )
        with self.assertRaisesRegex(ValueError, "incomplete or altered rule set"):
            atlas_builder._validate_scoring_doc(
                {
                    "leagueSlug": "elite",
                    "slug": "elite",
                    "leagueId": 1669256142,
                    "season": 2026,
                    "rules": rules_39,
                },
                slug="elite",
                season=2026,
                league_id=1669256142,
                approved_keys=approved_keys,
            )

        # 2) 生产加载层：配置 defaultLeagueId 缺失、规则文档身份缺失或两者同时缺失均拒绝构建
        cases = [
            (
                "config_default_league_id_removed",
                True,
                False,
                elite["rules"],
                "missing config defaultLeagueId",
            ),
            ("doc_identity_removed", False, True, elite["rules"], "missing identity fields"),
            ("both_removed_39_rules", True, True, rules_39, "missing config defaultLeagueId"),
            (
                "config_removed_39_rules_full_doc",
                True,
                False,
                rules_39,
                "missing config defaultLeagueId",
            ),
        ]
        for label, drop_cfg, drop_doc, rules, reason in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline)
                if drop_cfg:
                    cfg_path = root / "config" / "leagues" / "elite.json"
                    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                    cfg.pop("defaultLeagueId", None)
                    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
                doc = {**elite, "rules": rules}
                if drop_doc:
                    for key in ("leagueSlug", "slug", "leagueId", "season"):
                        doc.pop(key, None)
                _scoring_path(root, "elite").write_text(json.dumps(doc), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, f"elite/2026.*{reason}"):
                    load_league_scoring_map(root, 2026)

    def test_unverified_leagues_2026_use_common_validation_only(self) -> None:
        baseline = _baseline()
        full_rules = baseline["leagues"]["elite"]["rules"]
        small = dict(list(full_rules.items())[:25])
        large = {**full_rules, **{f"Extra Rule {i}": 1.5 if i % 2 else -2.0 for i in range(17)}}
        self.assertEqual(len(small), 25)
        self.assertEqual(len(large), 86)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_workspace(
                root, baseline, extra_rules={"external_small": small, "external_large": large}
            )
            scoring_map = load_league_scoring_map(root, 2026)
            self.assertEqual(set(scoring_map), set(SLUGS) | {"external_small", "external_large"})
            for slug in SLUGS:
                self.assertEqual(len(scoring_map[slug]["rules"]), 69)
            self.assertEqual(scoring_map["external_small"]["rules"], small)
            self.assertEqual(scoring_map["external_large"]["rules"], large)
            for slug in ("external_small", "external_large"):
                self.assertEqual(scoring_map[slug]["source"], "scoring.json")

    def test_verified_scope_is_order_independent(self) -> None:
        baseline = _baseline()
        extra = {"external_small": dict(list(baseline["leagues"]["elite"]["rules"].items())[:25])}
        results = []
        for extra_first in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline, extra_rules=extra, extra_first=extra_first)
                results.append(load_league_scoring_map(root, 2026))
        self.assertEqual(results[0], results[1])

    def test_other_season_does_not_inherit_2026_key_list(self) -> None:
        baseline = _baseline()
        subset = dict(list(baseline["leagues"]["elite"]["rules"].items())[:25])
        for season in (2025, 2027):
            with self.subTest(season=season), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline, season=season)
                _scoring_path(root, "elite").write_text(
                    json.dumps(
                        {
                            "schemaVersion": 1,
                            **{**baseline["leagues"]["elite"], "season": season, "rules": subset},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                scoring_map = load_league_scoring_map(root, season)
                self.assertEqual(scoring_map["elite"]["rules"], subset)

    def test_common_validation_still_rejects_invalid_external_league(self) -> None:
        baseline = _baseline()
        subset = dict(list(baseline["leagues"]["elite"]["rules"].items())[:25])
        cases = [
            ("wrong_league", {**subset}, {"leagueSlug": "other"}),
            ("wrong_season", {**subset}, {"season": 2025}),
            ("empty_rules", {}, {}),
            ("invalid_value", {**subset, "Extra Rule": "bad"}, {}),
        ]
        for label, rules, overrides in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline, extra_rules={"external_small": subset})
                doc = {
                    "schemaVersion": 1,
                    "leagueSlug": "external_small",
                    "slug": "external_small",
                    "leagueId": 900_001,
                    "season": 2026,
                    "rules": rules,
                    **overrides,
                }
                _scoring_path(root, "external_small").write_text(
                    json.dumps(doc, ensure_ascii=False), encoding="utf-8"
                )
                with self.assertRaisesRegex(RuntimeError, "external_small/2026"):
                    load_league_scoring_map(root, 2026)

    def test_broken_approved_spec_does_not_silently_pass(self) -> None:
        baseline = _baseline()
        for label, content in (
            ("broken_json", "{broken"),
            (
                "invalid_verified_leagues",
                json.dumps({"season": 2026, "verifiedLeagues": "elite", "keys": []}),
            ),
            ("missing_keys", json.dumps({"season": 2026, "verifiedLeagues": ["elite"]})),
        ):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _seed_workspace(root, baseline)
                bad_spec = root / "scoring_keys_bad.json"
                bad_spec.write_text(content, encoding="utf-8")
                with (
                    mock.patch.object(atlas_builder, "_APPROVED_SCORING_SPEC", None),
                    mock.patch.object(atlas_builder, "_APPROVED_SCORING_KEYS_FILE", bad_spec),
                ):
                    with self.assertRaisesRegex(RuntimeError, "approved scoring spec rejected"):
                        load_league_scoring_map(root, 2026)

    def test_frontend_guards_missing_league_rules(self) -> None:
        app = (
            Path(__file__).resolve().parents[1] / "preview-fusion" / "atlas" / "app.js"
        ).read_text(encoding="utf-8")
        self.assertIn("当前联盟计分规则暂不可用", app)
        self.assertIn("已选联盟但规则缺失时禁止静默回退", app)
        self.assertIn("!Object.keys(rules).length) return {}", app)


if __name__ == "__main__":
    unittest.main()
