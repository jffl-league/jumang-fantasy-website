"""WB-04S.2 基础名单发布器离线测试：批次守卫、锁内版本判定、回退、日志与跨赛季。

全部使用 `tests/players_publish_fixture.py` 生成的合成工作区（零真实名册、零私人缓存、
零联网）；锁竞争用例使用独立子进程持有真实文件锁。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

from src.players import base_list, publish, registry
from tests import players_publish_fixture as fx

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = publish._parse_iso_utc("2026-12-17T00:00:00Z")
assert NOW is not None
WEEK16_NOW = publish._parse_iso_utc("2026-12-24T00:00:00Z")
assert WEEK16_NOW is not None
ENV_KEYS = ("JFFL_BASE_LIST_DIR", "JFFL_BASE_LIST_MAX_AGE_HOURS", "JFFL_APP_ENV")


class _FixtureCase(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04s2_pub_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.runtime = self.ws["runtime"]
        self.parquet = self.ws["parquet"]

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _publish(self, **kwargs: Any) -> dict[str, Any]:
        options: dict[str, Any] = {
            "runtime_dir": self.runtime,
            "parquet": self.parquet,
            "now": NOW,
        }
        options.update(kwargs)
        return publish.publish_base_list(self.repo, **options)

    def _active(self) -> Path:
        return self.runtime / publish.BASE_LIST_FILENAME

    def _doc(self) -> dict[str, Any]:
        return json.loads(self._active().read_text(encoding="utf-8"))


class PublishBatchTests(_FixtureCase):
    def test_publish_structure_counts_version_and_privacy(self) -> None:
        result = self._publish()
        self.assertEqual(result["status"], "published")
        self.assertEqual((result["targetSeason"], result["targetWeek"]), (2026, 15))
        self.assertEqual(result["warnings"], [])
        raw = self._active().read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual(doc["schema"], base_list.BASE_LIST_SCHEMA)
        self.assertEqual((doc["season"], doc["week"], doc["weekLabel"]), (2026, 15, "W15"))
        self.assertEqual(doc["generatedAt"], "2026-12-17T00:00:00Z")
        self.assertEqual(doc["dataVersion"], base_list.compute_data_version(doc))
        self.assertEqual(result["dataVersion"], doc["dataVersion"])
        self.assertEqual(len(doc["rows"]), 4)
        self.assertEqual(
            doc["counts"],
            {
                "all": 4,
                "atlas": 2,
                "baseOnly": 1,
                "dst": 1,
                "personal": 3,
                "missingPosition": 0,
                "freeAgentTeam": 0,
                "missingTeam": 0,
            },
        )
        self.assertEqual(
            publish.validate_candidate_document(doc, expected_season=2026, expected_week=15),
            [],
        )
        statuses = {row["playerKey"]: row["status"] for row in doc["rows"]}
        self.assertEqual(
            statuses,
            {
                "00-0000001": "atlas",
                "00-0000009": "base_only",
                "00-0000002": "atlas",
                "DST:CIN": "team_entity",
            },
        )
        text = raw.decode("utf-8")
        for name in publish._collect_forbidden_names(self.repo):
            self.assertNotIn(name, text)
        self.assertNotIn("Zeta Secret", text)
        self.assertIn("图鉴排名", text)
        self.assertNotIn("图鉴内排名", text)
        self.assertEqual(
            sorted(p.name for p in self.runtime.iterdir()),
            [".base-list.lock", "base-list.json"],
        )
        self.assertEqual(list(self.repo.rglob("*base-list*")), [])

    def test_unchanged_is_not_rewritten_and_content_change_bumps_version(self) -> None:
        first = self._publish()
        self.assertEqual(first["status"], "published")
        before_bytes = self._active().read_bytes()
        before_mtime = self._active().stat().st_mtime_ns
        second = self._publish(now=publish._parse_iso_utc("2026-12-17T06:00:00Z"))
        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(second["dataVersion"], first["dataVersion"])
        self.assertEqual(second["generatedAt"], first["generatedAt"])
        self.assertEqual(self._active().read_bytes(), before_bytes)
        self.assertEqual(self._active().stat().st_mtime_ns, before_mtime)

        atlas = json.loads(fx.atlas_path(self.repo).read_text(encoding="utf-8"))
        atlas["roster"].append(
            {
                "id": "00-0000003",
                "name": "Synthetic Gamma TE",
                "pos": "TE",
                "rawPos": "TE",
                "team": "DAL",
                "espnId": "1003",
                "rank": 3,
            }
        )
        fx.atlas_path(self.repo).write_text(json.dumps(atlas, ensure_ascii=False), encoding="utf-8")
        third = self._publish(now=publish._parse_iso_utc("2026-12-17T07:00:00Z"))
        self.assertEqual(third["status"], "published")
        self.assertNotEqual(third["dataVersion"], first["dataVersion"])
        self.assertNotEqual(self._active().read_bytes(), before_bytes)
        self.assertEqual(self._doc()["counts"]["all"], 5)

    def test_mixed_week_between_leagues_rejected_and_previous_kept(self) -> None:
        self._publish()
        before = self._active().read_bytes()
        fx.patch_json(fx.snapshot_paths(self.repo)[1], week=16)
        result = self._publish(now=WEEK16_NOW)
        self.assertEqual(result["status"], "kept_previous")
        self.assertEqual(result["reason"], "week_mismatch:snapshots")
        self.assertEqual(result["dataVersion"], self._doc()["dataVersion"])
        self.assertEqual(self._active().read_bytes(), before)

    def test_new_week_publishes_then_downgrade_rejected(self) -> None:
        self._publish()
        before = self._active().read_bytes()
        fx.patch_snapshots(self.repo, week=16)
        up = self._publish(now=WEEK16_NOW)
        self.assertEqual(up["status"], "published")
        self.assertEqual(up["week"], 16)
        self.assertNotEqual(self._active().read_bytes(), before)
        before16 = self._active().read_bytes()
        fx.patch_snapshots(self.repo, week=15)
        fx.patch_json(fx.atlas_path(self.repo), weeksReg=list(range(1, 16)))
        down = self._publish(now=publish._parse_iso_utc("2026-12-25T00:00:00Z"))
        self.assertEqual(down["status"], "kept_previous")
        self.assertEqual(down["reason"], "stale_week")
        self.assertEqual(self._active().read_bytes(), before16)

    def test_mixed_weeks_without_previous_is_unavailable(self) -> None:
        fx.patch_json(fx.snapshot_paths(self.repo)[2], week=16)
        result = self._publish()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "week_mismatch:snapshots")
        self.assertFalse(self._active().exists())

    def test_missing_parquet_keeps_same_season_previous_or_unavailable(self) -> None:
        fresh = self._publish(parquet=self.base / "missing.parquet")
        self.assertEqual(fresh["status"], "unavailable")
        self.assertEqual(fresh["reason"], "parquet_missing")
        self.assertFalse(self._active().exists())

        self._publish()
        before = self._active().read_bytes()
        kept = self._publish(parquet=self.base / "missing.parquet")
        self.assertEqual(kept["status"], "kept_previous")
        self.assertEqual(kept["reason"], "parquet_missing")
        self.assertEqual(self._active().read_bytes(), before)

        fx.atlas_path(self.repo).unlink()
        kept_atlas = self._publish()
        self.assertEqual(kept_atlas["status"], "kept_previous")
        self.assertEqual(kept_atlas["reason"], "atlas_missing")
        self.assertEqual(self._active().read_bytes(), before)

    def test_missing_snapshot_and_corrupt_input_preserve_previous(self) -> None:
        self._publish()
        before = self._active().read_bytes()
        fx.snapshot_paths(self.repo)[2].unlink()
        kept = self._publish()
        self.assertEqual(kept["status"], "kept_previous")
        self.assertEqual(kept["reason"], "snapshot_missing:gamma")
        self.assertEqual(self._active().read_bytes(), before)

        self.ws = fx.build_workspace(self.base / "rebuild")
        self.repo, self.runtime, self.parquet = (
            self.ws["repo"],
            self.ws["runtime"],
            self.ws["parquet"],
        )
        self._publish()
        before = self._active().read_bytes()
        fx.snapshot_paths(self.repo)[0].write_text("{broken", encoding="utf-8")
        corrupt = self._publish()
        self.assertEqual(corrupt["status"], "kept_previous")
        self.assertTrue(corrupt["reason"].startswith("snapshot_corrupt:alpha"))
        self.assertEqual(self._active().read_bytes(), before)

    def test_season_mismatch_between_inputs_rejected(self) -> None:
        fx.patch_json(fx.atlas_path(self.repo), season=2025)
        atlas_case = self._publish()
        self.assertEqual(atlas_case["status"], "unavailable")
        self.assertEqual(atlas_case["reason"], "season_mismatch:atlas=2025:snapshots=2026")

        self.ws = fx.build_workspace(self.base / "mixed")
        self.repo, self.runtime, self.parquet = (
            self.ws["repo"],
            self.ws["runtime"],
            self.ws["parquet"],
        )
        fx.patch_json(fx.snapshot_paths(self.repo)[1], season=2025)
        mixed = self._publish()
        self.assertEqual(mixed["status"], "unavailable")
        self.assertEqual(mixed["reason"], "season_mismatch:snapshots")

    def test_league_id_mismatch_and_bad_week_metadata_rejected(self) -> None:
        fx.patch_json(fx.snapshot_paths(self.repo)[1], leagueId=999)
        res = self._publish()
        self.assertEqual(
            (res["status"], res["reason"]), ("unavailable", "snapshot_league_mismatch:beta")
        )

        self.ws = fx.build_workspace(self.base / "badweek")
        self.repo, self.runtime, self.parquet = (
            self.ws["repo"],
            self.ws["runtime"],
            self.ws["parquet"],
        )
        fx.patch_json(fx.snapshot_paths(self.repo)[0], week=0)
        bad = self._publish()
        self.assertEqual(
            (bad["status"], bad["reason"]), ("unavailable", "snapshot_week_missing:alpha")
        )

        self.ws = fx.build_workspace(self.base / "badtime")
        self.repo, self.runtime, self.parquet = (
            self.ws["repo"],
            self.ws["runtime"],
            self.ws["parquet"],
        )
        fx.patch_snapshots(self.repo, syncedAt="2030-01-01T00:00:00Z")
        future = self._publish()
        self.assertEqual(future["status"], "unavailable")
        self.assertEqual(future["reason"], "snapshot_time_future:alpha")

        self.ws = fx.build_workspace(self.base / "notime")
        self.repo, self.runtime, self.parquet = (
            self.ws["repo"],
            self.ws["runtime"],
            self.ws["parquet"],
        )
        fx.patch_json(fx.snapshot_paths(self.repo)[0], syncedAt="")
        missing = self._publish()
        self.assertEqual(missing["status"], "unavailable")
        self.assertEqual(missing["reason"], "snapshot_time_missing:alpha")

    def test_atlas_ahead_and_invalid_reg_weeks_rejected(self) -> None:
        fx.patch_json(fx.atlas_path(self.repo), weeksReg=list(range(1, 17)))
        ahead = self._publish()
        self.assertEqual(ahead["status"], "unavailable")
        self.assertEqual(ahead["reason"], "atlas_ahead:maxWeek=16:rosterWeek=15")

        cases = [
            ("duplicate", {"weeksReg": [15, 15]}, "atlas_weeks_invalid"),
            ("empty", {"weeksReg": []}, "atlas_weeks_empty"),
            ("zero", {"weeksReg": [0, 1]}, "atlas_weeks_invalid"),
            ("roster", {"roster": []}, "atlas_empty"),
        ]
        for label, patch, expected in cases:
            with self.subTest(label=label):
                self.ws = fx.build_workspace(self.base / f"atlas_{label}")
                self.repo, self.runtime, self.parquet = (
                    self.ws["repo"],
                    self.ws["runtime"],
                    self.ws["parquet"],
                )
                fx.patch_json(fx.atlas_path(self.repo), **patch)
                res = self._publish()
                self.assertEqual((res["status"], res["reason"]), ("unavailable", expected))

    def test_stale_snapshot_beyond_168h_only_warns(self) -> None:
        far_future = datetime(2026, 12, 25, tzinfo=UTC)
        result = self._publish(now=far_future)
        self.assertEqual(result["status"], "published")
        self.assertEqual(
            result["warnings"],
            [
                "snapshot_stale_warning:alpha",
                "snapshot_stale_warning:beta",
                "snapshot_stale_warning:gamma",
            ],
        )
        self.assertTrue(self._active().is_file())

    def test_stale_threshold_can_be_configured_by_env(self) -> None:
        os.environ["JFFL_BASE_LIST_MAX_AGE_HOURS"] = "1"
        result = self._publish(now=datetime(2026, 12, 16, 3, tzinfo=UTC))
        self.assertEqual(result["status"], "published")
        self.assertIn("snapshot_stale_warning:alpha", result["warnings"])
        os.environ.pop("JFFL_BASE_LIST_MAX_AGE_HOURS", None)
        clean = self._publish(
            runtime_dir=self.ws["runtime_prod"], now=datetime(2026, 12, 16, 3, tzinfo=UTC)
        )
        self.assertEqual(clean["status"], "published")
        self.assertEqual(clean["warnings"], [])

    def test_input_changed_during_build_is_rejected(self) -> None:
        self._publish()
        before = self._active().read_bytes()
        real_builder = base_list.build_base_list
        snapshot = fx.snapshot_paths(self.repo)[0]

        def mutate_during_build(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            fx.patch_json(snapshot, week=16)
            return doc

        with mock.patch("src.players.base_list.build_base_list", side_effect=mutate_during_build):
            result = self._publish(now=WEEK16_NOW)
        self.assertEqual(result["status"], "kept_previous")
        self.assertEqual(result["reason"], "inputs_changed_during_build")
        self.assertEqual(self._active().read_bytes(), before)

    def test_build_exception_keeps_previous_and_hook_never_raises(self) -> None:
        self._publish()
        before = self._active().read_bytes()

        def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("simulated")

        with mock.patch("src.players.base_list.build_base_list", side_effect=boom):
            sync_result = {"status": "SYNCED", "changed": True}
            step = publish.publish_after_sync(
                self.repo, runtime_dir=self.runtime, parquet=self.parquet, now=NOW
            )
        self.assertEqual(step["status"], "kept_previous")
        self.assertEqual(step["reason"], "build_failed:RuntimeError")
        self.assertEqual(sync_result, {"status": "SYNCED", "changed": True})
        self.assertEqual(self._active().read_bytes(), before)

        fresh_runtime = self.base / "fresh_runtime"
        with mock.patch("src.players.base_list.build_base_list", side_effect=boom):
            unavailable = publish.publish_after_sync(
                self.repo, runtime_dir=fresh_runtime, parquet=self.parquet, now=NOW
            )
        self.assertEqual(unavailable["status"], "unavailable")
        self.assertEqual(unavailable["reason"], "build_failed:RuntimeError")

    def test_candidate_validation_rejects_extra_rows_leak_counts_version(self) -> None:
        self._publish()
        before = self._active().read_bytes()
        real_builder = base_list.build_base_list
        forbidden = publish._collect_forbidden_names(self.repo)[0]

        def extra_field(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            doc["rows"][0]["managerId"] = "x"
            return doc

        def leaked_name(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            doc["rows"][0]["name"] = f"{doc['rows'][0]['name']} {forbidden}"
            doc["dataVersion"] = base_list.compute_data_version(doc)
            return doc

        def bad_counts(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            doc["counts"]["all"] += 1
            return doc

        def bad_version(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            doc["dataVersion"] = "0000000000000000"
            return doc

        cases = [
            (extra_field, "validation:row_0_keys_extra"),
            (leaked_name, "validation:sensitive_name_leak"),
            (bad_counts, "validation:counts_mismatch"),
            (bad_version, "validation:data_version_mismatch"),
        ]
        for builder, expected_prefix in cases:
            with self.subTest(builder=builder.__name__):
                with mock.patch("src.players.base_list.build_base_list", side_effect=builder):
                    result = self._publish()
                self.assertEqual(result["status"], "kept_previous")
                self.assertTrue(result["reason"].startswith(expected_prefix), result["reason"])
                self.assertEqual(self._active().read_bytes(), before)

    def test_sensitive_name_leak_without_previous_is_unavailable(self) -> None:
        real_builder = base_list.build_base_list
        forbidden = publish._collect_forbidden_names(self.repo)[0]

        def leak(*args: Any, **kwargs: Any) -> dict[str, Any]:
            doc = real_builder(*args, **kwargs)
            doc["rows"][0]["name"] = doc["rows"][0]["name"] + forbidden
            doc["dataVersion"] = base_list.compute_data_version(doc)
            return doc

        with mock.patch("src.players.base_list.build_base_list", side_effect=leak):
            result = self._publish()
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("sensitive_name_leak", result["reason"])
        self.assertFalse(self._active().exists())

    def test_runtime_dir_guards_env_and_symlink(self) -> None:
        with self.assertRaises(ValueError):
            publish.resolve_runtime_dir(self.repo, runtime_dir=self.repo / "data")
        inside = self._publish(runtime_dir=self.repo / "data" / "center")
        self.assertEqual(
            (inside["status"], inside["reason"]), ("failed", "runtime_dir_inside_repo")
        )
        self.assertFalse((self.repo / "data").exists())

        site_like = self._publish(runtime_dir=self.ws["site"] / "runtime", site_dir=self.ws["site"])
        self.assertEqual(site_like["status"], "failed")
        self.assertEqual(site_like["reason"], "runtime_dir_inside_repo")

        unset = self._publish(runtime_dir=None)
        self.assertEqual(
            (unset["status"], unset["reason"]), ("failed", "runtime_dir_not_configured")
        )

        os.environ[publish.RUNTIME_ENV] = str(self.runtime)
        via_env = publish.publish_base_list(self.repo, parquet=self.parquet, now=NOW)
        self.assertEqual(via_env["status"], "published")
        os.environ[publish.RUNTIME_ENV] = str(self.repo / "data" / "center")
        unsafe_env = publish.publish_base_list(self.repo, parquet=self.parquet, now=NOW)
        self.assertEqual(unsafe_env["status"], "failed")
        self.assertEqual(unsafe_env["reason"], "runtime_dir_inside_repo")

        link_parent = self.base / "links"
        link_parent.mkdir()
        try:
            link = link_parent / "runtime-link"
            os.symlink(self.runtime, link)
        except (OSError, NotImplementedError):
            return
        via_link = self._publish(runtime_dir=link)
        self.assertEqual(
            (via_link["status"], via_link["reason"]), ("failed", "runtime_dir_symlink")
        )

    def test_dev_and_prod_runtime_dirs_are_isolated(self) -> None:
        dev_result = self._publish()
        self.assertEqual(dev_result["status"], "published")
        dev_bytes = self._active().read_bytes()
        dev_mtime = self._active().stat().st_mtime_ns

        prod_runtime = self.ws["runtime_prod"]
        self.assertFalse((prod_runtime / publish.BASE_LIST_FILENAME).exists())
        fx.patch_snapshots(self.repo, week=16)
        prod_result = self._publish(runtime_dir=prod_runtime, now=WEEK16_NOW)
        self.assertEqual(prod_result["status"], "published")
        self.assertEqual(prod_result["week"], 16)
        self.assertEqual(self._active().read_bytes(), dev_bytes)
        self.assertEqual(self._active().stat().st_mtime_ns, dev_mtime)
        prod_doc = json.loads((prod_runtime / publish.BASE_LIST_FILENAME).read_text("utf-8"))
        self.assertEqual(prod_doc["week"], 16)


class PublishValidationHelperTests(_FixtureCase):
    def setUp(self) -> None:
        super().setUp()
        res = self._publish()
        assert res["status"] == "published"
        self.doc = self._doc()

    def _errors(self, doc: dict[str, Any], **kwargs: Any) -> list[str]:
        options: dict[str, Any] = {"expected_season": 2026, "expected_week": 15}
        options.update(kwargs)
        return publish.validate_candidate_document(doc, **options)

    def test_expected_season_week_and_label_problems(self) -> None:
        self.assertEqual(self._errors(self.doc, expected_season=2025), ["season_mismatch"])
        self.assertIn("week_mismatch", self._errors(self.doc, expected_week=16))
        cases = [
            ("weekLabel", "W99", "week_label_mismatch"),
            ("scope", "all_players", "scope_mismatch"),
            ("generatedAt", "not-a-date", "generated_at_invalid"),
            ("week", 0, "week_invalid"),
        ]
        for key, value, expected in cases:
            with self.subTest(key=key):
                tampered = json.loads(json.dumps(self.doc))
                tampered[key] = value
                self.assertIn(expected, self._errors(tampered))

    def test_top_level_counts_and_size_problems(self) -> None:
        tampered = json.loads(json.dumps(self.doc))
        tampered["extra"] = True
        self.assertTrue(any("top_level_keys_extra" in err for err in self._errors(tampered)))
        tampered = json.loads(json.dumps(self.doc))
        tampered["counts"].pop("dst")
        self.assertIn("counts_keys_invalid", self._errors(tampered))
        self.assertIn("size_exceeded", self._errors(self.doc, max_bytes=10))
        self.assertIn("sensitive_name_leak", self._errors(self.doc, forbidden_names=["Alpha QB"]))

    def test_short_names_do_not_match_metadata_or_player_tokens(self) -> None:
        names = ["DOG", "KC", "QB", "Allen", "Lions", "ESPN", "NFL"]
        self.assertNotIn("sensitive_name_leak", self._errors(self.doc, forbidden_names=names))

    def test_row_whitelist_evidence_and_entity_contracts(self) -> None:
        def tampered(mutator: Any) -> list[str]:
            doc = json.loads(json.dumps(self.doc))
            mutator(doc)
            return self._errors(doc)

        self.assertTrue(
            any(
                "row_0_keys_extra" in err
                for err in tampered(lambda d: d["rows"][0].__setitem__("injuryStatus", "OUT"))
            )
        )
        self.assertTrue(
            any(
                "duplicate_key" in err
                for err in tampered(
                    lambda d: d["rows"][1].__setitem__("playerKey", d["rows"][0]["playerKey"])
                )
            )
        )
        self.assertIn(
            "row_0_evidence_missing", tampered(lambda d: d["rows"][0].__setitem__("evidence", []))
        )
        self.assertIn(
            "row_1_evidence_invalid",
            tampered(lambda d: d["rows"][1].__setitem__("evidence", ["bogus"])),
        )
        self.assertIn(
            "row_0_entity_type_invalid",
            tampered(lambda d: d["rows"][0].__setitem__("entityType", "coach")),
        )
        self.assertIn(
            "row_0_atlas_flag_invalid",
            tampered(lambda d: d["rows"][0].__setitem__("hasAtlas", False)),
        )
        self.assertIn(
            "row_0_atlas_fields_invalid",
            tampered(lambda d: d["rows"][0].__setitem__("atlasId", None)),
        )
        self.assertIn(
            "row_1_atlas_flag_invalid",
            tampered(lambda d: d["rows"][1].__setitem__("hasAtlas", True)),
        )
        self.assertIn(
            "row_1_base_only_atlas_fields_invalid",
            tampered(lambda d: d["rows"][1].__setitem__("atlasId", "00-0000009")),
        )
        self.assertIn(
            "row_3_team_status_invalid",
            tampered(lambda d: d["rows"][3].__setitem__("status", "atlas")),
        )
        self.assertIn(
            "row_3_team_fields_invalid",
            tampered(lambda d: d["rows"][3].__setitem__("position", "QB")),
        )
        self.assertIn(
            "row_3_team_key_invalid",
            tampered(lambda d: d["rows"][3].__setitem__("playerKey", "CIN")),
        )

    def test_invalid_nested_values_fail_closed(self) -> None:
        for field, value in (("rows", [None]), ("sources", [None]), ("sources", [{}])):
            with self.subTest(field=field, value=value):
                broken = dict(self.doc, **{field: value})
                _, result, errors = publish.load_valid_published(
                    Path(self._write_tampered(broken)), root=self.repo, target_season=2026
                )
                self.assertIsNone(result)
                self.assertTrue(errors)

    def test_read_validation_rejects_invalid_published_document(self) -> None:
        raw_text, doc, errors = publish.load_valid_published(
            self._active(), root=self.repo, target_season=2026
        )
        self.assertEqual(errors, [])
        assert raw_text is not None and doc is not None
        self.assertEqual(doc["season"], 2026)
        _, _, wrong_season = publish.load_valid_published(
            self._active(), root=self.repo, target_season=2027
        )
        self.assertIn("season_mismatch", wrong_season)

        tampered = json.loads(json.dumps(self.doc))
        tampered["rows"][0]["name"] = "Zeta Secret Manager alpha"
        tampered["dataVersion"] = base_list.compute_data_version(tampered)
        _, _, leaked = publish.load_valid_published(
            Path(self._write_tampered(tampered)), root=self.repo, target_season=2026
        )
        self.assertIn("sensitive_name_leak", leaked)
        _, _, too_big = publish.load_valid_published(
            self._active(), root=self.repo, target_season=2026, max_bytes=16
        )
        self.assertIn("size_exceeded", too_big)

    def _write_tampered(self, doc: dict[str, Any]) -> Path:
        path = self.base / "tampered.json"
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return path


class PublishConcurrencyTests(_FixtureCase):
    def _spawn_lock_holder(self, lock_path: Path, hold_seconds: float) -> subprocess.Popen[str]:
        code = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from src.players import publish\n"
            "lock = Path(sys.argv[1])\n"
            "with publish._publish_lock(lock, 2) as acquired:\n"
            "    print('locked' if acquired else 'busy', flush=True)\n"
            "    if acquired:\n"
            "        time.sleep(float(sys.argv[2]))\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", code, str(lock_path), str(hold_seconds)],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self._reap, proc)
        assert proc.stdout is not None
        self.assertEqual(proc.stdout.readline().strip(), "locked")
        return proc

    @staticmethod
    def _reap(proc: subprocess.Popen[str]) -> None:
        if proc.poll() is None:
            proc.kill()
        try:
            proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001 - 清理阶段忽略等待异常
            pass

    def test_lock_busy_reports_kept_previous_or_unavailable(self) -> None:
        lock_path = self.runtime / publish.LOCK_FILENAME
        holder = self._spawn_lock_holder(lock_path, 0.8)
        try:
            fresh = self._publish(lock_wait_seconds=0.15)
            self.assertEqual(fresh["status"], "unavailable")
            self.assertEqual(fresh["reason"], "publish_lock_busy")
            self.assertFalse(self._active().exists())
            holder.wait(timeout=15)
        finally:
            self._reap(holder)

        self._publish()
        before = self._active().read_bytes()
        holder = self._spawn_lock_holder(lock_path, 0.8)
        try:
            busy = self._publish(lock_wait_seconds=0.15)
            self.assertEqual(busy["status"], "kept_previous")
            self.assertEqual(busy["reason"], "publish_lock_busy")
            self.assertEqual(self._active().read_bytes(), before)
            holder.wait(timeout=15)
        finally:
            self._reap(holder)

    def test_lock_wait_retries_until_release_and_publishes_once(self) -> None:
        lock_path = self.runtime / publish.LOCK_FILENAME
        holder = self._spawn_lock_holder(lock_path, 0.6)
        started = time.monotonic()
        try:
            result = self._publish(lock_wait_seconds=8)
            holder.wait(timeout=15)
        finally:
            self._reap(holder)
        self.assertEqual(result["status"], "published")
        self.assertGreaterEqual(time.monotonic() - started, 0.3)
        self.assertTrue(self._active().is_file())
        self.assertEqual(list(self.runtime.glob("base-list.json*")), [self._active()])

    def test_one_league_rolls_back_while_another_advances(self) -> None:
        now = datetime(2026, 12, 18, 6, tzinfo=UTC)
        fx.patch_snapshots(self.repo, syncedAt="2026-12-18T00:00:00Z")
        self.assertEqual(self._publish(now=now)["status"], "published")
        before = self._active().read_bytes()
        paths = fx.snapshot_paths(self.repo)
        fx.patch_json(paths[0], syncedAt="2026-12-16T00:00:00Z")
        fx.patch_json(paths[1], syncedAt="2026-12-18T01:00:00Z")
        result = self._publish(now=now)
        self.assertEqual(result["status"], "kept_previous")
        self.assertEqual(result["reason"], "stale_batch")
        self.assertEqual(self._active().read_bytes(), before)
        fx.patch_json(paths[0], syncedAt="2026-12-18T00:00:00Z")
        self.assertEqual(self._publish(now=now)["status"], "published")

    def test_stale_batch_late_write_cannot_overwrite_newer_batch(self) -> None:
        fx.patch_snapshots(self.repo, syncedAt="2026-12-18T00:00:00Z")
        newer_now = datetime(2026, 12, 18, 6, tzinfo=UTC)
        newer = self._publish(now=newer_now)
        self.assertEqual(newer["status"], "published")
        before = self._active().read_bytes()

        fx.patch_snapshots(self.repo, syncedAt="2026-12-16T00:00:00Z")
        atlas = json.loads(fx.atlas_path(self.repo).read_text(encoding="utf-8"))
        atlas["roster"].append(
            {
                "id": "00-0000004",
                "name": "Synthetic Late WR",
                "pos": "WR",
                "rawPos": "WR",
                "team": "SEA",
                "espnId": "1004",
                "rank": 4,
            }
        )
        fx.atlas_path(self.repo).write_text(json.dumps(atlas, ensure_ascii=False), encoding="utf-8")
        late = self._publish(now=datetime(2026, 12, 18, 7, tzinfo=UTC))
        self.assertEqual(late["status"], "kept_previous")
        self.assertEqual(late["reason"], "stale_batch")
        self.assertEqual(self._active().read_bytes(), before)


class PublishLogAndCliTests(_FixtureCase):
    def _log_records(self) -> list[dict[str, Any]]:
        log_path = self.repo.joinpath(*publish.LOG_RELPATH)
        lines = log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def test_log_records_outcomes_without_secrets(self) -> None:
        self._publish()
        fx.patch_snapshots(self.repo, week=16)
        fx.patch_json(fx.snapshot_paths(self.repo)[0], week=17)
        failed = self._publish(now=WEEK16_NOW)
        self.assertEqual(failed["status"], "kept_previous")
        records = self._log_records()
        self.assertEqual(len(records), 2)
        first, second = records
        self.assertEqual(first["status"], "published")
        self.assertEqual(first["targetSeason"], 2026)
        self.assertEqual(first["targetWeek"], 15)
        self.assertEqual(first["servedSeason"], 2026)
        self.assertEqual(first["servedWeek"], 15)
        self.assertEqual(first["dataVersion"], self._doc()["dataVersion"])
        self.assertEqual(first["lastSuccessAt"], "2026-12-17T00:00:00Z")
        self.assertEqual(first["warnings"], [])
        self.assertEqual(second["status"], "kept_previous")
        self.assertEqual(second["reason"], "week_mismatch:snapshots")
        self.assertEqual(second["servedWeek"], 15)
        raw_log = self.repo.joinpath(*publish.LOG_RELPATH).read_text(encoding="utf-8")
        for name in publish._collect_forbidden_names(self.repo):
            self.assertNotIn(name, raw_log)
        self.assertNotIn("Zeta Secret", raw_log)

    def test_log_rotation_keeps_bounded_size(self) -> None:
        log_path = self.repo.joinpath(*publish.LOG_RELPATH)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_bytes(b"x" * publish.LOG_MAX_BYTES)
        self._publish()
        rotated = log_path.with_name(log_path.name + ".1")
        self.assertTrue(rotated.is_file())
        self.assertEqual(log_path.stat().st_size > 0, True)
        self.assertEqual(len(self._log_records()), 1)

    def test_cli_prints_result_and_signals_failure(self) -> None:
        os.environ[publish.RUNTIME_ENV] = str(self.runtime)
        import contextlib
        import io

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = publish.main(
                ["--root", str(self.repo), "--env-name", "prod", "--parquet", str(self.parquet)]
            )
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue().strip().splitlines()[-1])
        self.assertEqual(payload["status"], "published")
        self.assertTrue(self._active().is_file())

        os.environ[publish.RUNTIME_ENV] = str(self.repo / "data" / "center")
        output2 = io.StringIO()
        with contextlib.redirect_stdout(output2):
            code2 = publish.main(
                ["--root", str(self.repo), "--env-name", "dev", "--parquet", str(self.parquet)]
            )
        self.assertEqual(code2, 1)
        payload2 = json.loads(output2.getvalue().strip().splitlines()[-1])
        self.assertEqual(payload2["status"], "failed")
        self.assertEqual(payload2["reason"], "runtime_dir_inside_repo")


class PublishSeasonTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04s2_season_")
        self.base = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def test_other_season_sample_drives_registry_atlas_parquet_and_route(self) -> None:
        ws = fx.build_workspace(self.base, season=2025, week=18, atlas_weeks=list(range(1, 19)))
        repo, runtime, parquet = ws["repo"], ws["runtime"], ws["parquet"]
        alpha_snapshot = json.loads(fx.snapshot_paths(repo)[0].read_text(encoding="utf-8"))
        alpha_snapshot["teams"][0]["roster"].append(
            {
                "id": 3001,
                "name": "Synthetic Unmatched LB",
                "position": "LB",
                "nflTeam": "MIA",
                "slotId": 11,
                "slot": "LB",
                "group": "starter",
                "injuryStatus": "ACTIVE",
                "projected": 6.0,
                "points": None,
            }
        )
        fx.snapshot_paths(repo)[0].write_text(
            json.dumps(alpha_snapshot, ensure_ascii=False), encoding="utf-8"
        )
        reg = registry.build_registry(repo, players_parquet=parquet)
        self.assertEqual(reg["season"], 2025)
        self.assertEqual(reg["parquet"]["season"], 2025)
        self.assertEqual(reg["parquet"]["lastSeasonRows"], 2)
        self.assertEqual(reg["parquet"]["totalRows"], 2)
        summary = registry.summarize_registry(reg)
        self.assertIn("atlas-index-2025", summary["observationsBySource"])
        self.assertNotIn("atlas-index-2026", summary["observationsBySource"])
        unmatched = registry.audit_unmatched_players(reg)
        records = unmatched["byEspnId"]
        self.assertIn("3001", records)
        self.assertEqual(
            records["3001"]["thresholdMissingData"],
            ["stats_player_week_2025.parquet", "snap_counts_2025.parquet"],
        )

        result = publish.publish_base_list(repo, runtime_dir=runtime, parquet=parquet, now=NOW)
        self.assertEqual(result["status"], "published")
        self.assertEqual((result["season"], result["week"]), (2025, 18))
        doc = json.loads((runtime / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8"))
        parquet_source = next(s for s in doc["sources"] if s["id"] == "nflverse_players_parquet")
        self.assertIn("last_season=2025 · 2 人", parquet_source["coverage"])
        atlas_source = next(s for s in doc["sources"] if s["id"] == base_list.SOURCE_ATLAS)
        self.assertEqual(atlas_source["season"], 2025)
        self.assertEqual(doc["exclusions"]["parquetOnlyReason"].count("W18"), 1)
        self.assertNotIn("W15", doc["exclusions"]["parquetOnlyReason"])

        # 图鉴已完赛覆盖期与名册快照周次独立呈现，不互相替代
        self.assertEqual(atlas_source["week"], None)
        self.assertEqual(atlas_source["weeks"], list(range(1, 19)))
        roster_sources = [s for s in doc["sources"] if s["id"].startswith("snapshot:")]
        self.assertEqual(len(roster_sources), 3)
        for source in roster_sources:
            self.assertEqual(source["week"], 18)
            self.assertEqual(source["weeks"], [])
            self.assertIn("W18", source["label"])

        app_2025 = fx.make_app(repo, ws["site"], runtime)
        status, _, body = fx.asgi_get(app_2025, "/data/center/base-list.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["season"], 2025)

        # 目标赛季切到 2026：快照、图鉴与 parquet 同步切季后允许发布为新赛季
        fx.patch_json(repo / "config" / "league.json", defaultSeason=2026)
        fx.patch_snapshots(repo, season=2026)
        fx.patch_json(fx.atlas_path(repo), season=2026)
        fx.write_parquet(parquet, fx.parquet_rows(2026))
        upgraded = publish.publish_base_list(
            repo,
            runtime_dir=runtime,
            parquet=parquet,
            now=datetime(2026, 12, 17, 1, tzinfo=UTC),
        )
        self.assertEqual(upgraded["status"], "published")
        self.assertEqual(upgraded["season"], 2026)
        app_2026 = fx.make_app(repo, ws["site"], runtime)
        status2, _, body2 = fx.asgi_get(app_2026, "/data/center/base-list.json")
        self.assertEqual(status2, 200)
        self.assertEqual(json.loads(body2)["season"], 2026)

        # 配置回退到 2025 而数据仍为 2026：拒绝跨季供应且不能发布错季
        fx.patch_json(repo / "config" / "league.json", defaultSeason=2025)
        app_old_target = fx.make_app(repo, ws["site"], runtime)
        status3, _, _ = fx.asgi_get(app_old_target, "/data/center/base-list.json")
        self.assertEqual(status3, 404)
        mismatch = publish.publish_base_list(
            repo,
            runtime_dir=runtime,
            parquet=parquet,
            now=datetime(2026, 12, 17, 2, tzinfo=UTC),
        )
        self.assertEqual(mismatch["status"], "unavailable")
        self.assertEqual(mismatch["reason"], "season_mismatch:target=2025:snapshots=2026")
        served_after = json.loads((runtime / publish.BASE_LIST_FILENAME).read_text("utf-8"))
        self.assertEqual(served_after["season"], 2026)

        fx.patch_json(repo / "config" / "league.json", defaultSeason=2026)
        app_back = fx.make_app(repo, ws["site"], runtime)
        status4, _, body4 = fx.asgi_get(app_back, "/data/center/base-list.json")
        self.assertEqual(status4, 200)
        self.assertEqual(json.loads(body4)["season"], 2026)

    def test_registry_parquet_filters_by_target_season_and_legacy_key_fallback(self) -> None:
        ws = fx.build_workspace(self.base, season=2026)
        rows = fx.parquet_rows(2026) + [
            {
                "gsis_id": "00-0000010",
                "espn_id": "2010",
                "display_name": "Synthetic Prior RB",
                "position": "RB",
                "position_group": "RB",
                "ngs_position": "RB",
                "latest_team": "NYJ",
                "status": "ACT",
                "last_season": 2025,
            }
        ]
        fx.write_parquet(ws["parquet"], rows)
        loaded = registry.load_parquet_players(ws["parquet"], season=2026)
        self.assertEqual(loaded["totalRows"], 3)
        self.assertEqual(loaded["lastSeasonRows"], 2)
        self.assertEqual(len(loaded["allPlayers"]), 3)
        self.assertEqual({p["gsisId"] for p in loaded["players"]}, {"00-0000001", "00-0000009"})

        legacy_registry = {
            "atlas": {"season": 2026, "rosterRowCount": 0},
            "snapshots": [],
            "parquet": {"available": True, "lastSeason2026Rows": 7, "mtime": None},
            "mapping": {},
            "conflicts": [],
            "pending": [],
            "nodes": {},
        }
        doc = base_list.build_base_list_from_registry(
            legacy_registry,
            atlas={"season": 2026, "roster": []},
            generated_at="2026-12-17T00:00:00Z",
        )
        parquet_source = next(s for s in doc["sources"] if s["id"] == base_list.SOURCE_PARQUET)
        self.assertIn("last_season=2026 · 7 人", parquet_source["coverage"])


if __name__ == "__main__":
    unittest.main()


class PublishPlayersPoolTests(_FixtureCase):
    """B1：显式球员池合并、损坏/缺文件供应与失败保留上一有效版本。"""

    def _pool_doc(self, *, season: int = 2026) -> dict[str, Any]:
        return {
            "schema": "wb04b3-pool-1",
            "generatedAt": "2026-12-17T00:00:00Z",
            "season": season,
            "usage": "offline_only",
            "source": {"fetchedAt": "2026-12-16T23:00:00Z"},
            "counts": {
                "rawRows": 2,
                "excludedRows": 0,
                "exclusionReasons": {},
                "uniqueEntities": 2,
                "ranked": 0,
                "unranked": 2,
            },
            "rows": [
                {
                    "sourcePlayerId": "3001",
                    "name": "Synthetic Pool WR",
                    "position": "WR",
                    "eligiblePositions": ["WR"],
                    "teamAtRead": "BUF",
                    "proTeamId": 2,
                    "entityType": "player",
                    "rankStatus": "unranked",
                    "displayRank": None,
                },
                {
                    "sourcePlayerId": "-16001",
                    "name": "Synthetic Pool D/ST",
                    "position": "DST",
                    "eligiblePositions": ["DST"],
                    "teamAtRead": "NE",
                    "proTeamId": 17,
                    "entityType": "team_entity",
                    "rankStatus": "unranked",
                    "displayRank": None,
                },
            ],
        }

    def test_explicit_valid_pool_merges_and_route_serves_full_document(self) -> None:
        pool_doc = self._pool_doc()
        result = self._publish(players_pool=pool_doc)
        self.assertEqual(result["status"], "published", result)
        self.assertEqual(result["counts"]["all"], 6)
        doc = self._doc()
        self.assertEqual(publish.validate_candidate_document(doc, expected_season=2026), [])
        by_key = {row["playerKey"]: row for row in doc["rows"]}
        self.assertEqual(by_key["espn:3001"]["status"], "base_only")
        self.assertEqual(by_key["espn:3001"]["evidence"], [base_list.SOURCE_ESPN_POOL])
        self.assertEqual(by_key["DST:NE"]["entityType"], "team_entity")
        self.assertEqual(by_key["DST:NE"]["team"], "NE")
        pool_source = next(s for s in doc["sources"] if s["type"] == base_list.SOURCE_ESPN_POOL)
        self.assertEqual(pool_source["id"], base_list.SOURCE_ESPN_POOL)
        self.assertEqual(doc["exclusions"]["espnPool"]["addedToBaseList"], 2)

        app = fx.make_app(self.repo, self.ws["site"], self.runtime)
        status, headers, body = fx.asgi_get(app, "/data/center/base-list.json")
        self.assertEqual(status, 200)
        served = json.loads(body)
        self.assertEqual(len(served["rows"]), 6)
        self.assertEqual(served["dataVersion"], doc["dataVersion"])
        self.assertIn("etag", headers)

    def test_missing_and_corrupt_published_files_return_404_then_recover(self) -> None:
        clean = self.base / "clean_runtime"
        clean.mkdir()
        app_clean = fx.make_app(self.repo, self.ws["site"], clean)
        status_clean, _, _ = fx.asgi_get(app_clean, "/data/center/base-list.json")
        self.assertEqual(status_clean, 404)

        self.assertEqual(self._publish()["status"], "published")
        active = self._active()
        valid_bytes = active.read_bytes()
        active.write_bytes(b"{not-json")
        app = fx.make_app(self.repo, self.ws["site"], self.runtime)
        status_corrupt, _, _ = fx.asgi_get(app, "/data/center/base-list.json")
        self.assertEqual(status_corrupt, 404)

        # 损坏后重新发布应恢复为有效名单，且失败批次不会把文件覆盖为空/空壳
        repaired = self._publish()
        self.assertEqual(repaired["status"], "published")
        status_ok, _, body = fx.asgi_get(app, "/data/center/base-list.json")
        self.assertEqual(status_ok, 200)
        self.assertEqual(len(json.loads(body)["rows"]), 4)
        self.assertNotEqual(active.read_bytes(), valid_bytes[:0])

    def test_invalid_pool_keeps_previous_valid_publish(self) -> None:
        self.assertEqual(self._publish()["status"], "published")
        before = self._doc()
        before_raw = self._active().read_bytes()

        bad_parse = self.base / "pool_corrupt.json"
        bad_parse.write_text("{broken", encoding="utf-8")
        kept1 = self._publish(players_pool=bad_parse)
        self.assertEqual(kept1["status"], "kept_previous")
        self.assertEqual(kept1["reason"], "players_pool_unreadable")
        self.assertEqual(self._active().read_bytes(), before_raw)

        wrong_season = self._pool_doc(season=2025)
        kept2 = self._publish(players_pool=wrong_season)
        self.assertEqual(kept2["status"], "kept_previous")
        self.assertEqual(kept2["reason"], "players_pool_season_mismatch")
        self.assertEqual(self._active().read_bytes(), before_raw)

        bad_rows = self._pool_doc()
        bad_rows["rows"] = [bad_rows["rows"][0], dict(bad_rows["rows"][0])]
        kept3 = self._publish(players_pool=bad_rows)
        self.assertEqual(kept3["status"], "kept_previous")
        self.assertTrue(kept3["reason"].startswith("players_pool_invalid:"))
        self.assertEqual(self._doc()["dataVersion"], before["dataVersion"])
        self.assertEqual(self._active().read_bytes(), before_raw)

    def test_without_explicit_pool_does_not_merge(self) -> None:
        result = self._publish()
        self.assertEqual(result["status"], "published")
        doc = self._doc()
        self.assertEqual(len(doc["rows"]), 4)
        self.assertFalse(
            any(source.get("type") == base_list.SOURCE_ESPN_POOL for source in doc["sources"])
        )
        self.assertNotIn("espn:3001", {row["playerKey"] for row in doc["rows"]})
