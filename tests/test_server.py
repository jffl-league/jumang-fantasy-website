"""离线单元测试：FastAPI 后端（纯 ASGI 调用，零 httpx 依赖）与发布回滚器。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from src.db import ingest_workspace
from src.deploy.live import run_release
from src.server import ServerConfig, create_app
from tests.test_db import _build_synthetic_workspace


def _asgi_get(
    app: Any,
    url_path: str,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(url_path)
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()
    ]
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode("latin-1"),
        "query_string": parsed.query.encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8765),
    }

    sent_request = False
    status_code = 500
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def _run() -> None:
        done = asyncio.Event()

        async def receive() -> dict[str, Any]:
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                for k, v in message.get("headers", []):
                    resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if chunk:
                    body_chunks.append(chunk)
                if not message.get("more_body", False):
                    done.set()

        await app(scope, receive, send)

    asyncio.run(_run())
    return status_code, resp_headers, b"".join(body_chunks)


class TestFastApiServer(unittest.TestCase):
    def _setup_app(
        self, tmp: str, *, ingest: bool = True, env_name: str = "dev"
    ) -> tuple[Path, Path, Path, Any]:
        root = Path(tmp) / "ws"
        db_path = Path(tmp) / "test.db"
        site_dir = Path(tmp) / "dist"
        _build_synthetic_workspace(root)

        # Build minimal dist/ WITHOUT data JSONs to prove /data/* & /atlas/data/* come from SQLite
        (site_dir / "bundles").mkdir(parents=True)
        (site_dir / "atlas").mkdir(parents=True)
        (site_dir / "index.html").write_text(
            "<html><body>JFFL HOME</body></html>", encoding="utf-8"
        )
        (site_dir / "atlas" / "index.html").write_text(
            "<html><body>JFFL ATLAS</body></html>", encoding="utf-8"
        )
        (site_dir / "bundles" / "main-abc.js").write_text("console.log('ok');", encoding="utf-8")

        if ingest:
            ingest_workspace(root, db_path=db_path)

        cfg = ServerConfig(
            root=root,
            db_path=db_path,
            site_dir=site_dir,
            env_name=env_name,
            default_league="elite",
        )
        return root, db_path, site_dir, create_app(cfg)

    def test_health_without_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, app = self._setup_app(tmp, ingest=False, env_name="prod")
            status, headers, body = _asgi_get(app, "/api/health")
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("x-jffl-env"), "prod")
            payload = json.loads(body.decode("utf-8"))
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["env"], "prod")
            self.assertFalse(payload["dbReady"])
            self.assertIsNone(payload["db"])

            rc_missing, _, _ = _asgi_get(app, "/api/league")
            self.assertEqual(rc_missing, 503)

    def test_api_endpoints_etag_and_304(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, app = self._setup_app(tmp)

            status, headers, body = _asgi_get(app, "/api/health")
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("x-jffl-env"), "dev")
            health = json.loads(body.decode("utf-8"))
            self.assertTrue(health["dbReady"])
            self.assertEqual(health["db"]["counts"]["atlas_players"], 3)

            # Default & named league docs + ETag 304
            st, hdr, b = _asgi_get(app, "/api/league")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(b.decode("utf-8"))["leagueName"], "精英盟")
            etag = hdr.get("etag")
            self.assertIsNotNone(etag)
            assert etag is not None
            st_304, _, b_304 = _asgi_get(app, "/api/league", headers={"If-None-Match": etag})
            self.assertEqual(st_304, 304)
            self.assertEqual(b_304, b"")

            st_rk, _, b_rk = _asgi_get(app, "/api/league/rookie")
            self.assertEqual(st_rk, 200)
            self.assertEqual(json.loads(b_rk.decode("utf-8"))["leagueName"], "新人盟")

            st_snap, _, b_snap = _asgi_get(app, "/api/snapshots/elite")
            self.assertEqual(st_snap, 200)
            self.assertTrue(len(json.loads(b_snap.decode("utf-8"))["snapshots"]) >= 1)

            st_rep, _, b_rep = _asgi_get(app, "/api/report?season=2026&week=15")
            self.assertEqual(st_rep, 200)
            self.assertEqual(json.loads(b_rep.decode("utf-8"))["week"], 15)

            st_runs, _, b_runs = _asgi_get(app, "/api/sync/runs?league=elite&limit=2")
            self.assertEqual(st_runs, 200)
            self.assertEqual(len(json.loads(b_runs.decode("utf-8"))["runs"]), 2)

            # Atlas queries
            st_idx, _, _ = _asgi_get(app, "/api/atlas/index")
            self.assertEqual(st_idx, 200)

            st_pl, _, b_pl = _asgi_get(app, "/api/atlas/players?pos=QB&league=rookie")
            self.assertEqual(st_pl, 200)
            pl_ids = [p["id"] for p in json.loads(b_pl.decode("utf-8"))["players"]]
            self.assertEqual(pl_ids, ["p-burrow", "p-allen"])

            st_one, _, b_one = _asgi_get(app, "/api/atlas/players/p-warner")
            self.assertEqual(st_one, 200)
            self.assertEqual(json.loads(b_one.decode("utf-8"))["team"], "SF")

            st_miss, _, _ = _asgi_get(app, "/api/atlas/players/no-such-player")
            self.assertEqual(st_miss, 404)

    def test_transparent_data_compat_static_and_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, app = self._setup_app(tmp)

            # Served from SQLite even though dist/data does not exist
            st, _, b = _asgi_get(app, "/data/league.json")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(b.decode("utf-8"))["leagueName"], "精英盟")

            st_rk, _, b_rk = _asgi_get(app, "/data/rookie/league.json")
            self.assertEqual(st_rk, 200)
            self.assertEqual(json.loads(b_rk.decode("utf-8"))["leagueName"], "新人盟")

            st_qb, _, b_qb = _asgi_get(app, "/atlas/data/players-qb.json")
            self.assertEqual(st_qb, 200)
            qb = json.loads(b_qb.decode("utf-8"))
            self.assertEqual(qb["label"], "四分卫")
            self.assertEqual(len(qb["players"]), 2)

            # Path traversal rejected
            st_trav, _, _ = _asgi_get(app, "/data/../index.html")
            self.assertEqual(st_trav, 404)
            st_trav2, _, _ = _asgi_get(app, "/data/rookie/..%2F..%2Findex.html")
            self.assertEqual(st_trav2, 404)

            # Static HTML and immutable bundle cache header
            st_home, _, b_home = _asgi_get(app, "/")
            self.assertEqual(st_home, 200)
            self.assertIn(b"JFFL HOME", b_home)

            st_atlas, _, b_atlas = _asgi_get(app, "/atlas/")
            self.assertEqual(st_atlas, 200)
            self.assertIn(b"JFFL ATLAS", b_atlas)

            st_js, hdr_js, _ = _asgi_get(app, "/bundles/main-abc.js")
            self.assertEqual(st_js, 200)
            self.assertIn("immutable", hdr_js.get("cache-control", ""))

    def test_pbp_manifest_sha256_matches_served_snapshot_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, db_path, site_dir, _ = self._setup_app(tmp, ingest=False)
            data_dir = root / "preview-fusion" / "data"
            pretty_snapshot = json.dumps(
                {
                    "schemaVersion": 1,
                    "season": 2026,
                    "week": 15,
                    "matchups": [{"id": 114, "pbpCurve": {"points": []}}],
                },
                indent=2,
                ensure_ascii=False,
            )
            disk_sha = hashlib.sha256(pretty_snapshot.encode("utf-8")).hexdigest()
            (data_dir / "pbp-snapshot.json").write_text(
                pretty_snapshot, encoding="utf-8", newline="\n"
            )
            (data_dir / "pbp-manifest.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "season": 2026,
                        "week": 15,
                        "snapshotFile": "pbp-snapshot.json",
                        "snapshotSha256": disk_sha,
                        "allowedIds": [114],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            ingest_workspace(root, db_path=db_path)
            app = create_app(
                ServerConfig(
                    root=root,
                    db_path=db_path,
                    site_dir=site_dir,
                    env_name="dev",
                    default_league="elite",
                )
            )
            st_m, _, body_m = _asgi_get(app, "/data/pbp-manifest.json")
            st_s, _, body_s = _asgi_get(app, "/data/pbp-snapshot.json")
            self.assertEqual(st_m, 200)
            self.assertEqual(st_s, 200)
            manifest = json.loads(body_m.decode("utf-8"))
            served_sha = hashlib.sha256(body_s).hexdigest()
            self.assertEqual(manifest["snapshotSha256"], served_sha)
            # Disk file hash remains unchanged so build-long.cjs stays consistent.
            self.assertEqual(
                hashlib.sha256((data_dir / "pbp-snapshot.json").read_bytes()).hexdigest(),
                disk_sha,
            )

    def test_readonly_requests_gzip_fast_atlas_304_and_asset_cache(self) -> None:
        import gzip
        from unittest import mock

        from src.db.store import JfflStore

        with tempfile.TemporaryDirectory() as tmp:
            root, db_path, site_dir, app = self._setup_app(tmp)
            # Create a large static asset (>1KB) under /assets/
            (site_dir / "assets").mkdir(parents=True, exist_ok=True)
            (site_dir / "assets" / "logo.webp").write_bytes(b"IMG" * 100)

            # Expand one doc past GZip minimum_size=1024
            data_dir = root / "preview-fusion" / "data"
            big_report = {
                "season": 2026,
                "week": 15,
                "markdown": "JFFL report line.\n" * 150,
            }
            (data_dir / "friend-report.json").write_text(
                json.dumps(big_report, ensure_ascii=False), encoding="utf-8"
            )
            ingest_workspace(root, db_path=db_path)

            # Read-only requests must never invoke ensure_schema
            with mock.patch(
                "src.db.store.ensure_schema",
                side_effect=AssertionError("ensure_schema must not run on GET"),
            ):
                st_l, _, _ = _asgi_get(app, "/api/league")
                self.assertEqual(st_l, 200)
                st_d, _, _ = _asgi_get(app, "/data/league.json")
                self.assertEqual(st_d, 200)
                st_a, hdr_a, body_a = _asgi_get(app, "/atlas/data/players-qb.json")
                self.assertEqual(st_a, 200)
                self.assertEqual(len(json.loads(body_a.decode("utf-8"))["players"]), 2)
                etag = hdr_a.get("etag")
                self.assertIsNotNone(etag)
                assert etag is not None

                # Fast 304 on atlas shard must not call get_atlas_position_bundle_raw
                with mock.patch.object(
                    JfflStore,
                    "get_atlas_position_bundle_raw",
                    side_effect=AssertionError("fast 304 should skip player read"),
                ):
                    st_304, _, body_304 = _asgi_get(
                        app, "/atlas/data/players-qb.json", headers={"If-None-Match": etag}
                    )
                self.assertEqual(st_304, 304)
                self.assertEqual(body_304, b"")

            # GZipMiddleware compresses >=1KB JSON when Accept-Encoding: gzip is provided
            st_gz, hdr_gz, body_gz = _asgi_get(
                app, "/data/friend-report.json", headers={"Accept-Encoding": "gzip"}
            )
            self.assertEqual(st_gz, 200)
            self.assertEqual(hdr_gz.get("content-encoding"), "gzip")
            self.assertEqual(
                json.loads(gzip.decompress(body_gz).decode("utf-8"))["markdown"],
                big_report["markdown"],
            )

            # /assets/ receives long-lived cache header
            st_img, hdr_img, _ = _asgi_get(app, "/assets/logo.webp")
            self.assertEqual(st_img, 200)
            self.assertIn("max-age=86400", hdr_img.get("cache-control", ""))


class TestLiveRelease(unittest.TestCase):
    def test_release_dry_run_and_happy_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            live_dir.mkdir()
            calls: list[list[str]] = []

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                calls.append(list(cmd))
                if cmd[:2] == ["git", "rev-parse"]:
                    return 0, "1111111111111111111111111111111111111111"
                return 0, "ok"

            rc_dry, res_dry = run_release(
                live_dir,
                dry_run=True,
                runner=fake_runner,
            )
            self.assertEqual(rc_dry, 0)
            self.assertEqual(res_dry["status"], "DRY_RUN_OK")
            self.assertEqual(res_dry["prevCommit"], "1111111")

            calls.clear()
            rc_ok, res_ok = run_release(
                live_dir,
                db_path=Path(tmp) / "prod.db",
                runner=fake_runner,
                ingest_fn=lambda _r, _d: {"atlasPlayers": 858},
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(res_ok["status"], "RELEASE_OK")
            self.assertEqual(res_ok["atlasPlayers"], 858)
            self.assertIn(["git", "fetch", "origin", "prod"], calls)
            self.assertIn(["npm", "run", "build:web"], calls)
            self.assertIn(["pm2", "reload", "jffl-prod", "--update-env"], calls)

    def test_release_auto_rolls_back_on_health_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            live_dir.mkdir()
            head_calls = 0
            calls: list[list[str]] = []
            ingest_calls = 0

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                nonlocal head_calls
                calls.append(list(cmd))
                if cmd[:2] == ["git", "rev-parse"]:
                    head_calls += 1
                    return 0, "aaaaaaa000" if head_calls == 1 else "bbbbbbb000"
                return 0, "ok"

            def fake_ingest(_r: Path, _d: Path) -> dict[str, Any]:
                nonlocal ingest_calls
                ingest_calls += 1
                return {"atlasPlayers": 858}

            rc, res = run_release(
                live_dir,
                db_path=Path(tmp) / "prod.db",
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (False, "connection refused"),
            )
            self.assertEqual(rc, 1)
            self.assertEqual(res["status"], "ROLLED_BACK")
            self.assertTrue(res["rolledBack"])
            self.assertEqual(res["prevCommit"], "aaaaaaa")
            self.assertEqual(res["failedCommit"], "bbbbbbb")
            self.assertIn(["git", "reset", "--hard", "aaaaaaa000"], calls)
            self.assertEqual(ingest_calls, 2)

    def test_release_preserves_existing_db_and_runtime_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            data_dir = live_dir / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            live_png = data_dir / "周报长图.png"
            live_png.write_bytes(b"LIVE_PNG_V2")
            root_png = live_dir / "preview-fusion" / "周报长图.png"
            root_png.write_bytes(b"ROOT_LIVE_PNG_V2")
            root_info = live_dir / "preview-fusion" / "build-info.json"
            root_info.write_text('{"version":"v2"}', encoding="utf-8")
            atlas_dir = live_dir / "preview-fusion" / "atlas" / "data"
            atlas_dir.mkdir(parents=True)
            atlas_idx = atlas_dir / "atlas-index.json"
            atlas_idx.write_text('{"season": 2026, "weeksReg": [1, 15]}', encoding="utf-8")

            db_path = Path(tmp) / "prod.db"
            db_path.write_bytes(b"existing-db")

            ingest_calls = 0

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                if cmd[:2] == ["git", "rev-parse"]:
                    return 0, "1111111111"
                if cmd[:3] == ["git", "reset", "--hard"]:
                    live_png.write_bytes(b"STALE_GIT_PNG")
                    root_png.write_bytes(b"STALE_ROOT_PNG")
                    root_info.write_text('{"version":"stale"}', encoding="utf-8")
                    (data_dir / "new-file.json").write_bytes(b"{}")
                    atlas_idx.write_text('{"season": 2026, "weeksReg": [1, 14]}', encoding="utf-8")
                    return 0, "ok"
                return 0, "ok"

            def fake_ingest(_r: Path, _d: Path) -> dict[str, Any]:
                nonlocal ingest_calls
                ingest_calls += 1
                return {"atlasPlayers": 858}

            rc, res = run_release(
                live_dir,
                db_path=db_path,
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc, 0)
            self.assertTrue(res["dataPreserved"])
            self.assertFalse(res["dbIngested"])
            self.assertEqual(ingest_calls, 0)
            self.assertEqual(live_png.read_bytes(), b"LIVE_PNG_V2")
            self.assertEqual(root_png.read_bytes(), b"ROOT_LIVE_PNG_V2")
            self.assertEqual(json.loads(root_info.read_text(encoding="utf-8"))["version"], "v2")
            self.assertTrue((data_dir / "new-file.json").is_file())
            self.assertEqual(json.loads(atlas_idx.read_text(encoding="utf-8"))["weeksReg"], [1, 15])

            rc_force, res_force = run_release(
                live_dir,
                db_path=db_path,
                force_ingest=True,
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc_force, 0)
            self.assertTrue(res_force["dbIngested"])
            self.assertEqual(ingest_calls, 1)

    def test_release_dev_target_uses_start_or_reload_and_mirror(self) -> None:
        from src.deploy.live import _resolve_target_defaults
        from src.deploy.live import main as release_main

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mirror_data = root / ".live-release" / "preview-fusion" / "data"
            mirror_data.mkdir(parents=True)
            (mirror_data / "league.json").write_text("{}", encoding="utf-8")
            (root / "data").mkdir(parents=True)
            (root / "data" / "dev.db").write_bytes(b"existing-dev-db")
            eco = root / "ecosystem.config.cjs"
            eco.write_text("module.exports = { apps: [] };\n", encoding="utf-8")

            preset = _resolve_target_defaults(root, "dev")
            calls: list[list[str]] = []
            ingest_args: list[tuple[Path, Path]] = []

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                calls.append(list(cmd))
                if cmd[:2] == ["git", "rev-parse"]:
                    return 0, "2222222222"
                return 0, "ok"

            def fake_ingest(src_root: Path, dst_db: Path) -> dict[str, Any]:
                ingest_args.append((src_root, dst_db))
                return {"atlasPlayers": 858}

            rc, res = run_release(
                preset.live_dir,
                branch=preset.branch,
                db_path=preset.db_path,
                pm2_app=preset.pm2_app,
                health_url=preset.health_url,
                mirror_from=preset.mirror_from,
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc, 0)
            self.assertTrue(res["dbIngested"])
            self.assertEqual(res["mirrorFrom"], str((root / ".live-release").resolve()))
            self.assertIn(
                ["pm2", "startOrReload", str(eco.resolve()), "--only", "jffl-dev", "--update-env"],
                calls,
            )
            self.assertEqual(
                ingest_args,
                [((root / ".live-release").resolve(), (root / "data" / "dev.db").resolve())],
            )

            # Explicit force_ingest=True ingests from dev work_dir instead of mirroring .live-release
            ingest_args.clear()
            rc_force, res_force = run_release(
                preset.live_dir,
                branch=preset.branch,
                db_path=preset.db_path,
                pm2_app=preset.pm2_app,
                health_url=preset.health_url,
                mirror_from=preset.mirror_from,
                force_ingest=True,
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc_force, 0)
            self.assertTrue(res_force["dbIngested"])
            self.assertIsNone(res_force["mirrorFrom"])
            self.assertEqual(
                ingest_args,
                [(preset.live_dir.resolve(), (root / "data" / "dev.db").resolve())],
            )

            # Explicit preserve_data=False also ingests from dev work_dir instead of mirroring
            ingest_args.clear()
            rc_nopres, res_nopres = run_release(
                preset.live_dir,
                branch=preset.branch,
                db_path=preset.db_path,
                pm2_app=preset.pm2_app,
                health_url=preset.health_url,
                mirror_from=preset.mirror_from,
                preserve_data=False,
                runner=fake_runner,
                ingest_fn=fake_ingest,
                health_checker=lambda _u, _t: (True, "ok"),
            )
            self.assertEqual(rc_nopres, 0)
            self.assertFalse(res_nopres["dataPreserved"])
            self.assertTrue(res_nopres["dbIngested"])
            self.assertIsNone(res_nopres["mirrorFrom"])
            self.assertEqual(
                ingest_args,
                [(preset.live_dir.resolve(), (root / "data" / "dev.db").resolve())],
            )

            from unittest.mock import patch

            with patch(
                "src.deploy.live.run_release", return_value=(0, {"status": "DRY_RUN_OK"})
            ) as mock_rel:
                self.assertEqual(
                    release_main(["--root", str(root), "--target", "dev", "--dry-run"]),
                    0,
                )
            mock_rel.assert_called_once()
            _, kwargs = mock_rel.call_args
            self.assertEqual(kwargs["branch"], "dev")
            self.assertEqual(kwargs["pm2_app"], "jffl-dev")
            self.assertEqual(kwargs["mirror_from"], (root / ".live-release").resolve())
            self.assertTrue(kwargs["preserve_data"])
            self.assertFalse(kwargs["force_ingest"])

    def test_find_ecosystem_prefers_parent_for_live_release(self) -> None:
        from src.deploy.live import _find_ecosystem_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            live = root / ".live-release"
            live.mkdir(parents=True)
            parent_eco = root / "ecosystem.config.cjs"
            live_eco = live / "ecosystem.config.cjs"
            parent_eco.write_text("module.exports = { apps: [] };\n", encoding="utf-8")
            live_eco.write_text("module.exports = { apps: [] };\n", encoding="utf-8")
            self.assertEqual(_find_ecosystem_file(live), parent_eco)

    def test_release_retries_transient_git_fetch_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            live_dir.mkdir()
            fetch_calls = 0
            sleeps: list[float] = []

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                nonlocal fetch_calls
                if cmd[:2] == ["git", "rev-parse"]:
                    return 0, "1111111111"
                if cmd[:2] == ["git", "fetch"]:
                    fetch_calls += 1
                    if fetch_calls < 3:
                        return 124, "git fetch timed out after 45s"
                    return 0, "ok"
                return 0, "ok"

            with contextlib.redirect_stderr(io.StringIO()):
                rc, res = run_release(
                    live_dir,
                    db_path=Path(tmp) / "prod.db",
                    runner=fake_runner,
                    ingest_fn=lambda _r, _d: {"atlasPlayers": 858},
                    health_checker=lambda _u, _t: (True, "ok"),
                    fetch_retries=3,
                    sleep_fn=sleeps.append,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(res["status"], "RELEASE_OK")
            self.assertEqual(fetch_calls, 3)
            self.assertEqual(sleeps, [2.0, 5.0])

    def test_release_default_ingest_uses_fresh_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            live_dir.mkdir()
            db_path = Path(tmp) / "dev.db"
            head_calls = 0

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                nonlocal head_calls
                if cmd[:2] == ["git", "rev-parse"]:
                    head_calls += 1
                    return 0, "aaaaaaa000" if head_calls == 1 else "bbbbbbb000"
                return 0, "ok"

            with (
                mock.patch(
                    "src.deploy.live.run_subprocess_streaming",
                    return_value=(0, '{"atlasPlayers": 921}\n', ""),
                ) as mock_sub,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc, res = run_release(
                    live_dir,
                    db_path=db_path,
                    runner=fake_runner,
                    health_checker=lambda _u, _t: (True, "ok"),
                )
            self.assertEqual(rc, 0)
            self.assertEqual(res["status"], "RELEASE_OK")
            self.assertEqual(res["atlasPlayers"], 921)
            mock_sub.assert_called_once()
            call_args = mock_sub.call_args
            expected_root = str(live_dir.resolve())
            expected_db = str(db_path.resolve())
            self.assertEqual(
                call_args.args[0],
                [
                    sys.executable,
                    "-m",
                    "src.cli",
                    "db",
                    "ingest",
                    "--root",
                    expected_root,
                    "--db",
                    expected_db,
                ],
            )
            self.assertEqual(call_args.args[1], live_dir.resolve())
            self.assertEqual(call_args.kwargs["env"]["PYTHONPATH"], expected_root)

            # Failure path triggers rollback with subprocess error detail
            head_calls = 0
            with (
                mock.patch(
                    "src.deploy.live.run_subprocess_streaming",
                    side_effect=[(1, "", "boom"), (0, "{}", "")],
                ),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc_fail, res_fail = run_release(
                    live_dir,
                    db_path=db_path,
                    runner=fake_runner,
                    health_checker=lambda _u, _t: (True, "ok"),
                )
            self.assertEqual(rc_fail, 1)
            self.assertEqual(res_fail["status"], "ROLLED_BACK")
            self.assertEqual(res_fail["stage"], "db_ingest")
            self.assertIn("boom", res_fail["error"])

    def test_release_updates_and_clears_active_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live_dir = Path(tmp) / "live"
            live_dir.mkdir()
            job_file = Path(tmp) / "active-job.json"
            observed_during: dict[str, Any] = {}

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> tuple[int, str]:
                if cmd[:2] == ["git", "rev-parse"]:
                    return 0, "1111111111"
                if cmd[:2] == ["npm", "run"] and job_file.is_file():
                    observed_during.update(json.loads(job_file.read_text(encoding="utf-8")))
                return 0, "ok"

            with (
                mock.patch.dict("os.environ", {"JFFL_ACTIVE_JOB_FILE": str(job_file)}),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc, res = run_release(
                    live_dir,
                    branch="prod",
                    db_path=Path(tmp) / "prod.db",
                    runner=fake_runner,
                    ingest_fn=lambda _r, _d: {"atlasPlayers": 921},
                    health_checker=lambda _u, _t: (True, "ok"),
                )
            self.assertEqual(rc, 0)
            self.assertEqual(res["status"], "RELEASE_OK")
            self.assertEqual(observed_during.get("status"), "running")
            self.assertEqual(observed_during.get("job"), "release:prod")
            after = json.loads(job_file.read_text(encoding="utf-8"))
            self.assertEqual(after["status"], "idle")
            self.assertEqual(after["lastJob"], "release:prod")
            self.assertEqual(after["lastStatus"], "RELEASE_OK")

            # Rollback also resets active-job.json to idle with ROLLED_BACK
            with (
                mock.patch.dict("os.environ", {"JFFL_ACTIVE_JOB_FILE": str(job_file)}),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc_rb, res_rb = run_release(
                    live_dir,
                    branch="dev",
                    pm2_app="jffl-dev",
                    db_path=Path(tmp) / "dev.db",
                    runner=fake_runner,
                    ingest_fn=lambda _r, _d: {"atlasPlayers": 921},
                    health_checker=lambda _u, _t: (False, "refused"),
                )
            self.assertEqual(rc_rb, 1)
            self.assertEqual(res_rb["status"], "ROLLED_BACK")
            after_rb = json.loads(job_file.read_text(encoding="utf-8"))
            self.assertEqual(after_rb["status"], "idle")
            self.assertEqual(after_rb["lastJob"], "release:dev")
            self.assertEqual(after_rb["lastStatus"], "ROLLED_BACK")

    def test_runtime_long_report_and_build_info_served_directly_from_preview_fusion(self) -> None:
        from urllib.parse import quote

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "test.db"
            dist_dir = root / "dist"
            pf_dir = root / "preview-fusion"
            _build_synthetic_workspace(root)
            ingest_workspace(root, db_path=db_path)

            (dist_dir / "data" / "rookie").mkdir(parents=True, exist_ok=True)
            (dist_dir / "index.html").write_text("<html>dist</html>", encoding="utf-8")
            (dist_dir / "build-info.json").write_text('{"version":"stale"}', encoding="utf-8")
            (dist_dir / "周报长图.png").write_bytes(b"STALE_DIST_PNG")
            (dist_dir / "data" / "rookie" / "build-info.json").write_text(
                '{"version":"stale-rookie"}', encoding="utf-8"
            )
            (dist_dir / "data" / "rookie" / "周报长图.png").write_bytes(b"STALE_ROOKIE_PNG")

            (pf_dir / "data" / "rookie").mkdir(parents=True, exist_ok=True)
            (pf_dir / "build-info.json").write_text('{"version":"fresh"}', encoding="utf-8")
            (pf_dir / "周报长图.png").write_bytes(b"FRESH_ROOT_PNG")
            (pf_dir / "data" / "rookie" / "build-info.json").write_text(
                '{"version":"fresh-rookie"}', encoding="utf-8"
            )
            (pf_dir / "data" / "rookie" / "周报长图.png").write_bytes(b"FRESH_ROOKIE_PNG")

            app = create_app(
                ServerConfig(
                    root=root,
                    db_path=db_path,
                    site_dir=dist_dir,
                    env_name="prod",
                    default_league="elite",
                )
            )

            def _get_utf8(path: str) -> tuple[int, dict[str, str], bytes]:
                encoded = quote(path, safe="/")
                scope: dict[str, Any] = {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "http",
                    "path": path,
                    "raw_path": encoded.encode("ascii"),
                    "query_string": b"",
                    "headers": [],
                    "client": ("127.0.0.1", 12345),
                    "server": ("127.0.0.1", 8765),
                }
                status_code = 500
                resp_headers: dict[str, str] = {}
                chunks: list[bytes] = []

                async def _run() -> None:
                    nonlocal status_code
                    done = asyncio.Event()
                    sent = False

                    async def receive() -> dict[str, Any]:
                        nonlocal sent
                        if not sent:
                            sent = True
                            return {"type": "http.request", "body": b"", "more_body": False}
                        await done.wait()
                        return {"type": "http.disconnect"}

                    async def send(msg: Any) -> None:
                        nonlocal status_code
                        if msg["type"] == "http.response.start":
                            status_code = int(msg["status"])
                            for k, v in msg.get("headers", []):
                                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
                        elif msg["type"] == "http.response.body":
                            if msg.get("body"):
                                chunks.append(msg["body"])
                            if not msg.get("more_body", False):
                                done.set()

                    await app(scope, receive, send)

                asyncio.run(_run())
                return status_code, resp_headers, b"".join(chunks)

            st, hdr, body = _get_utf8("/build-info.json")
            self.assertEqual(st, 200)
            self.assertEqual(hdr.get("cache-control"), "no-cache")
            self.assertEqual(json.loads(body)["version"], "fresh")

            st, hdr, body = _get_utf8("/周报长图.png")
            self.assertEqual(st, 200)
            self.assertEqual(hdr.get("cache-control"), "no-cache")
            self.assertEqual(body, b"FRESH_ROOT_PNG")

            st, hdr, body = _get_utf8("/data/rookie/build-info.json")
            self.assertEqual(st, 200)
            self.assertEqual(hdr.get("cache-control"), "no-cache")
            self.assertEqual(json.loads(body)["version"], "fresh-rookie")

            st, hdr, body = _get_utf8("/data/rookie/周报长图.png")
            self.assertEqual(st, 200)
            self.assertEqual(hdr.get("cache-control"), "no-cache")
            self.assertEqual(body, b"FRESH_ROOKIE_PNG")

            # Removing runtime files falls back to dist/ copies
            (pf_dir / "build-info.json").unlink()
            (pf_dir / "周报长图.png").unlink()
            st, _hdr, body = _get_utf8("/build-info.json")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["version"], "stale")
            st, _hdr, body = _get_utf8("/周报长图.png")
            self.assertEqual(st, 200)
            self.assertEqual(body, b"STALE_DIST_PNG")


if __name__ == "__main__":
    unittest.main()
