"""2026 历史参考榜只读适配器离线测试（零联网、临时目录、不修改源标记）。"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from dataclasses import replace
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
            }
            for i in range(1, count + 1)
        ],
    }


class ArchiveReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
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

    def _load(self, *, preview: bool = False, env: str = "dev", season: int | None = None) -> dict:
        payload, _ = archive_reference.load_reference_payload(
            self.root,
            draft_data_dir=self.draft_dir,
            site_dir=self.site,
            env_name=env,
            preview_enabled=preview,
            season=season,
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


if __name__ == "__main__":
    unittest.main()
