"""2026 历史参考榜只读适配器离线测试（零联网、临时目录、不修改源标记）。"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI, Response

from src.players import archive_reference
from src.server.app import ServerConfig, create_app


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
        prod = self._load(preview=True, env="prod")
        self.assertEqual(prod["state"], "empty")
        self.assertEqual(prod["rows"], [])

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

    def test_fastapi_route_formal_empty_vs_preview_and_etag(self) -> None:
        from dataclasses import replace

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
        self.assertEqual(r_formal.status_code, 200)
        self.assertEqual(json.loads(bytes(r_formal.body))["state"], "empty")
        self.assertEqual(json.loads(bytes(r_formal.body))["rows"], [])

        cfg_prev = replace(cfg, reference_preview=True)
        app_prev = create_app(cfg_prev)
        r_prev = call(app_prev)
        body = json.loads(bytes(r_prev.body))
        self.assertEqual(r_prev.status_code, 200)
        self.assertEqual(len(body["rows"]), 400)
        etag = r_prev.headers.get("etag")
        self.assertIsNotNone(etag)
        r_304 = call(app_prev, {"if-none-match": str(etag)})
        self.assertEqual(r_304.status_code, 304)
        r_season = call(app_formal, season=2027)
        self.assertEqual(
            json.loads(bytes(r_season.body))["reason"],
            "unsupported_reference_season",
        )


if __name__ == "__main__":
    unittest.main()
