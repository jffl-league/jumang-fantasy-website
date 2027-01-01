"""2026 历史参考榜只读适配器离线测试（零联网、临时目录、不修改源标记）。"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from fastapi import FastAPI, Response

from src.players import archive_reference
from src.server.app import ServerConfig, create_app, resolve_server_config


def _archive_doc(count: int = 400) -> dict:
    return {
        "season": 2026,
        "source": "JFFL V1.3.2 / 球员覆盖明细.csv",
        "archiveDate": "2026-12-20",
        "draftDayVerified": False,
        "usage": "offline_only",
        "publishable": False,
        "rows": [
            {
                "displayRank": i,
                "name": f"Player {i}",
                "archiveTeam": "DET",
                "archivePosition": "RB",
                "position": "RB",
                "eligiblePositions": ["RB"],
                "archiveKey": f"player{i}",
                "espnId": str(9000000 + i),
                "espnRawStandardRank": i + 23,
            }
            for i in range(1, count + 1)
        ],
    }


class ArchiveReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "repo"
        self.site = self.base / "site"
        self.draft_dir = self.base / "runtime" / "draft"
        self.root.mkdir()
        self.site.mkdir()
        self.draft_dir.mkdir(parents=True)
        self.file = self.draft_dir / archive_reference.REFERENCE_FILE_NAME

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, doc: dict) -> None:
        self.file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def _approval_doc(self, digest: str, **overrides: Any) -> dict:
        record: dict[str, Any] = {
            "schema": archive_reference.REFERENCE_APPROVAL_SCHEMA,
            "approvalId": "TEST-APPROVAL-001",
            "season": 2026,
            "dataType": "historical_reference",
            "targetFile": archive_reference.REFERENCE_FILE_NAME,
            "dataVersion": "test-frozen-500",
            "sha256": digest,
            "source": "JFFL V1.3.2 Top400 + ESPN STANDARD",
            "approvedUsage": "internal_test_display",
            "approvedScope": "内部测试与受控验收",
            "approvedFields": list(archive_reference._PROJECTED_FIELDS),
            "approvedDerivedFields": list(archive_reference.REFERENCE_APPROVAL_REQUIRED_DERIVED),
            "excludedFields": ["unverifiedAdp"],
            "allowedEnvironments": ["dev"],
            "publicDisplayAllowed": False,
            "approvedBy": "tester",
            "approvedAt": "2026-12-30",
            "expiresAt": "2027-03-31",
        }
        record.update(overrides)
        return record

    def _write_approval(self, digest: str, **overrides: Any) -> Path:
        approval_path = self.draft_dir / archive_reference.REFERENCE_APPROVAL_FILE_NAME
        approval_path.write_text(
            json.dumps(self._approval_doc(digest, **overrides), ensure_ascii=False),
            encoding="utf-8",
        )
        return approval_path

    def _digest(self) -> str:
        return hashlib.sha256(self.file.read_bytes()).hexdigest()

    def _public_approval_doc(self, digest: str, **overrides: Any) -> dict:
        record: dict[str, Any] = {
            "schema": archive_reference.REFERENCE_APPROVAL_SCHEMA,
            "approvalId": "TEST-PUBLIC-FIXTURE-DO-NOT-DEPLOY",
            "season": 2026,
            "dataType": "historical_reference",
            "targetFile": archive_reference.REFERENCE_FILE_NAME,
            "dataVersion": "test-frozen-500",
            "sha256": digest,
            "source": "JFFL V1.3.2 Top400 + ESPN STANDARD",
            "approvedUsage": "public_historical_reference",
            "approvedScope": "离线单元测试夹具；非真实批准，不得用于公网部署",
            "approvalBasis": "单元测试夹具（非真实批准依据）",
            "approvedFields": list(archive_reference._PROJECTED_FIELDS),
            "approvedDerivedFields": list(archive_reference.REFERENCE_APPROVAL_REQUIRED_DERIVED),
            "excludedFields": ["unverifiedAdp", "auctionValue", "espnPrivateLeagueMembers"],
            "allowedEnvironments": ["dev"],
            "publicDisplayAllowed": True,
            "approvedBy": "unit-test-fixture",
            "approvedAt": "2026-12-30",
            "expiresAt": "2027-04-30",
        }
        record.update(overrides)
        return record

    def _write_public_approval(self, digest: str, **overrides: Any) -> Path:
        approval_path = self.draft_dir / archive_reference.REFERENCE_APPROVAL_FILE_NAME
        approval_path.write_text(
            json.dumps(self._public_approval_doc(digest, **overrides), ensure_ascii=False),
            encoding="utf-8",
        )
        return approval_path

    def _make_env_dirs(self) -> tuple[Path, Path]:
        dev_dir = self.base / "envs" / "dev" / "draft"
        prod_dir = self.base / "envs" / "prod" / "draft"
        dev_dir.mkdir(parents=True)
        prod_dir.mkdir(parents=True)
        return dev_dir, prod_dir

    def _load_dir(
        self,
        directory: Path,
        *,
        env: str,
        approval: bool = False,
        preview: bool = False,
        today: date | None = None,
    ) -> dict:
        payload, _ = archive_reference.load_reference_payload(
            self.root,
            draft_data_dir=directory,
            site_dir=self.site,
            env_name=env,
            preview_enabled=preview,
            approval_enabled=approval,
            today=today,
        )
        return payload

    def _load(
        self,
        *,
        preview: bool = False,
        env: str = "dev",
        season: int | None = None,
        approval: bool = False,
        today: date | None = None,
    ) -> dict:
        payload, _ = archive_reference.load_reference_payload(
            self.root,
            draft_data_dir=self.draft_dir,
            site_dir=self.site,
            env_name=env,
            preview_enabled=preview,
            season=season,
            approval_enabled=approval,
            today=today,
        )
        return payload

    def test_formal_mode_blocks_offline_archive_without_leaking_rows(self) -> None:
        doc = _archive_doc(400)
        original_snapshot = copy.deepcopy(doc)
        self._write(doc)
        out = self._load(preview=False)
        self.assertEqual(out["state"], "empty")
        self.assertEqual(out["reason"], "reference_publish_blocked")
        self.assertEqual(out["availableCount"], 0)
        self.assertEqual(out["rows"], [])
        self.assertFalse(out["publishable"])
        self.assertFalse(out["gates"]["publishable"])
        self.assertEqual(out["gates"]["G2"]["status"], "fail")
        self.assertEqual(out["gates"]["G3"]["status"], "fail")
        self.assertEqual(out["gates"]["G1"]["status"], "pass")
        self.assertEqual(out["gates"]["G4"]["status"], "pass")
        # 磁盘源文件及内存 doc 的 offline_only / publishable 标记未被篡改
        self.assertEqual(doc, original_snapshot)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), original_snapshot)

    def test_local_preview_returns_all_400_and_never_allowed_on_prod(self) -> None:
        self._write(_archive_doc(400))
        prev = self._load(preview=True, env="dev")
        self.assertEqual(prev["state"], "preview")
        self.assertTrue(prev["previewOnly"])
        self.assertEqual(prev["availableCount"], 400)
        self.assertEqual(prev["rows"][0]["espnId"], "9000001")
        self.assertEqual(prev["rows"][-1]["displayRank"], 400)
        self.assertFalse(prev["publishable"])
        for other_env in ("prod", "staging", "devv", "DEV", "", None):
            out = self._load(preview=True, env=other_env)  # type: ignore[arg-type]
            self.assertEqual(out["state"], "empty", other_env)
            self.assertEqual(out["reason"], "reference_publish_blocked", other_env)
            self.assertEqual(out["rows"], [], other_env)
            self.assertEqual(out["availableCount"], 0, other_env)
            self.assertFalse(out["previewOnly"], other_env)
        self.assertEqual(self._load(preview=False, env="dev")["rows"], [])

    def test_partial_archive_never_fabricates_missing_ranks(self) -> None:
        doc = _archive_doc(370)
        self._write(doc)
        out = self._load(preview=True)
        self.assertEqual(out["availableCount"], 370)
        self.assertFalse(out["complete"])
        self.assertEqual(len(out["rows"]), 370)
        self.assertIn("未伪造或补齐缺失顺位", out["completeNotice"])

    def test_never_cross_fills_other_season_or_public_site_dir(self) -> None:
        self._write(_archive_doc(400))
        other = self._load(preview=True, season=2027)
        self.assertEqual(other["state"], "empty")
        self.assertEqual(other["reason"], "unsupported_reference_season")
        # 若 draft_data_dir 位于公开静态目录内，拒绝读取
        inside_site = self.site / "data"
        inside_site.mkdir()
        (inside_site / archive_reference.REFERENCE_FILE_NAME).write_text(
            json.dumps(_archive_doc(400)), encoding="utf-8"
        )
        payload, _ = archive_reference.load_reference_payload(
            self.root,
            draft_data_dir=inside_site,
            site_dir=self.site,
            env_name="dev",
            preview_enabled=True,
        )
        self.assertEqual(payload["reason"], "reference_not_provided")

    def test_extended_candidate(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        out = self._load(preview=True)
        self.assertTrue(out["complete"])
        self.assertEqual(out["expectedCount"], 500)
        self.assertEqual(out["availableCount"], 500)
        self.assertEqual(self._load(preview=True, env="prod")["rows"], [])
        doc["rows"].pop(402)
        self._write(doc)
        partial = self._load(preview=True)
        self.assertFalse(partial["complete"])
        self.assertIn("499/500", partial["completeNotice"])
        self.assertEqual(partial["rows"][-1]["displayRank"], 500)
        for bad in [_archive_doc(501), dict(doc, expectedCount=400)]:
            self._write(bad)
            with self.assertRaises(archive_reference.ReferenceDataError):
                self._load(preview=True)

    def test_path_isolation_cross_env_and_symlink_rejected(self) -> None:
        dev_dir = self.base / "envs" / "dev" / "draft"
        prod_dir = self.base / "envs" / "prod" / "draft"
        dev_dir.mkdir(parents=True)
        prod_dir.mkdir(parents=True)
        dev_doc = _archive_doc(500)
        dev_doc.update(expectedCount=500, candidateOnly=True)
        prod_doc = _archive_doc(400)
        (dev_dir / archive_reference.REFERENCE_FILE_NAME).write_text(
            json.dumps(dev_doc), encoding="utf-8"
        )

        def load(directory: Path, *, env: str, preview: bool = True) -> dict:
            payload, _ = archive_reference.load_reference_payload(
                self.root,
                draft_data_dir=directory,
                site_dir=self.site,
                env_name=env,
                preview_enabled=preview,
            )
            return payload

        # 同名文件按环境读取：prod 目录无文件时绝不回退读取 dev。
        self.assertEqual(load(dev_dir, env="dev")["availableCount"], 500)
        fallback = load(prod_dir, env="prod")
        self.assertEqual(fallback["reason"], "reference_not_provided")
        self.assertEqual(fallback["rows"], [])
        # 路径带另一环境标记（dev 路径配 prod 环境，或反之）一律拒绝。
        self.assertEqual(load(dev_dir, env="prod")["reason"], "reference_not_provided")
        (prod_dir / archive_reference.REFERENCE_FILE_NAME).write_text(
            json.dumps(prod_doc), encoding="utf-8"
        )
        self.assertEqual(load(prod_dir, env="dev")["reason"], "reference_not_provided")
        self.assertEqual(load(prod_dir, env="prod")["reason"], "reference_publish_blocked")
        # 运行时目录落在仓库或站点内一律拒绝。
        inside_repo = self.root / "data" / "draft-center" / "dev"
        inside_repo.mkdir(parents=True)
        (inside_repo / archive_reference.REFERENCE_FILE_NAME).write_text(
            json.dumps(dev_doc), encoding="utf-8"
        )
        self.assertEqual(load(inside_repo, env="dev")["reason"], "reference_not_provided")
        # 文件软链接与目录软链接越界均拒绝（Windows 无符号链接权限时跳过链接断言）。
        try:
            link_file = dev_dir / "link-target.json"
            link_file.symlink_to(prod_dir / archive_reference.REFERENCE_FILE_NAME)
            original = dev_dir / archive_reference.REFERENCE_FILE_NAME
            backup = dev_dir / "backup.json"
            original.rename(backup)
            original.symlink_to(prod_dir / archive_reference.REFERENCE_FILE_NAME)
            self.assertEqual(load(dev_dir, env="dev")["reason"], "reference_not_provided")
            original.unlink()
            backup.rename(original)
            link_dir = self.base / "envs" / "dev" / "draft-link"
            link_dir.symlink_to(prod_dir, target_is_directory=True)
            self.assertEqual(load(link_dir, env="dev")["reason"], "reference_not_provided")
            link_file.unlink()
        except (OSError, NotImplementedError):
            pass
        # 无符号链接权限的环境下，用 mock 覆盖链接分支：目录组件为链接、目标文件为链接均拒绝。
        with mock.patch.object(archive_reference, "_first_symlink_component", return_value=dev_dir):
            self.assertEqual(load(dev_dir, env="dev")["reason"], "reference_not_provided")

        def only_target_link(path: Path) -> bool:
            return path.name == archive_reference.REFERENCE_FILE_NAME

        with mock.patch.object(archive_reference, "_is_link", side_effect=only_target_link):
            self.assertEqual(load(dev_dir, env="dev")["reason"], "reference_not_provided")

    def test_resolve_server_config_preview_requires_explicit_dev(self) -> None:
        env_keys = (
            "JFFL_APP_ENV",
            "JFFL_ARCHIVE_REFERENCE_PREVIEW",
            "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026",
            "JFFL_DRAFT_DATA_DIR",
            "JFFL_BASE_LIST_DIR",
        )

        def resolve(env: dict[str, str], *, explicit: str | None = None) -> ServerConfig:
            base_env = {k: v for k, v in os.environ.items() if k not in env_keys}
            base_env.update(env)
            with mock.patch.dict(os.environ, base_env, clear=True):
                return resolve_server_config(
                    root=self.root, site_dir=self.site, env_name=explicit, auto_sync=False
                )

        self.assertEqual(resolve({}).env_name, "dev")  # legacy 默认仅为兼容，不授予预览
        self.assertFalse(resolve({"JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}).reference_preview)
        self.assertFalse(resolve({"JFFL_APP_ENV": "dev"}).reference_preview)
        self.assertFalse(
            resolve(
                {"JFFL_APP_ENV": "prod", "JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}
            ).reference_preview
        )
        self.assertFalse(
            resolve(
                {"JFFL_APP_ENV": "staging", "JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}
            ).reference_preview
        )
        self.assertFalse(
            resolve(
                {"JFFL_APP_ENV": "DEV", "JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}
            ).reference_preview
        )
        self.assertTrue(
            resolve(
                {"JFFL_APP_ENV": "dev", "JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}
            ).reference_preview
        )
        self.assertTrue(
            resolve({"JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"}, explicit="dev").reference_preview
        )
        self.assertTrue(
            resolve({"JFFL_ARCHIVE_REFERENCE_PREVIEW": "true"}, explicit="dev").reference_preview
        )
        self.assertFalse(
            resolve({"JFFL_ARCHIVE_REFERENCE_PREVIEW": "0"}, explicit="dev").reference_preview
        )

    def test_resolve_server_config_approval_requires_explicit_dev_and_is_independent(
        self,
    ) -> None:
        env_keys = (
            "JFFL_APP_ENV",
            "JFFL_ARCHIVE_REFERENCE_PREVIEW",
            "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026",
            "JFFL_DRAFT_DATA_DIR",
            "JFFL_BASE_LIST_DIR",
        )

        def resolve(env: dict[str, str], *, explicit: str | None = None) -> ServerConfig:
            base_env = {k: v for k, v in os.environ.items() if k not in env_keys}
            base_env.update(env)
            with mock.patch.dict(os.environ, base_env, clear=True):
                return resolve_server_config(
                    root=self.root, site_dir=self.site, env_name=explicit, auto_sync=False
                )

        self.assertFalse(resolve({}).reference_approval)
        self.assertFalse(resolve({"JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "1"}).reference_approval)
        self.assertFalse(
            resolve({"JFFL_APP_ENV": "dev"}).reference_approval,
        )
        for other_env in ("prod", "staging", "devv", "DEV"):
            self.assertFalse(
                resolve(
                    {
                        "JFFL_APP_ENV": other_env,
                        "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "1",
                    }
                ).reference_approval,
                other_env,
            )
        self.assertTrue(
            resolve(
                {"JFFL_APP_ENV": "dev", "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "1"}
            ).reference_approval
        )
        for truthy in ("1", "true", "yes", "on"):
            self.assertTrue(
                resolve(
                    {"JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": truthy}, explicit="dev"
                ).reference_approval,
                truthy,
            )
        self.assertFalse(
            resolve(
                {"JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "0"}, explicit="dev"
            ).reference_approval
        )
        # 两个开关相互独立：只开一个不会顺带开启另一个
        approval_only = resolve(
            {"JFFL_APP_ENV": "dev", "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "1"}
        )
        self.assertTrue(approval_only.reference_approval)
        self.assertFalse(approval_only.reference_preview)
        preview_only = resolve({"JFFL_APP_ENV": "dev", "JFFL_ARCHIVE_REFERENCE_PREVIEW": "1"})
        self.assertTrue(preview_only.reference_preview)
        self.assertFalse(preview_only.reference_approval)
        # 显式 prod + 开关开启仍不得启用批准路径
        self.assertFalse(
            resolve(
                {"JFFL_ARCHIVE_REFERENCE_APPROVAL_2026": "1"}, explicit="prod"
            ).reference_approval
        )

    def test_approval_path_returns_approved_500_without_modifying_source(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True, draftDayVerified=False)
        original = copy.deepcopy(doc)
        self._write(doc)
        digest = self._digest()
        self._write_approval(digest)
        out = self._load(preview=False, approval=True)
        self.assertEqual(out["state"], "approved")
        self.assertEqual(out["reason"], "historical_reference_batch_approved")
        self.assertEqual(len(out["rows"]), 500)
        self.assertEqual(out["availableCount"], 500)
        self.assertEqual(out["expectedCount"], 500)
        self.assertTrue(out["complete"])
        self.assertFalse(out["previewOnly"])
        self.assertTrue(out["approvalOnly"])
        self.assertFalse(out["publishable"])
        self.assertFalse(out["draftDayVerified"])
        # 保留原始候选标记（candidateOnly=true），不伪装成官方正式发布数据。
        self.assertTrue(out["candidateOnly"])
        self.assertEqual(out["source"], doc["source"])
        self.assertEqual(out["sha256"], digest)
        # 原始 G1–G4 逻辑保留（G2/G3 仍为 fail），内部批准不伪装成 ESPN 官方发布
        self.assertEqual(out["gates"]["G1"]["status"], "pass")
        self.assertEqual(out["gates"]["G2"]["status"], "fail")
        self.assertEqual(out["gates"]["G3"]["status"], "fail")
        self.assertEqual(out["gates"]["G4"]["status"], "pass")
        self.assertFalse(out["gates"]["publishable"])
        self.assertEqual(out["gates"]["publishedTrueCount"], 0)
        self.assertEqual(out["gates"]["offlineOnlyRows"], 500)
        approval = out["approval"]
        self.assertEqual(approval["approvalId"], "TEST-APPROVAL-001")
        self.assertEqual(approval["status"], "active")
        self.assertEqual(approval["approvedUsage"], "internal_test_display")
        self.assertFalse(approval["publicDisplayAllowed"])
        self.assertEqual(approval["allowedEnvironments"], ["dev"])
        self.assertEqual(approval["expiresAt"], "2027-03-31")
        self.assertEqual(out["rows"][0]["displayRank"], 1)
        self.assertEqual(out["rows"][-1]["displayRank"], 500)
        # 原始冻结文件与原始标记未被破坏
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), original)

    def test_approval_switch_off_or_missing_record_restores_original_behavior(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        approval_path = self._write_approval(digest)
        off = self._load(preview=False, approval=False)
        self.assertEqual(off["state"], "empty")
        self.assertEqual(off["reason"], "reference_publish_blocked")
        self.assertEqual(off["rows"], [])
        self.assertNotIn("approval", off)
        preview = self._load(preview=True, approval=False)
        self.assertEqual(preview["state"], "preview")
        self.assertEqual(len(preview["rows"]), 500)
        approval_path.unlink()
        missing = self._load(preview=False, approval=True)
        self.assertEqual(missing["state"], "empty")
        self.assertEqual(missing["reason"], "reference_publish_blocked")
        self.assertEqual(missing["rows"], [])

    def test_approval_hash_scope_fields_and_env_fail_closed(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        self._write_approval("0" * 64)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_hash_mismatch")
        # 批准记录后数据文件被改动（哈希不一致）同样停止加载
        self._write_approval(digest)
        tampered = copy.deepcopy(doc)
        tampered["notes"] = ["tampered"]
        self._write(tampered)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_hash_mismatch")
        self._write(doc)
        digest = self._digest()
        partial_fields = [f for f in archive_reference._PROJECTED_FIELDS if f != "archiveTeam"]
        self._write_approval(digest, approvedFields=partial_fields)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_fields_invalid")
        self._write_approval(digest, approvedDerivedFields=["referenceRound"])
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_fields_invalid")
        for overrides in (
            {"season": 2027},
            {"dataType": "draft_snapshot"},
            {"targetFile": "other-reference.json"},
        ):
            self._write_approval(digest, **overrides)
            with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
                self._load(approval=True)
            self.assertEqual(str(ctx.exception), "reference_approval_scope_invalid", overrides)
        self._write_approval(digest, allowedEnvironments=["prod"])
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        self._write_approval(digest, allowedEnvironments=["dev", "prod"])
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        self._write_approval(digest, publicDisplayAllowed=True)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_public_display_forbidden")
        self._write_approval(digest, approvedUsage="public_reference")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_usage_not_allowed")
        # prod 环境即使传入 approval=True 也不得启用批准路径
        self._write_approval(digest)
        prod = self._load(approval=True, env="prod")
        self.assertEqual(prod["state"], "empty")
        self.assertEqual(prod["reason"], "reference_publish_blocked")
        self.assertEqual(prod["rows"], [])

    def test_approval_expiry_and_date_cap(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        self._write_approval(digest)
        self.assertEqual(self._load(approval=True, today=date(2026, 12, 30))["state"], "approved")
        self.assertEqual(self._load(approval=True, today=date(2027, 3, 31))["state"], "approved")
        expired = self._load(approval=True, today=date(2027, 4, 1))
        self.assertEqual(expired["state"], "empty")
        self.assertEqual(expired["reason"], "reference_approval_expired")
        self.assertEqual(expired["rows"], [])
        self.assertEqual(expired["approval"]["status"], "expired")
        self._write_approval(digest, expiresAt="2027-05-01")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_invalid")
        self._write_approval(digest, expiresAt="2026-12-01")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load(approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_invalid")

    def test_fastapi_route_approval_state_no_store_and_2027_isolation(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        self._write_approval(digest)
        cfg = ServerConfig(
            root=self.root,
            db_path=self.base / "test.db",
            site_dir=self.site,
            env_name="dev",
            default_league="elite",
            auto_sync=False,
            draft_data_dir=self.draft_dir,
            reference_approval=True,
        )

        def endpoint_for(app: FastAPI, path: str) -> Any:
            for route in app.routes:
                if getattr(route, "path", "") == path:
                    return getattr(route, "endpoint", None)
            raise AssertionError(f"route not found: {path}")

        def call(
            app: FastAPI, headers: dict[str, str] | None = None, season: int | None = None
        ) -> Response:
            fn: Any = endpoint_for(app, "/data/center/draft-reference-2026.json")
            return fn(request=SimpleNamespace(headers=headers or {}), season=season)

        app = create_app(cfg)
        resp = call(app)
        body = json.loads(bytes(resp.body))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(body["state"], "approved")
        self.assertEqual(len(body["rows"]), 500)
        self.assertEqual(resp.headers.get("cache-control"), "no-store")
        self.assertIsNone(resp.headers.get("etag"))
        self.assertEqual(body["approval"]["approvalId"], "TEST-APPROVAL-001")
        self.assertFalse(body["publishable"])
        cond = call(app, {"if-none-match": '"anything"'})
        self.assertEqual(cond.status_code, 200)
        # 不允许通过 URL 参数开启审核例外：路由参数仅 request / season
        sig = inspect.signature(endpoint_for(app, "/data/center/draft-reference-2026.json"))
        self.assertEqual(set(sig.parameters), {"request", "season"})
        r2027 = call(app, season=2027)
        body2027 = json.loads(bytes(r2027.body))
        self.assertEqual(body2027["reason"], "unsupported_reference_season")
        self.assertEqual(body2027["rows"], [])
        # 关闭开关 / prod 环境恢复原行为
        app_off = create_app(replace(cfg, reference_approval=False))
        body_off = json.loads(bytes(call(app_off).body))
        self.assertEqual(body_off["state"], "empty")
        self.assertEqual(body_off["rows"], [])
        app_prod = create_app(replace(cfg, env_name="prod"))
        body_prod = json.loads(bytes(call(app_prod).body))
        self.assertEqual(body_prod["state"], "empty")
        self.assertEqual(body_prod["rows"], [])
        # 2027 正式快照路由不受 2026 批准路径影响（缺 league 仍按原规则 400）
        snap_fn: Any = endpoint_for(app, "/data/center/draft-snapshot-2027.json")
        snap_resp = snap_fn(
            request=SimpleNamespace(headers={}), league=None, source=None, scoring=None
        )
        self.assertEqual(snap_resp.status_code, 400)
        self.assertEqual(json.loads(bytes(snap_resp.body))["reason"], "missing_league")

    def test_fastapi_route_cache_headers_preview_blocked_and_authorized(self) -> None:
        self._write(_archive_doc(400))
        cfg = ServerConfig(
            root=self.root,
            db_path=self.base / "test.db",
            site_dir=self.site,
            env_name="dev",
            default_league="elite",
            auto_sync=False,
            draft_data_dir=self.draft_dir,
        )

        def endpoint_for(app: FastAPI, path: str) -> Any:
            for route in app.routes:
                if getattr(route, "path", "") == path:
                    return getattr(route, "endpoint", None)
            raise AssertionError(f"route not found: {path}")

        def call(
            app: FastAPI, headers: dict[str, str] | None = None, season: int | None = None
        ) -> Response:
            fn: Any = endpoint_for(app, "/data/center/draft-reference-2026.json")
            result: Response = fn(request=SimpleNamespace(headers=headers or {}), season=season)
            return result

        app_formal = create_app(cfg)
        r_formal = call(app_formal)
        body_formal = json.loads(bytes(r_formal.body))
        self.assertEqual(r_formal.status_code, 200)
        self.assertEqual(body_formal["state"], "empty")
        self.assertEqual(body_formal["rows"], [])
        self.assertEqual(r_formal.headers.get("cache-control"), "no-store")
        self.assertIsNone(r_formal.headers.get("etag"))

        cfg_prev = replace(cfg, reference_preview=True)
        app_prev = create_app(cfg_prev)
        r_prev = call(app_prev)
        body_prev = json.loads(bytes(r_prev.body))
        self.assertEqual(r_prev.status_code, 200)
        self.assertEqual(body_prev["state"], "preview")
        self.assertEqual(len(body_prev["rows"]), 400)
        self.assertEqual(r_prev.headers.get("cache-control"), "no-store")
        self.assertIsNone(r_prev.headers.get("etag"))
        r_cond = call(app_prev, {"if-none-match": '"anything"'})
        self.assertEqual(r_cond.status_code, 200)
        r_season = call(app_formal, season=2027)
        self.assertEqual(
            json.loads(bytes(r_season.body))["reason"],
            "unsupported_reference_season",
        )
        self.assertEqual(r_season.headers.get("cache-control"), "no-store")

        # 仅正式授权档案（G1–G4 全部通过）保留 no-cache + ETag/304。
        authorized = _archive_doc(400)
        authorized.update(usage="public_reference", publishable=True)
        for row in authorized["rows"]:
            row["published"] = True
        self._write(authorized)
        app_auth = create_app(cfg)
        r_auth = call(app_auth)
        body_auth = json.loads(bytes(r_auth.body))
        self.assertEqual(body_auth["state"], "ok")
        self.assertEqual(len(body_auth["rows"]), 400)
        etag = r_auth.headers.get("etag")
        self.assertIsNotNone(etag)
        self.assertEqual(r_auth.headers.get("cache-control"), "no-cache")
        r_304 = call(app_auth, {"if-none-match": str(etag)})
        self.assertEqual(r_304.status_code, 304)

    def test_public_approval_returns_ok_500_without_env_switch(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True, draftDayVerified=False)
        original = copy.deepcopy(doc)
        self._write(doc)
        digest = self._digest()
        self._write_public_approval(digest)
        # approval_enabled 保持 False：正式公开展示批准为纯批准文件驱动，不依赖环境变量开关
        out = self._load(preview=False, approval=False)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["reason"], "public_historical_reference_approved")
        self.assertEqual(out["expectedCount"], 500)
        self.assertEqual(out["availableCount"], 500)
        self.assertEqual(len(out["rows"]), 500)
        self.assertFalse(out["draftDayVerified"])
        self.assertFalse(out["previewOnly"])
        self.assertFalse(out["publishable"])
        self.assertTrue(out["candidateOnly"])
        self.assertEqual(out["sha256"], digest)
        # 原始 G1–G4 审计结果保留（G2/G3 仍 fail），不伪造 ESPN published 标记
        self.assertEqual(out["gates"]["G1"]["status"], "pass")
        self.assertEqual(out["gates"]["G2"]["status"], "fail")
        self.assertEqual(out["gates"]["G3"]["status"], "fail")
        self.assertEqual(out["gates"]["G4"]["status"], "pass")
        self.assertFalse(out["gates"]["publishable"])
        self.assertEqual(out["gates"]["publishedTrueCount"], 0)
        self.assertEqual(out["gates"]["offlineOnlyRows"], 500)
        approval = out["approval"]
        self.assertEqual(approval["approvedUsage"], "public_historical_reference")
        self.assertTrue(approval["publicDisplayAllowed"])
        self.assertEqual(approval["allowedEnvironments"], ["dev"])
        self.assertEqual(approval["approvalBasis"], "单元测试夹具（非真实批准依据）")
        self.assertEqual(approval["status"], "active")
        # 字段投影：仅白名单 9 字段，含 espnRawStandardRank，不暴露 ADP/拍卖价/联盟私有字段
        allowed_keys = set(archive_reference._PROJECTED_FIELDS)
        self.assertEqual(len(allowed_keys), 9)
        for row in out["rows"]:
            self.assertTrue(set(row).issubset(allowed_keys))
            self.assertNotIn("published", row)
            self.assertNotIn("adp", row)
            self.assertNotIn("auctionValue", row)
        self.assertEqual(out["rows"][0]["displayRank"], 1)
        self.assertEqual(out["rows"][0]["espnRawStandardRank"], 24)
        self.assertEqual(out["rows"][-1]["displayRank"], 500)
        self.assertEqual(out["rows"][-1]["espnRawStandardRank"], 523)
        # 原始冻结文件未被改写
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), original)

    def test_projection_tolerates_missing_espn_raw_standard_rank(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        for row in doc["rows"]:
            row.pop("espnRawStandardRank")
        self._write(doc)
        self._write_public_approval(self._digest())
        out = self._load()
        self.assertEqual(out["state"], "ok")
        self.assertEqual(len(out["rows"]), 500)
        self.assertNotIn("espnRawStandardRank", out["rows"][0])
        self.assertEqual(
            out["approval"]["approvedFields"], list(archive_reference._PROJECTED_FIELDS)
        )

    def test_public_approval_dev_prod_independent_and_internal_cannot_escalate(self) -> None:
        dev_dir, prod_dir = self._make_env_dirs()
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        raw = json.dumps(doc, ensure_ascii=False)
        (dev_dir / archive_reference.REFERENCE_FILE_NAME).write_text(raw, encoding="utf-8")
        (prod_dir / archive_reference.REFERENCE_FILE_NAME).write_text(raw, encoding="utf-8")
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        def write_approval(directory: Path, record: dict) -> None:
            (directory / archive_reference.REFERENCE_APPROVAL_FILE_NAME).write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )

        # 仅批准 dev：dev 正常、prod 拒绝
        write_approval(dev_dir, self._public_approval_doc(digest, allowedEnvironments=["dev"]))
        write_approval(prod_dir, self._public_approval_doc(digest, allowedEnvironments=["dev"]))
        self.assertEqual(self._load_dir(dev_dir, env="dev")["state"], "ok")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load_dir(prod_dir, env="prod")
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        # 仅批准 prod：dev 拒绝、prod 正常
        write_approval(dev_dir, self._public_approval_doc(digest, allowedEnvironments=["prod"]))
        write_approval(prod_dir, self._public_approval_doc(digest, allowedEnvironments=["prod"]))
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load_dir(dev_dir, env="dev")
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        self.assertEqual(self._load_dir(prod_dir, env="prod")["state"], "ok")
        # 同时批准 dev+prod：两端均 ok，分别读取各自目录
        both = self._public_approval_doc(digest, allowedEnvironments=["dev", "prod"])
        write_approval(dev_dir, both)
        write_approval(prod_dir, both)
        self.assertEqual(self._load_dir(dev_dir, env="dev")["state"], "ok")
        self.assertEqual(self._load_dir(prod_dir, env="prod")["state"], "ok")
        # prod 目录缺批准文件：prod 拒绝返回空态，dev 不受影响
        (prod_dir / archive_reference.REFERENCE_APPROVAL_FILE_NAME).unlink()
        prod_empty = self._load_dir(prod_dir, env="prod")
        self.assertEqual(prod_empty["state"], "empty")
        self.assertEqual(prod_empty["reason"], "reference_publish_blocked")
        self.assertEqual(prod_empty["rows"], [])
        self.assertEqual(self._load_dir(dev_dir, env="dev")["state"], "ok")
        # 内部测试批准在 prod 目录、即使 approval_enabled=True 也不得升级为公开/ok
        write_approval(prod_dir, self._approval_doc(digest))
        prod_internal = self._load_dir(prod_dir, env="prod", approval=True)
        self.assertEqual(prod_internal["state"], "empty")
        self.assertEqual(prod_internal["reason"], "reference_publish_blocked")
        self.assertEqual(prod_internal["rows"], [])
        # 内部批准在 dev 仍需显式开关，且只返回 approved（非 ok）
        write_approval(dev_dir, self._approval_doc(digest))
        self.assertEqual(self._load_dir(dev_dir, env="dev", approval=False)["state"], "empty")
        internal_on = self._load_dir(dev_dir, env="dev", approval=True)
        self.assertEqual(internal_on["state"], "approved")
        self.assertNotEqual(internal_on["state"], "ok")
        # 内部批准扩环境或放开公开标记必须被拒绝
        write_approval(
            dev_dir,
            self._approval_doc(digest, allowedEnvironments=["dev", "prod"]),
        )
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load_dir(dev_dir, env="dev", approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        write_approval(dev_dir, self._approval_doc(digest, publicDisplayAllowed=True))
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load_dir(dev_dir, env="dev", approval=True)
        self.assertEqual(str(ctx.exception), "reference_approval_public_display_forbidden")

    def test_public_approval_unknown_environment_rejected(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        # 批准记录包含未知环境 -> 拒绝
        self._write_public_approval(digest, allowedEnvironments=["dev", "staging"])
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")
        # 当前环境未知/非规范大小写 -> 不启用批准，不返回候选行
        self._write_public_approval(digest, allowedEnvironments=["dev", "prod"])
        for unknown_env in ("staging", "DEV", "prod2", ""):
            out = self._load(env=unknown_env)  # type: ignore[arg-type]
            self.assertEqual(out["state"], "empty", unknown_env)
            self.assertEqual(out["rows"], [], unknown_env)
            self.assertEqual(out["availableCount"], 0, unknown_env)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            archive_reference._evaluate_approval_record(
                self._public_approval_doc(digest),
                digest=digest,
                env_name="staging",
                today=date(2026, 12, 30),
            )
        self.assertEqual(str(ctx.exception), "reference_approval_env_not_allowed")

    def test_public_approval_fail_closed_on_bad_records(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        self._write_public_approval("0" * 64)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_hash_mismatch")
        self._write_public_approval(digest, publicDisplayAllowed=False)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_public_display_required")
        self._write_public_approval(digest, approvalBasis="")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_invalid")
        for key in ("approvalId", "dataVersion", "source", "approvedBy", "approvedScope"):
            self._write_public_approval(digest, **{key: ""})
            with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
                self._load()
            self.assertEqual(str(ctx.exception), "reference_approval_invalid", key)
        for key in ("approvedAt", "expiresAt"):
            self._write_public_approval(digest, **{key: "2026/12/30"})
            with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
                self._load()
            self.assertEqual(str(ctx.exception), "reference_approval_invalid", key)
        for overrides in (
            {"season": 2027},
            {"dataType": "draft_snapshot"},
            {"targetFile": "other-reference.json"},
        ):
            self._write_public_approval(digest, **overrides)
            with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
                self._load()
            self.assertEqual(str(ctx.exception), "reference_approval_scope_invalid", overrides)
        legacy_fields = [
            f for f in archive_reference._PROJECTED_FIELDS if f != "espnRawStandardRank"
        ]
        self._write_public_approval(digest, approvedFields=legacy_fields)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_fields_invalid")
        self._write_public_approval(digest, approvedDerivedFields=["referenceRound"])
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_fields_invalid")
        self._write_public_approval(digest, approvedUsage="public_reference")
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_usage_not_allowed")
        # 批准记录存在但数据文件被篡改 -> 哈希不符拒绝
        self._write_public_approval(digest)
        tampered = copy.deepcopy(doc)
        tampered["notes"] = ["tampered"]
        self._write(tampered)
        with self.assertRaises(archive_reference.ReferenceDataError) as ctx:
            self._load()
        self.assertEqual(str(ctx.exception), "reference_approval_hash_mismatch")
        # 无批准文件 -> 禁止返回候选数据
        self._write(doc)
        (self.draft_dir / archive_reference.REFERENCE_APPROVAL_FILE_NAME).unlink()
        out = self._load()
        self.assertEqual(out["state"], "empty")
        self.assertEqual(out["reason"], "reference_publish_blocked")
        self.assertEqual(out["rows"], [])
        # 批准过期 -> 空态 expired
        self._write_public_approval(digest, approvedAt="2020-01-01", expiresAt="2020-01-02")
        expired = self._load()
        self.assertEqual(expired["state"], "empty")
        self.assertEqual(expired["reason"], "reference_approval_expired")
        self.assertEqual(expired["approval"]["status"], "expired")
        self.assertEqual(expired["rows"], [])

    def test_public_approval_400_and_500_counts(self) -> None:
        for count in (400, 500):
            doc = _archive_doc(count)
            doc.update(expectedCount=count, candidateOnly=True)
            self._write(doc)
            self._write_public_approval(self._digest())
            out = self._load()
            self.assertEqual(out["state"], "ok", count)
            self.assertEqual(out["expectedCount"], count)
            self.assertEqual(out["availableCount"], count)
            self.assertEqual(len(out["rows"]), count)
            self.assertTrue(out["complete"])
            self.assertEqual(out["rows"][-1]["displayRank"], count)

    def test_public_approval_route_cache_revocation_and_2027_unaffected(self) -> None:
        doc = _archive_doc(500)
        doc.update(expectedCount=500, candidateOnly=True)
        self._write(doc)
        digest = self._digest()
        approval_path = self._write_public_approval(digest)
        cfg = ServerConfig(
            root=self.root,
            db_path=self.base / "test.db",
            site_dir=self.site,
            env_name="dev",
            default_league="elite",
            auto_sync=False,
            draft_data_dir=self.draft_dir,
        )

        def endpoint_for(app: FastAPI, path: str) -> Any:
            for route in app.routes:
                if getattr(route, "path", "") == path:
                    return getattr(route, "endpoint", None)
            raise AssertionError(f"route not found: {path}")

        def call(
            app: FastAPI, headers: dict[str, str] | None = None, season: int | None = None
        ) -> Response:
            fn: Any = endpoint_for(app, "/data/center/draft-reference-2026.json")
            return fn(request=SimpleNamespace(headers=headers or {}), season=season)

        app = create_app(cfg)
        r_ok = call(app)
        body = json.loads(bytes(r_ok.body))
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(body["state"], "ok")
        self.assertEqual(body["expectedCount"], 500)
        self.assertEqual(body["availableCount"], 500)
        self.assertEqual(len(body["rows"]), 500)
        self.assertFalse(body["draftDayVerified"])
        self.assertEqual(r_ok.headers.get("cache-control"), "no-cache")
        etag = r_ok.headers.get("etag")
        self.assertIsNotNone(etag)
        self.assertEqual(call(app, {"if-none-match": str(etag)}).status_code, 304)
        self._write_public_approval(digest, approvalBasis="Updated review record")
        renewed = call(app, {"if-none-match": str(etag)})
        self.assertEqual(renewed.status_code, 200)
        self.assertNotEqual(renewed.headers.get("etag"), etag)
        # 撤销批准文件：携带旧 If-None-Match 不得返回 304 或旧行
        approval_path.unlink()
        r_revoked = call(app, {"if-none-match": str(etag)})
        self.assertEqual(r_revoked.status_code, 200)
        self.assertEqual(r_revoked.headers.get("cache-control"), "no-store")
        self.assertIsNone(r_revoked.headers.get("etag"))
        body_revoked = json.loads(bytes(r_revoked.body))
        self.assertEqual(body_revoked["state"], "empty")
        self.assertEqual(body_revoked["reason"], "reference_publish_blocked")
        self.assertEqual(body_revoked["rows"], [])
        # 批准过期：同样 no-store，旧 If-None-Match 不得命中 304
        self._write_public_approval(digest, approvedAt="2020-01-01", expiresAt="2020-01-02")
        r_expired = call(app, {"if-none-match": str(etag)})
        self.assertEqual(r_expired.status_code, 200)
        self.assertEqual(r_expired.headers.get("cache-control"), "no-store")
        self.assertIsNone(r_expired.headers.get("etag"))
        self.assertEqual(json.loads(bytes(r_expired.body))["reason"], "reference_approval_expired")
        # 未知环境拒绝；prod 使用未含 prod 的批准记录同样拒绝
        self._write_public_approval(digest)
        app_staging = create_app(replace(cfg, env_name="staging"))
        body_staging = json.loads(bytes(call(app_staging).body))
        self.assertEqual(body_staging["state"], "empty")
        self.assertEqual(body_staging["rows"], [])
        app_prod = create_app(replace(cfg, env_name="prod"))
        r_prod = call(app_prod)
        self.assertEqual(r_prod.status_code, 503)
        self.assertEqual(r_prod.headers.get("cache-control"), "no-store")
        body_prod = json.loads(bytes(r_prod.body))
        self.assertEqual(body_prod["state"], "error")
        self.assertEqual(body_prod["reason"], "reference_approval_env_not_allowed")
        self.assertNotIn("rows", body_prod)
        # 2027 正式快照路由不受 2026 历史参考榜批准路径影响（缺 league 仍 400）
        snap_fn: Any = endpoint_for(app, "/data/center/draft-snapshot-2027.json")
        snap_resp = snap_fn(
            request=SimpleNamespace(headers={}), league=None, source=None, scoring=None
        )
        self.assertEqual(snap_resp.status_code, 400)
        self.assertEqual(json.loads(bytes(snap_resp.body))["reason"], "missing_league")


if __name__ == "__main__":
    unittest.main()
