"""离线单元测试：全站统一网络路由日志（7 天 TTL、旧日志迁移、路由判定、统计 CLI 与业务打点）。"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from src.common import logging as log_cli
from src.common import network as net
from src.common.config import LeagueContext
from src.espn import client as espn_client
from src.espn import credentials as espn_creds
from src.espn import discover as espn_discover
from src.league import avatars as league_avatars
from src.pbp import nflverse


class _FakeResp:
    def __init__(
        self,
        *,
        status_code: int = 200,
        content: bytes = b"{}",
        headers: dict[str, str] | None = None,
        json_data: object = None,
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}
        self._json = json_data
        self.url = url
        self.reason = "OK" if status_code < 400 else "ERR"

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> object:
        if self._json is not None:
            return self._json
        return json.loads(self.content.decode("utf-8"))

    def iter_content(self, _chunk_size: int = 65536):
        yield self.content

    def close(self) -> None:
        pass


class TestRouteDetection(unittest.TestCase):
    def test_detect_direct_env_no_proxy_tunnel_and_mirror(self) -> None:
        url_espn = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026"
        url_site = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"

        self.assertEqual(net.detect_effective_route(url_espn, env={}), ("direct", "direct"))
        self.assertEqual(
            net.detect_effective_route(
                url_espn,
                explicit_proxy="http://127.0.0.1:18080",
                env={},
            ),
            ("explicit_proxy", "tunnel"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_espn,
                env={"HTTPS_PROXY": "http://127.0.0.1:18080"},
            ),
            ("env_proxy", "env_proxy"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_espn,
                disable_env_proxy=True,
                env={"HTTPS_PROXY": "http://127.0.0.1:18080"},
            ),
            ("direct_forced", "direct"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_site,
                env={
                    "HTTPS_PROXY": "http://127.0.0.1:18080",
                    "NO_PROXY": "localhost,127.0.0.1,site.api.espn.com",
                },
            ),
            ("direct", "direct"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_site,
                env={
                    "https_proxy": "http://127.0.0.1:18080",
                    "no_proxy": ".espn.com",
                },
            ),
            ("direct", "direct"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_espn,
                is_mirror=True,
                env={},
            ),
            ("mirror", "mirror"),
        )
        self.assertEqual(
            net.detect_effective_route(
                url_espn,
                is_mirror=True,
                env={"HTTPS_PROXY": "http://127.0.0.1:18080"},
            ),
            ("mirror_env_proxy", "mirror_via_proxy"),
        )


class TestNetworkLogTtlAndMigration(unittest.TestCase):
    def test_no_root_does_not_write_to_disk(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JFFL_NETWORK_LOG_ROOT", None)
            with net.network_log_context(None):
                res = net.record_network_event(
                    module="test.noop",
                    url="https://example.com/a?token=SECRET",
                    configured_mode="direct",
                    final_route="direct",
                    outcome="ok",
                    duration_sec=0.1,
                )
        self.assertIsNone(res)

    def test_ttl_pruning_and_sanitization(self) -> None:
        now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
        old = now - timedelta(days=8)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret_tok = "TOP_SECRET_TOKEN_XYZ"
            proxy_url = "http://user:pass123@127.0.0.1:18080"
            with mock.patch.dict(
                os.environ,
                {"ESPN_S2": secret_tok, "HTTPS_PROXY": proxy_url},
                clear=False,
            ):
                net.record_network_event(
                    root,
                    module="espn.league",
                    url="https://lm-api-reads.fantasy.espn.com/a?view=mTeam&swid=ABC",
                    purpose="elite",
                    configured_mode="env_proxy",
                    final_route="env_proxy",
                    outcome="network_error",
                    duration_sec=1.5,
                    error=f"failed with {secret_tok} via {proxy_url}",
                    now_utc=old,
                )
                net.record_network_event(
                    root,
                    module="pbp.download",
                    url="https://github.com/nflverse/nflverse-data/releases/download/pbp/x.parquet?sig=ZZZ",
                    purpose="x.parquet",
                    configured_mode="direct",
                    final_route="direct",
                    outcome="ok",
                    duration_sec=2.0,
                    bytes_count=20480,
                    error=f"note {secret_tok} {proxy_url}",
                    now_utc=now,
                )
            log_path = root / net.NETWORK_LOG_REL
            raw = log_path.read_text(encoding="utf-8")
            self.assertNotIn(secret_tok, raw)
            self.assertNotIn(proxy_url, raw)
            self.assertNotIn("sig=ZZZ", raw)
            self.assertNotIn("view=mTeam", raw)
            rows = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["module"], "pbp.download")
            self.assertEqual(rows[0]["host"], "github.com")
            self.assertEqual(rows[0]["speedKBps"], 10.0)

    def test_migrate_legacy_espn_network_log_idempotent_with_ttl(self) -> None:
        now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
        old_utc = (now - timedelta(days=9)).isoformat(timespec="seconds")
        fresh_utc = (now - timedelta(days=1)).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_path = root / net.LEGACY_ESPN_LOG_REL
            legacy_path.parent.mkdir(parents=True, exist_ok=True)
            legacy_entries = [
                {
                    "atBjt": "2026-12-22T20:00:00+08:00",
                    "atUtc": old_utc,
                    "weekdayBjt": "Tue",
                    "hourBjt": 20,
                    "league": "elite",
                    "season": 2026,
                    "week": 15,
                    "checkpoint": "D",
                    "outcome": "FETCHED",
                    "finalRoute": "direct",
                    "usedFallbackProxy": False,
                    "directFailed": False,
                    "attemptCount": 1,
                    "payloadBytes": 100000,
                    "attempts": [{"attempt": 1, "route": "direct", "ok": True, "durationSec": 2.0}],
                },
                {
                    "atBjt": "2026-12-30T20:00:00+08:00",
                    "atUtc": fresh_utc,
                    "weekdayBjt": "Wed",
                    "hourBjt": 20,
                    "league": "elite",
                    "season": 2026,
                    "week": 16,
                    "checkpoint": "F",
                    "outcome": "FETCHED",
                    "finalRoute": "fallback_proxy",
                    "usedFallbackProxy": True,
                    "directFailed": True,
                    "attemptCount": 2,
                    "payloadBytes": 102400,
                    "attempts": [
                        {"attempt": 1, "route": "direct", "ok": False, "durationSec": 20.0},
                        {"attempt": 2, "route": "fallback_proxy", "ok": True, "durationSec": 2.0},
                    ],
                },
            ]
            legacy_path.write_text(
                "".join(json.dumps(x) + "\n" for x in legacy_entries),
                encoding="utf-8",
            )

            events = net.load_network_events(root, now_utc=now)
            self.assertFalse(legacy_path.exists())
            self.assertTrue((root / net.NETWORK_LOG_REL).is_file())
            self.assertEqual(len(events), 1)
            rec = events[0]
            self.assertEqual(rec["module"], "espn.league")
            self.assertEqual(rec["host"], "lm-api-reads.fantasy.espn.com")
            self.assertEqual(rec["finalRoute"], "tunnel")
            self.assertTrue(rec["switchedToTunnel"])
            self.assertTrue(rec["directFailed"])
            self.assertEqual(rec["durationSec"], 22.0)
            self.assertEqual(rec["bytes"], 102400)
            self.assertEqual(rec["attempts"][1]["route"], "tunnel")
            self.assertEqual(rec["migratedFrom"], "espn-network.jsonl")

            # Idempotent second call
            self.assertEqual(net.migrate_legacy_espn_network_log(root, now_utc=now), 0)

    def test_load_network_events_readonly_fallback_on_permission_error(self) -> None:
        now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
        fresh_utc = (now - timedelta(hours=2)).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_path = root / net.LEGACY_ESPN_LOG_REL
            legacy_path.parent.mkdir(parents=True, exist_ok=True)
            legacy_path.write_text(
                json.dumps(
                    {
                        "atBjt": "2026-12-31T18:00:00+08:00",
                        "atUtc": fresh_utc,
                        "league": "elite",
                        "outcome": "FETCHED",
                        "finalRoute": "direct",
                        "usedFallbackProxy": False,
                        "directFailed": False,
                        "attemptCount": 1,
                        "payloadBytes": 50000,
                        "attempts": [
                            {"attempt": 1, "route": "direct", "ok": True, "durationSec": 1.5}
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.object(
                net,
                "migrate_legacy_espn_network_log",
                side_effect=PermissionError("read-only logs dir"),
            ):
                events = net.load_network_events(root, hours=24, now_utc=now)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["host"], net.LEGACY_ESPN_HOST)
            self.assertEqual(events[0]["migratedFrom"], "espn-network.jsonl")
            self.assertTrue(legacy_path.is_file())
            self.assertFalse((root / net.NETWORK_LOG_REL).is_file())


class TestSummaryAndCli(unittest.TestCase):
    def test_cli_network_summary_hourly_raw_and_json(self) -> None:
        now = datetime.now(UTC)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            net.record_network_event(
                root,
                module="espn.league",
                url="https://lm-api-reads.fantasy.espn.com/x",
                configured_mode="fallback_proxy",
                final_route="tunnel",
                outcome="FETCHED",
                duration_sec=2.0,
                bytes_count=20480,
                switched_to_tunnel=True,
                direct_failed=True,
                now_utc=now - timedelta(hours=1),
            )
            net.record_network_event(
                root,
                module="pbp.download",
                url="https://github.com/nflverse/nflverse-data/releases/download/pbp/p.parquet",
                configured_mode="direct",
                final_route="direct",
                outcome="timeout",
                duration_sec=25.0,
                now_utc=now - timedelta(hours=2),
            )
            net.record_network_event(
                root,
                module="pbp.probe_api",
                url="https://api.github.com/repos/nflverse/nflverse-data/releases/tags/pbp",
                configured_mode="direct",
                final_route="direct",
                outcome="not_modified",
                duration_sec=0.5,
                now_utc=now - timedelta(hours=50),
            )

            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                rc = log_cli.main(
                    [
                        "--root",
                        str(root),
                        "--network",
                        "--hours",
                        "24",
                        "--by-hour",
                        "--tz",
                        "Asia/Shanghai",
                    ]
                )
            self.assertEqual(rc, 0)
            text = out.getvalue()
            self.assertIn("lm-api-reads.fantasy.espn.com", text)
            self.assertIn("github.com", text)
            self.assertNotIn("api.github.com", text)
            self.assertIn("时段(UTC+8)", text)

            out_json = io.StringIO()
            with mock.patch("sys.stdout", out_json):
                rc = log_cli.main(
                    [
                        "--root",
                        str(root),
                        "--network",
                        "--module",
                        "pbp",
                        "--failed-only",
                        "--raw",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            parsed = json.loads(out_json.getvalue())
            self.assertEqual(len(parsed["events"]), 1)
            self.assertEqual(parsed["events"][0]["outcome"], "timeout")


class TestOutboundInstrumentation(unittest.TestCase):
    def test_all_outbound_helpers_record_to_temp_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                "ESPN_SWID": "{TEST-SWID}",
                "ESPN_S2": "test_s2_token_value",
                "HTTPS_PROXY": "http://127.0.0.1:18080",
                "NO_PROXY": "site.api.espn.com",
            }
            fake_req = SimpleNamespace(
                get=lambda url, **kw: _FakeResp(
                    status_code=200,
                    content=b'{"events":[],"injuries":[],"teams":[],"settings":{"scoringSettings":{"scoringItems":[]}},"status":{"currentMatchupPeriod":16},"preferences":[]}',
                )
            )
            with (
                mock.patch.dict(os.environ, env, clear=False),
                net.network_log_context(root),
                mock.patch.object(espn_client, "requests", fake_req),
                mock.patch.object(espn_creds, "requests", fake_req),
                mock.patch.object(espn_discover, "requests", fake_req),
            ):
                espn_client.fetch_scoreboard(2026, 16)
                espn_client.fetch_nfl_injuries()
                espn_creds.check_credentials(2026, 123, json_only=True)
                espn_discover.fetch_fan_leagues("{TEST-SWID}", "test_s2_token_value")
                espn_discover.fetch_league_settings(2026, 123, "{TEST-SWID}", "test_s2_token_value")

            # Avatars
            fake_img = b"\x89PNG\r\n\x1a\n" + b"0" * 32
            fake_avatar_req = SimpleNamespace(
                get=lambda url, **kw: _FakeResp(
                    status_code=200,
                    content=fake_img,
                    headers={"Content-Type": "image/png"},
                )
            )
            ctx = LeagueContext(
                root=root,
                slug="elite",
                config={"defaultLeagueId": 123},
                data_dir=root / "preview-fusion" / "data",
                raw_dir=root / "espn_raw",
                backup_sync_dir=root / "_backup_sync",
                backup_pbp_dir=root / "_backup_pbp",
                pbp_cache_dir=root / "_pbp_cache",
                bye_weeks_file=root / "preview-fusion" / "data" / "bye-weeks.json",
                sync_status_file=root / "preview-fusion" / "data" / "sync-status.json",
                long_report_file=root / "preview-fusion" / "long.png",
                build_info_file=root / "preview-fusion" / "build-info.json",
                credential_env_prefix="",
            )
            league_doc = {
                "teams": [{"id": 1, "name": "T1", "logo": "https://a.espncdn.com/t1.png"}]
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(league_avatars, "requests", fake_avatar_req),
            ):
                stats = league_avatars.localize_team_avatars(league_doc, ctx, download=True)
            self.assertEqual(stats["downloaded"], 1)

            # NFLverse probe + download (direct)
            class _FakeSession:
                def get(self, url, **kw):
                    if "api.github.com/repos/" in url:
                        return _FakeResp(
                            status_code=200,
                            content=b"{}",
                            json_data={"assets": []},
                        )
                    return _FakeResp(status_code=200, content=b"PAR1DATA", headers={"ETag": '"e1"'})

                def head(self, url, **kw):
                    return _FakeResp(status_code=304, headers={})

                def close(self) -> None:
                    pass

            with mock.patch.dict(os.environ, env, clear=False):
                nflverse.probe_release_etag(
                    "pbp",
                    "play_by_play_2026.parquet",
                    session=_FakeSession(),
                    log_root=root,
                )
                with net.network_log_context(root):
                    dest = root / "_pbp_cache" / "games.parquet"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    nflverse.download_direct(_FakeSession(), "schedules", "games.parquet", dest)

            events = net.load_network_events(root)
            by_mod = {ev["module"]: ev for ev in events}
            for expected_mod in (
                "espn.scoreboard",
                "espn.injuries",
                "espn.credentials",
                "espn.discover.fan",
                "espn.discover.settings",
                "league.avatars",
                "pbp.probe_api",
                "pbp.download",
            ):
                self.assertIn(expected_mod, by_mod)
            # NO_PROXY respected for site.api.espn.com; proxy detected for others
            self.assertEqual(by_mod["espn.scoreboard"]["finalRoute"], "direct")
            self.assertEqual(by_mod["espn.injuries"]["finalRoute"], "direct")
            self.assertEqual(by_mod["espn.credentials"]["finalRoute"], "env_proxy")
            self.assertEqual(by_mod["espn.discover.fan"]["finalRoute"], "env_proxy")
            self.assertEqual(by_mod["pbp.probe_api"]["finalRoute"], "env_proxy")
            self.assertEqual(by_mod["pbp.download"]["finalRoute"], "env_proxy")


if __name__ == "__main__":
    unittest.main()
