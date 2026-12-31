"""WB-04S.2 读取侧离线测试：专用路由、合同校验先于 ETag、旧 ETag 重验证与静态回退隔离。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.players import base_list, publish
from src.server.app import resolve_server_config
from tests import players_publish_fixture as fx

ENV_KEYS = ("JFFL_BASE_LIST_DIR", "JFFL_BASE_LIST_MAX_AGE_HOURS", "JFFL_APP_ENV")
NOW = publish._parse_iso_utc("2026-12-17T00:00:00Z")
assert NOW is not None
WEEK16_NOW = publish._parse_iso_utc("2026-12-24T00:00:00Z")
assert WEEK16_NOW is not None


def _etag_for(raw: bytes) -> str:
    return f'"{hashlib.sha256(raw).hexdigest()[:16]}"'


class _RouteCase(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04s2_route_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.site = self.ws["site"]
        self.runtime = self.ws["runtime"]
        self.result = publish.publish_base_list(
            self.repo, runtime_dir=self.runtime, parquet=self.ws["parquet"], now=NOW
        )
        assert self.result["status"] == "published"
        self.app = fx.make_app(self.repo, self.site, self.runtime)

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _active(self) -> Path:
        return self.runtime / publish.BASE_LIST_FILENAME

    def _get(
        self, path: str, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        return fx.asgi_get(self.app, path, headers)


class RouteContractTests(_RouteCase):
    def test_cache_tracks_privacy_sources_before_304(self) -> None:
        url = "/data/center/base-list.json"
        with mock.patch.object(
            publish, "load_valid_published", wraps=publish.load_valid_published
        ) as read:
            status, headers, _ = self._get(url)
            self.assertEqual(status, 200)
            conditional = {"If-None-Match": headers["etag"]}
            self.assertEqual(self._get(url, conditional)[0], 304)
            self.assertEqual(read.call_count, 1)
            source = self.repo / "preview-fusion/data/beta/league.json"
            data = json.loads(source.read_text(encoding="utf-8"))
            data["managers"] = ["Alpha QB"]
            source.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(self._get(url, conditional)[0], 404)
            self.assertEqual(read.call_count, 2)

    def test_route_returns_json_etag_and_no_cache_headers(self) -> None:
        raw = self._active().read_bytes()
        status, headers, body = self._get("/data/center/base-list.json")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertEqual(headers["cache-control"], "no-cache")
        self.assertEqual(body, raw)
        self.assertEqual(headers["etag"], _etag_for(raw))

        s304, h304, b304 = self._get(
            "/data/center/base-list.json", {"If-None-Match": headers["etag"]}
        )
        self.assertEqual(s304, 304)
        self.assertEqual(b304, b"")
        self.assertEqual(h304["etag"], headers["etag"])
        self.assertEqual(h304["cache-control"], "no-cache")

        s_miss, _, b_miss = self._get(
            "/data/center/base-list.json", {"If-None-Match": '"0000000000000000"'}
        )
        self.assertEqual(s_miss, 200)
        self.assertEqual(b_miss, raw)

    def test_new_publish_changes_etag_and_old_etag_gets_fresh_body(self) -> None:
        s1, h1, _ = self._get("/data/center/base-list.json")
        self.assertEqual(s1, 200)
        fx.patch_snapshots(self.repo, week=16)
        republished = publish.publish_base_list(
            self.repo, runtime_dir=self.runtime, parquet=self.ws["parquet"], now=WEEK16_NOW
        )
        self.assertEqual(republished["status"], "published")
        s2, h2, b2 = self._get("/data/center/base-list.json")
        self.assertEqual(s2, 200)
        self.assertNotEqual(h2["etag"], h1["etag"])
        self.assertEqual(json.loads(b2)["week"], 16)
        # 客户端带旧 ETag 重验证不得命中 304，必须拿到新版本
        s_old, h_old, b_old = self._get(
            "/data/center/base-list.json", {"If-None-Match": h1["etag"]}
        )
        self.assertEqual(s_old, 200)
        self.assertEqual(h_old["etag"], h2["etag"])
        self.assertEqual(b_old, b2)
        s_new, _, b_new = self._get("/data/center/base-list.json", {"If-None-Match": h2["etag"]})
        self.assertEqual(s_new, 304)
        self.assertEqual(b_new, b"")

    def test_unchanged_republish_keeps_etag_and_returns_304(self) -> None:
        _, h1, _ = self._get("/data/center/base-list.json")
        again = publish.publish_base_list(
            self.repo,
            runtime_dir=self.runtime,
            parquet=self.ws["parquet"],
            now=publish._parse_iso_utc("2026-12-17T06:00:00Z"),
        )
        self.assertEqual(again["status"], "unchanged")
        s2, h2, _ = self._get("/data/center/base-list.json", {"If-None-Match": h1["etag"]})
        self.assertEqual(s2, 304)
        self.assertEqual(h2["etag"], h1["etag"])

    def test_invalid_published_file_never_returns_304(self) -> None:
        original = self._active().read_bytes()
        valid_doc = json.loads(original.decode("utf-8"))

        def rehash(doc: dict[str, Any]) -> bytes:
            doc["dataVersion"] = base_list.compute_data_version(doc)
            return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

        wrong_season = json.loads(json.dumps(valid_doc))
        wrong_season["season"] = 2025
        extra_field = json.loads(json.dumps(valid_doc))
        extra_field["rows"][0]["injuryStatus"] = "OUT"
        leaked = json.loads(json.dumps(valid_doc))
        leaked["rows"][0]["name"] = "Zeta Secret Manager alpha"
        bad_counts = json.loads(json.dumps(valid_doc))
        bad_counts["counts"]["all"] += 1
        bad_schema = json.loads(json.dumps(valid_doc))
        bad_schema["schema"] = "wb04a-base-list-999"

        cases: list[tuple[str, bytes]] = [
            ("truncated", b'{"schema": "wb04a-base-list-1", '),
            ("not_object", b"[]"),
            ("bad_schema", rehash(bad_schema)),
            ("wrong_season", rehash(wrong_season)),
            ("extra_field", rehash(extra_field)),
            ("leaked_name", rehash(leaked)),
            ("bad_counts", rehash(bad_counts)),
            ("oversized", b"{" + b" " * (publish.MAX_BASE_LIST_BYTES + 16)),
        ]
        for label, raw in cases:
            with self.subTest(label=label):
                self._active().write_bytes(raw)
                try:
                    etag = _etag_for(raw)
                    status, headers, body = self._get(
                        "/data/center/base-list.json", {"If-None-Match": etag}
                    )
                    self.assertEqual(status, 404)
                    self.assertTrue(headers["content-type"].startswith("application/json"))
                    self.assertEqual(json.loads(body), {"detail": "Not found"})
                    status2, _, _ = self._get("/data/center/base-list.json")
                    self.assertEqual(status2, 404)
                finally:
                    self._active().write_bytes(original)
        status_ok, _, body_ok = self._get("/data/center/base-list.json")
        self.assertEqual(status_ok, 200)
        self.assertEqual(json.loads(body_ok)["season"], 2026)

    def test_unconfigured_missing_and_unsafe_runtime_return_404_without_fallback(self) -> None:
        decoy_dir = self.repo / "preview-fusion" / "data" / "center"
        decoy_dir.mkdir(parents=True, exist_ok=True)
        decoy = decoy_dir / "base-list.json"
        decoy.write_bytes(self._active().read_bytes())

        for label, runtime_arg in (
            ("missing", self.base / "runtime" / "empty"),
            ("unconfigured", None),
            ("inside_repo", self.repo / "data"),
            ("inside_site", self.site / "runtime"),
        ):
            with self.subTest(label=label):
                app = fx.make_app(self.repo, self.site, runtime_arg)
                status, headers, body = fx.asgi_get(app, "/data/center/base-list.json")
                self.assertEqual(status, 404)
                self.assertTrue(headers["content-type"].startswith("application/json"))
                self.assertEqual(json.loads(body), {"detail": "Not found"})
        self.assertTrue(decoy.is_file())

    def test_existing_routes_keep_working_and_runtime_is_not_enumerated(self) -> None:
        (self.runtime / "secret.txt").write_text("do-not-serve", encoding="utf-8")
        for path in (
            "/data/center/secret.txt",
            "/data/center/",
            "/data/center/base-list.json/extra",
            "/data/center/%2e%2e/base-list.json",
        ):
            status, _, body = self._get(path)
            self.assertNotEqual(status, 200, path)
            self.assertNotIn(b"do-not-serve", body)
        status, headers, body = self._get("/data/league.json")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertEqual(json.loads(body)["leagueId"], fx.LEAGUE_IDS["alpha"])
        status_beta, _, body_beta = self._get("/data/beta/league.json")
        self.assertEqual(status_beta, 200)
        self.assertEqual(json.loads(body_beta)["leagueId"], fx.LEAGUE_IDS["beta"])

    def test_dev_and_prod_routes_are_isolated(self) -> None:
        prod_runtime = self.ws["runtime_prod"]
        dev_app = self.app
        prod_app = fx.make_app(self.repo, self.site, prod_runtime)
        dev_file = self.runtime / publish.BASE_LIST_FILENAME
        dev_bytes = dev_file.read_bytes()
        dev_mtime = dev_file.stat().st_mtime_ns

        status_prod0, _, _ = fx.asgi_get(prod_app, "/data/center/base-list.json")
        self.assertEqual(status_prod0, 404)

        fx.patch_snapshots(self.repo, week=16)
        published = publish.publish_base_list(
            self.repo, runtime_dir=prod_runtime, parquet=self.ws["parquet"], now=WEEK16_NOW
        )
        self.assertEqual(published["status"], "published")
        status_prod, _, body_prod = fx.asgi_get(prod_app, "/data/center/base-list.json")
        self.assertEqual(status_prod, 200)
        self.assertEqual(json.loads(body_prod)["week"], 16)
        status_dev, _, body_dev = fx.asgi_get(dev_app, "/data/center/base-list.json")
        self.assertEqual(status_dev, 200)
        self.assertEqual(json.loads(body_dev)["week"], 15)
        self.assertEqual(dev_file.read_bytes(), dev_bytes)
        self.assertEqual(dev_file.stat().st_mtime_ns, dev_mtime)
        self.assertFalse((self.repo / "base-list.json").exists())

    def test_server_config_reads_base_list_env(self) -> None:
        os.environ["JFFL_BASE_LIST_DIR"] = str(self.runtime)
        config = resolve_server_config(root=self.repo, site_dir=self.site, auto_sync=False)
        self.assertEqual(config.base_list_dir, self.runtime)
        os.environ.pop("JFFL_BASE_LIST_DIR", None)
        config2 = resolve_server_config(root=self.repo, site_dir=self.site, auto_sync=False)
        self.assertIsNone(config2.base_list_dir)


if __name__ == "__main__":
    unittest.main()
