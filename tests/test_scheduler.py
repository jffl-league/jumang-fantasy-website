"""离线单元测试：ESPN 风控请求头/熔断/抖动、nflverse ETag 探针与后台智能调度器。"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

from src.espn.client import ESPN_BROWSER_HEADERS
from src.pbp.nflverse import probe_release_etag
from src.server import ServerConfig, create_app
from src.server.scheduler import (
    BJT_TZ,
    DAILY_PBP_FALLBACK_ET_END_MIN,
    DAILY_PBP_FALLBACK_ET_START_MIN,
    ET_TZ,
    MAX_PROBE_RETRIES,
    NIGHT_GAME_FLOOR_ET_END_MIN,
    NIGHT_GAME_FLOOR_ET_START_MIN,
    POST_KICKOFF_MAX_HOURS,
    POST_KICKOFF_MIN_HOURS,
    RETRY_BACKOFF_RANGE_SECONDS,
    STAT_CORRECTION_ET_END_MIN,
    STAT_CORRECTION_ET_START_MIN,
    WEEK_OPEN_ET_END_MIN,
    WEEK_OPEN_ET_START_MIN,
    WEEK_ROLLOVER_ET_END_MIN,
    WEEK_ROLLOVER_ET_START_MIN,
    WEEK_ROLLOVER_MAX_RETRIES,
    WEEK_ROLLOVER_RETRY_RANGE_SECONDS,
    AutoSyncScheduler,
    check_rollover_settled,
    compute_daily_pbp_fallback_utc,
    compute_probe_start_utc,
    compute_stat_correction_utc,
    compute_week_rollover_utc,
)
from src.sync_multi import run_multi_sync
from tests.test_server import _asgi_get


class _FakeResp:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


class _FakeSession:
    def __init__(self, resp: _FakeResp | Exception) -> None:
        self._resp = resp
        self.calls: list[tuple[str, dict[str, str]]] = []

    def head(self, url: str, *, headers: dict[str, str], **_kwargs: Any) -> _FakeResp:
        self.calls.append((url, headers))
        if isinstance(self._resp, Exception):
            raise self._resp
        return self._resp


class TestEspnAntiBanAndProbe(unittest.TestCase):
    def test_browser_headers_are_realistic(self) -> None:
        self.assertIn("Chrome/", ESPN_BROWSER_HEADERS["User-Agent"])
        self.assertEqual(ESPN_BROWSER_HEADERS["Origin"], "https://fantasy.espn.com")
        self.assertEqual(ESPN_BROWSER_HEADERS["Referer"], "https://fantasy.espn.com/")
        self.assertIn("Accept-Language", ESPN_BROWSER_HEADERS)

    def test_probe_release_etag_states(self) -> None:
        s304 = _FakeSession(_FakeResp(304))
        res304 = probe_release_etag(
            "pbp", "play_by_play_2026.parquet", prev_etag='"abc"', session=s304
        )
        self.assertEqual(res304["status"], "not_modified")
        self.assertEqual(s304.calls[0][1].get("If-None-Match"), '"abc"')

        s_same = _FakeSession(_FakeResp(200, {"ETag": '"abc"'}))
        res_same = probe_release_etag(
            "pbp", "play_by_play_2026.parquet", prev_etag='"abc"', session=s_same
        )
        self.assertEqual(res_same["status"], "not_modified")

        s_chg = _FakeSession(_FakeResp(200, {"ETag": '"def"', "Content-Length": "123"}))
        res_chg = probe_release_etag(
            "pbp", "play_by_play_2026.parquet", prev_etag='"abc"', session=s_chg
        )
        self.assertEqual(res_chg["status"], "changed")
        self.assertEqual(res_chg["etag"], '"def"')

        s404 = _FakeSession(_FakeResp(404))
        self.assertEqual(
            probe_release_etag("pbp", "x.parquet", session=s404)["status"], "not_found"
        )

        s_err = _FakeSession(OSError("boom"))
        res_err = probe_release_etag("pbp", "x.parquet", session=s_err)
        self.assertEqual(res_err["status"], "error")

    def test_probe_release_etag_prefers_github_api_and_falls_back_on_rate_limit(self) -> None:
        class _ApiJsonResp:
            def __init__(self, status_code: int, payload: dict[str, Any] | None = None) -> None:
                self.status_code = status_code
                self._payload = payload or {}
                self.headers: dict[str, str] = {}

            def json(self) -> dict[str, Any]:
                return self._payload

        class _ApiSession:
            def __init__(self, get_resp: _ApiJsonResp, head_resp: _FakeResp | None = None) -> None:
                self._get_resp = get_resp
                self._head_resp = head_resp or _FakeResp(200, {"ETag": '"fallback"'})
                self.get_calls = 0
                self.head_calls = 0

            def get(self, _url: str, **_kw: Any) -> _ApiJsonResp:
                self.get_calls += 1
                return self._get_resp

            def head(self, _url: str, **_kw: Any) -> _FakeResp:
                self.head_calls += 1
                return self._head_resp

        # 1) changed via asset digest
        s_chg = _ApiSession(
            _ApiJsonResp(
                200,
                {
                    "assets": [
                        {"name": "play_by_play_2026.parquet", "digest": "sha256:aaa", "size": 99}
                    ]
                },
            )
        )
        r_chg = probe_release_etag(
            "pbp", "play_by_play_2026.parquet", prev_etag="sha256:old", session=s_chg
        )
        self.assertEqual(r_chg["status"], "changed")
        self.assertEqual(r_chg["etag"], "sha256:aaa")
        self.assertEqual(s_chg.get_calls, 1)
        self.assertEqual(s_chg.head_calls, 0)

        # 2) not_modified when digest matches
        r_same = probe_release_etag(
            "pbp", "play_by_play_2026.parquet", prev_etag="sha256:aaa", session=s_chg
        )
        self.assertEqual(r_same["status"], "not_modified")

        # 3) not_found when asset missing
        r_miss = probe_release_etag("pbp", "missing.parquet", session=s_chg)
        self.assertEqual(r_miss["status"], "not_found")

        # 4) 403 rate limit falls back cleanly to direct HEAD
        s_rl = _ApiSession(_ApiJsonResp(403), _FakeResp(200, {"ETag": '"fallback-etag"'}))
        r_rl = probe_release_etag("pbp", "play_by_play_2026.parquet", session=s_rl)
        self.assertEqual(r_rl["status"], "changed")
        self.assertEqual(r_rl["etag"], '"fallback-etag"')
        self.assertEqual(s_rl.get_calls, 1)
        self.assertEqual(s_rl.head_calls, 1)

    def test_multi_sync_jitter_and_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config" / "leagues").mkdir(parents=True)
            (root / "config" / "rules").mkdir(parents=True)
            (root / "config" / "league.json").write_text(
                json.dumps({"defaultLeague": "elite", "leagues": ["elite", "rookie", "salarycap"]}),
                encoding="utf-8",
            )
            (root / "config" / "rules" / "common.json").write_text("{}", encoding="utf-8")
            for slug in ("elite", "rookie", "salarycap"):
                (root / "config" / "leagues" / f"{slug}.json").write_text(
                    json.dumps({"slug": slug, "syncEnabled": True}),
                    encoding="utf-8",
                )

            sleeps: list[float] = []
            called_leagues: list[str] = []

            def fake_single_ok(*_a: Any, **kw: Any) -> tuple[int, dict[str, Any]]:
                ns = _a[0]
                called_leagues.append(ns.league)
                return 0, {"status": "NO_CHANGE", "changed": False}

            args = argparse.Namespace(
                root=str(root),
                dry_run=False,
                all_leagues=True,
                league_jitter_min=8.0,
                league_jitter_max=20.0,
                json_only=True,
            )
            with (
                mock.patch("src.sync.run_single_sync", side_effect=fake_single_ok),
                redirect_stdout(io.StringIO()),
            ):
                rc = run_multi_sync(
                    args,
                    runner=lambda _c, _d: (0, "", ""),
                    sleep_fn=sleeps.append,
                    rng=random.Random(7),
                )
            self.assertEqual(rc, 0)
            self.assertEqual(called_leagues, ["elite", "rookie", "salarycap"])
            self.assertEqual(len(sleeps), 2)
            self.assertTrue(all(8.0 <= s <= 20.0 for s in sleeps))

            # Circuit breaker trips on RATE_LIMITED (exitCode=9) on first league
            sleeps.clear()
            called_leagues.clear()
            buf = io.StringIO()

            def fake_single_429(*_a: Any, **kw: Any) -> tuple[int, dict[str, Any]]:
                ns = _a[0]
                called_leagues.append(ns.league)
                return 9, {"status": "RATE_LIMITED", "changed": False}

            with (
                mock.patch("src.sync.run_single_sync", side_effect=fake_single_429),
                redirect_stdout(buf),
            ):
                rc_cb = run_multi_sync(
                    args,
                    runner=lambda _c, _d: (0, "", ""),
                    sleep_fn=sleeps.append,
                    rng=random.Random(7),
                )
            self.assertEqual(rc_cb, 9)
            self.assertEqual(called_leagues, ["elite"])
            self.assertEqual(sleeps, [])
            sync_line = next(
                line for line in buf.getvalue().splitlines() if line.startswith("SYNC_RESULT ")
            )
            payload = json.loads(sync_line[len("SYNC_RESULT ") :])
            self.assertTrue(payload["circuitBreaker"]["tripped"])
            self.assertEqual(payload["leagues"]["rookie"]["status"], "SKIPPED_CIRCUIT_BREAKER")
            self.assertEqual(payload["leagues"]["salarycap"]["status"], "SKIPPED_CIRCUIT_BREAKER")

    def test_multi_sync_smart_jitter_subtracts_post_fetch_elapsed_and_skips_on_skip_fetch(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config" / "leagues").mkdir(parents=True)
            (root / "config" / "rules").mkdir(parents=True)
            (root / "config" / "league.json").write_text(
                json.dumps({"defaultLeague": "elite", "leagues": ["elite", "rookie"]}),
                encoding="utf-8",
            )
            (root / "config" / "rules" / "common.json").write_text("{}", encoding="utf-8")
            for slug in ("elite", "rookie"):
                (root / "config" / "leagues" / f"{slug}.json").write_text(
                    json.dumps({"slug": slug, "syncEnabled": True}),
                    encoding="utf-8",
                )

            # 1) League 1 took 27s total with 2s fetch -> 25s post-fetch >= 12s jitter -> 0 sleep
            sleeps: list[float] = []
            ticks = iter([100.0, 127.0, 130.0, 135.0])

            def fake_slow_post(*_a: Any, **_kw: Any) -> tuple[int, dict[str, Any]]:
                return 0, {
                    "status": "SYNCED",
                    "changed": True,
                    "steps": {"fetch": {"durationSec": 2.0}},
                }

            args = argparse.Namespace(
                root=str(root),
                dry_run=False,
                all_leagues=True,
                league_jitter_min=12.0,
                league_jitter_max=12.0,
                json_only=True,
            )
            with (
                mock.patch("src.sync.run_single_sync", side_effect=fake_slow_post),
                redirect_stdout(io.StringIO()),
            ):
                rc1 = run_multi_sync(
                    args,
                    runner=lambda _c, _d: (0, "", ""),
                    sleep_fn=sleeps.append,
                    mono_clock=lambda: next(ticks),
                )
            self.assertEqual(rc1, 0)
            self.assertEqual(sleeps, [])

            # 2) League 1 took 5s total with 2s fetch -> 3s post-fetch -> sleep remaining 9.0s
            sleeps.clear()
            ticks2 = iter([200.0, 205.0, 210.0, 212.0])
            with (
                mock.patch("src.sync.run_single_sync", side_effect=fake_slow_post),
                redirect_stdout(io.StringIO()),
            ):
                rc2 = run_multi_sync(
                    args,
                    runner=lambda _c, _d: (0, "", ""),
                    sleep_fn=sleeps.append,
                    mono_clock=lambda: next(ticks2),
                )
            self.assertEqual(rc2, 0)
            self.assertEqual(sleeps, [9.0])

            # 3) skip_fetch=True never sleeps
            sleeps.clear()
            args_skip = argparse.Namespace(**{**vars(args), "skip_fetch": True})
            with (
                mock.patch("src.sync.run_single_sync", side_effect=fake_slow_post),
                redirect_stdout(io.StringIO()),
            ):
                rc3 = run_multi_sync(
                    args_skip,
                    runner=lambda _c, _d: (0, "", ""),
                    sleep_fn=sleeps.append,
                )
            self.assertEqual(rc3, 0)
            self.assertEqual(sleeps, [])


class TestAutoSyncScheduler(unittest.TestCase):
    def test_probe_start_window_is_deterministic_in_range(self) -> None:
        from datetime import UTC

        self.assertEqual(POST_KICKOFF_MIN_HOURS, 4.0)
        self.assertEqual(POST_KICKOFF_MAX_HOURS, 4.5)
        self.assertEqual(RETRY_BACKOFF_RANGE_SECONDS, (20.0 * 60.0, 40.0 * 60.0))
        self.assertEqual(MAX_PROBE_RETRIES, 12)

        # 1) Regular SNF in EST (20:20 EST -> floor next day 00:45..01:05 EST)
        gday = date(2026, 12, 20)
        kickoff = datetime(2026, 12, 21, 1, 20)
        p1 = compute_probe_start_utc(gday, kickoff, season=2026)
        p2 = compute_probe_start_utc(gday, kickoff, season=2026)
        self.assertEqual(p1, p2)
        p1_et = p1.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(p1_et.date(), date(2026, 12, 21))
        p1_min = p1_et.hour * 60 + p1_et.minute
        self.assertGreaterEqual(p1_min, NIGHT_GAME_FLOOR_ET_START_MIN)
        self.assertLessEqual(p1_min, NIGHT_GAME_FLOOR_ET_END_MIN)

        # 2) Regular TNF in EDT (20:15 EDT -> floor next day 00:45..01:05 EDT)
        thu_edt = date(2026, 10, 8)
        thu_edt_ko = datetime(2026, 10, 9, 0, 15)  # 20:15 EDT
        p_thu = compute_probe_start_utc(thu_edt, thu_edt_ko, season=2026)
        p_thu_et = p_thu.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(p_thu_et.date(), date(2026, 10, 9))
        self.assertGreaterEqual(p_thu_et.hour * 60 + p_thu_et.minute, NIGHT_GAME_FLOOR_ET_START_MIN)
        self.assertLessEqual(p_thu_et.hour * 60 + p_thu_et.minute, NIGHT_GAME_FLOOR_ET_END_MIN)

        # 3) Late MNF doubleheader (21:00 EDT -> +4.0..4.5h >= 00:45..01:05 EDT floor)
        mon_late = date(2026, 10, 12)
        mon_late_ko = datetime(2026, 10, 13, 1, 0)  # 21:00 EDT
        p_mon = compute_probe_start_utc(mon_late, mon_late_ko, season=2026)
        hours_mon = (p_mon - mon_late_ko).total_seconds() / 3600.0
        self.assertGreaterEqual(hours_mon, POST_KICKOFF_MIN_HOURS)
        self.assertLessEqual(hours_mon, POST_KICKOFF_MAX_HOURS)

        # 4) Sunday afternoon without SNF (16:25 EST -> plain +4.0..4.5h)
        sun_pm = date(2026, 12, 27)
        sun_pm_ko = datetime(2026, 12, 27, 21, 25)  # 16:25 EST
        p_pm = compute_probe_start_utc(sun_pm, sun_pm_ko, season=2026)
        hours_pm = (p_pm - sun_pm_ko).total_seconds() / 3600.0
        self.assertGreaterEqual(hours_pm, POST_KICKOFF_MIN_HOURS)
        self.assertLessEqual(hours_pm, POST_KICKOFF_MAX_HOURS)

    def test_scheduler_backoff_sync_and_pause(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            db_path = Path(tmp) / "data" / "prod.db"
            pause_file = Path(tmp) / "sync.paused"
            gday = date(2026, 12, 20)
            kickoff = datetime(2026, 12, 21, 1, 20)
            base_start = compute_probe_start_utc(gday, kickoff, season=2026)

            probe_responses = [
                {"status": "not_modified", "etag": '"v0"'},
                {"status": "changed", "etag": '"v1"'},
            ]
            sync_calls = 0

            def fake_probe(_t: str, _n: str, _p: str | None) -> dict[str, Any]:
                return probe_responses.pop(0)

            def fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=db_path,
                pause_file=pause_file,
                season=2026,
                enabled=True,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=fake_probe,
                sync_runner=fake_sync,
                rng=random.Random(1),
            )

            # Before window -> wait
            self.assertEqual(
                sched.run_once(now_utc=base_start - timedelta(minutes=10)), "waiting_window"
            )
            self.assertEqual(sync_calls, 0)

            # First probe not_modified -> retry_scheduled
            self.assertEqual(sched.run_once(now_utc=base_start), "retry_scheduled")
            st = sched.get_runtime_state()
            self.assertEqual(st.retry_attempt, 1)
            assert st.next_check_at_utc is not None
            next_dt = datetime.strptime(st.next_check_at_utc, "%Y-%m-%dT%H:%M:%SZ")
            wait_seconds = (next_dt - base_start).total_seconds()
            self.assertGreaterEqual(wait_seconds, RETRY_BACKOFF_RANGE_SECONDS[0])
            self.assertLessEqual(wait_seconds, RETRY_BACKOFF_RANGE_SECONDS[1])
            self.assertEqual(
                sched.run_once(now_utc=next_dt - timedelta(seconds=5)), "waiting_window"
            )

            # Pause sentinel blocks before probe
            pause_file.write_text("", encoding="utf-8")
            self.assertEqual(sched.run_once(now_utc=next_dt), "paused_by_sentinel")
            pause_file.unlink()

            # Second probe changed -> triggers sync and persists state
            self.assertEqual(sched.run_once(now_utc=next_dt), "synced")
            self.assertEqual(sync_calls, 1)
            self.assertEqual(sched.get_runtime_state().last_synced_gameday, gday.isoformat())
            self.assertEqual(sched.run_once(now_utc=next_dt + timedelta(hours=1)), "idle")

    def test_scheduler_exhausts_after_max_retries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gday = date(2026, 12, 20)
            kickoff = datetime(2026, 12, 21, 1, 20)
            now = compute_probe_start_utc(gday, kickoff, season=2026)
            sched = AutoSyncScheduler(
                root=Path(tmp),
                db_path=Path(tmp) / "prod.db",
                season=2026,
                enabled=True,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                sync_runner=lambda: {"status": "SYNCED", "exitCode": 0},
                rng=random.Random(3),
            )
            for _ in range(MAX_PROBE_RETRIES):
                self.assertEqual(sched.run_once(now_utc=now), "retry_scheduled")
                nxt = sched.get_runtime_state().next_check_at_utc
                assert nxt is not None
                now = datetime.strptime(nxt, "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(sched.run_once(now_utc=now), "exhausted")

    def test_scheduler_rate_limit_and_auth_hold_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gday = date(2026, 12, 20)
            kickoff = datetime(2026, 12, 21, 1, 20)
            now = compute_probe_start_utc(gday, kickoff, season=2026)
            env_file = Path(tmp) / "main.env"
            env_file.write_text("ESPN_SWID=a\n", encoding="utf-8")
            os.utime(env_file, (1000.0, 1000.0))

            # 1) RATE_LIMITED -> 6h cooldown
            s_rl = AutoSyncScheduler(
                root=Path(tmp),
                db_path=Path(tmp) / "rl" / "prod.db",
                season=2026,
                enabled=True,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"v1"'},
                sync_runner=lambda: {
                    "status": "RATE_LIMITED",
                    "exitCode": 9,
                    "circuitTripped": True,
                },
            )
            self.assertEqual(s_rl.run_once(now_utc=now), "circuit_tripped")
            self.assertEqual(s_rl.run_once(now_utc=now + timedelta(hours=2)), "cooldown_rate_limit")

            # 2) AUTH_FAILED -> auth_hold until env_file mtime advances
            sync_outcome = {"status": "AUTH_FAILED", "exitCode": 4, "circuitTripped": True}
            s_auth = AutoSyncScheduler(
                root=Path(tmp),
                db_path=Path(tmp) / "auth" / "prod.db",
                env_file=env_file,
                season=2026,
                enabled=True,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"v1"'},
                sync_runner=lambda: sync_outcome,
            )
            self.assertEqual(s_auth.run_once(now_utc=now), "circuit_tripped")
            self.assertEqual(
                s_auth.run_once(now_utc=now + timedelta(hours=10)), "cooldown_auth_hold"
            )
            # Updating env_file mtime auto-clears auth_hold
            os.utime(env_file, (2000.0, 2000.0))
            sync_outcome = {"status": "SYNCED", "exitCode": 0, "changed": True}
            self.assertEqual(s_auth.run_once(now_utc=now + timedelta(hours=11)), "synced")

    def test_health_endpoint_exposes_scheduler_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ServerConfig(
                root=Path(tmp),
                db_path=Path(tmp) / "prod.db",
                site_dir=Path(tmp),
                env_name="dev",
                default_league="elite",
                auto_sync=False,
            )
            app = create_app(cfg)
            status, _, body = _asgi_get(app, "/api/health")
            self.assertEqual(status, 200)
            payload = json.loads(body.decode("utf-8"))
            self.assertEqual(payload["scheduler"], {"enabled": False})

    def test_scheduler_logs_transitions_deduplicates_waits_and_rotates(self) -> None:
        from src.server.scheduler import _append_rotating_log

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            db_path = root / "data" / "prod.db"
            gday = date(2026, 12, 20)
            kickoff = datetime(2026, 12, 20, 21, 25, 0)
            probe_calls = 0

            def fake_probe(_t: str, _n: str, _p: str | None) -> dict[str, Any]:
                nonlocal probe_calls
                probe_calls += 1
                if probe_calls == 1:
                    return {"status": "not_modified", "etag": None}
                return {"status": "changed", "etag": '"etag-w15"'}

            s = AutoSyncScheduler(
                root=root,
                db_path=db_path,
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=fake_probe,
                sync_runner=lambda: {"status": "SYNCED", "exitCode": 0, "changed": True},
                rng=random.Random(42),
            )
            self.assertEqual(s.log_file, (root / "logs" / "auto-sync.log").resolve())

            # Repeated waiting_window calls only emit one log line (no 60s spam)
            early = kickoff + timedelta(hours=2)
            self.assertEqual(s.run_once(now_utc=early), "waiting_window")
            self.assertEqual(s.run_once(now_utc=early + timedelta(minutes=1)), "waiting_window")
            waiting_lines = [
                ln
                for ln in s.log_file.read_text(encoding="utf-8").splitlines()
                if "waiting window" in ln
            ]
            self.assertEqual(len(waiting_lines), 1)

            # Probe not_modified -> retry_scheduled -> probe changed -> synced
            t_probe = kickoff + timedelta(hours=6)
            self.assertEqual(s.run_once(now_utc=t_probe), "retry_scheduled")
            self.assertEqual(s.run_once(now_utc=t_probe + timedelta(hours=2)), "synced")
            log_text = s.log_file.read_text(encoding="utf-8")
            self.assertIn("probe pbp/", log_text)
            self.assertIn("retry scheduled:", log_text)
            self.assertIn("sync pipeline triggered:", log_text)
            self.assertIn("sync pipeline completed:", log_text)

            # Rotation caps backup count cleanly
            rot = Path(tmp) / "rot.log"
            for i in range(12):
                _append_rotating_log(rot, f"line-{i}-" + ("x" * 60), max_bytes=160, backup_count=2)
            self.assertTrue(rot.is_file())
            self.assertTrue(rot.with_name("rot.log.1").is_file())
            self.assertTrue(rot.with_name("rot.log.2").is_file())
            self.assertFalse(rot.with_name("rot.log.3").exists())

    def test_fresh_boot_sync_covers_latest_past_gameday_and_logs_failure_detail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            thu = date(2026, 12, 17)
            thu_ko = datetime(2026, 12, 18, 1, 15, 0)
            sun = date(2026, 12, 20)
            sun_ko = datetime(2026, 12, 20, 21, 25, 0)
            now = datetime(2026, 12, 21, 7, 30, 0)

            s_ok = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(thu, thu_ko), (sun, sun_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"w15-sun"'},
                sync_runner=lambda: {"status": "SYNCED", "exitCode": 0, "changed": True},
                rng=random.Random(1),
            )
            self.assertEqual(s_ok.run_once(now_utc=now), "synced")
            self.assertEqual(s_ok.get_runtime_state().last_synced_gameday, "2026-12-20")
            self.assertEqual(s_ok.run_once(now_utc=now + timedelta(minutes=1)), "idle")

            s_fail = AutoSyncScheduler(
                root=root,
                db_path=root / "fail" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(sun, sun_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"w15-sun"'},
                sync_runner=lambda: {
                    "status": "SYNC_FAILED",
                    "exitCode": -6,
                    "detail": "salarycap(exit=-6,status=LONG_FAILED)",
                },
                rng=random.Random(1),
            )
            self.assertEqual(s_fail.run_once(now_utc=now), "retry_scheduled")
            self.assertIn(
                "salarycap(exit=-6,status=LONG_FAILED)",
                s_fail.log_file.read_text(encoding="utf-8"),
            )

    def test_run_prod_sync_pipeline_partial_ingest_and_structured_detail(self) -> None:
        from src.server.scheduler import _format_sync_failure_detail, run_prod_sync_pipeline

        parsed_partial = {
            "status": "PARTIAL_FAILED",
            "exitCode": -6,
            "changed": True,
            "circuitBreaker": {"tripped": False},
            "leagues": {
                "elite": {
                    "status": "LONG_FAILED",
                    "exitCode": -6,
                    "steps": {
                        "pbp": {"status": "BUILT", "exitCode": 0},
                        "long": {"exitCode": -6, "stderr": "sharp abort\nSIGABRT"},
                    },
                },
                "rookie": {"status": "SYNCED", "exitCode": 0, "steps": {}},
            },
        }
        detail = _format_sync_failure_detail(parsed_partial, "noisy tail ignored")
        self.assertIn("elite(exit=-6,status=LONG_FAILED, long=sharp abort SIGABRT)", detail)
        self.assertNotIn("noisy tail ignored", detail)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            ingested: list[Path] = []
            seen_cmds: list[list[str]] = []
            seen_envs: list[dict[str, str] | None] = []

            def _fake_subprocess(cmd: list[str], **kw: Any) -> Any:
                seen_cmds.append(list(cmd))
                seen_envs.append(kw.get("env"))
                return mock.Mock(
                    returncode=-6,
                    stdout=f"SYNC_RESULT {json.dumps(parsed_partial)}\n",
                    stderr="",
                )

            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "NODE_CHANNEL_FD": "3",
                        "NODE_CHANNEL_SERIALIZATION_MODE": "json",
                        "JFFL_KEEP_TEST": "ok",
                    },
                    clear=False,
                ),
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_subprocess),
                mock.patch(
                    "src.server.scheduler.ingest_workspace",
                    side_effect=lambda _r, db_path: ingested.append(db_path),
                ),
            ):
                res_partial = run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)

            self.assertEqual(res_partial["exitCode"], -6)
            self.assertTrue(res_partial["changed"])
            self.assertFalse(res_partial["circuitTripped"])
            self.assertIn("sharp abort SIGABRT", res_partial["detail"])
            self.assertEqual(len(seen_cmds), 1)
            self.assertIn("--skip-long", seen_cmds[0])
            self.assertNotIn(["npm", "run", "build:web"], seen_cmds)
            self.assertEqual(ingested, [prod_db, dev_db])
            self.assertEqual(len(seen_envs), 1)
            for child_env in seen_envs:
                assert child_env is not None
                self.assertNotIn("NODE_CHANNEL_FD", child_env)
                self.assertNotIn("NODE_CHANNEL_SERIALIZATION_MODE", child_env)
                self.assertEqual(child_env.get("JFFL_KEEP_TEST"), "ok")

            # Circuit breaker tripped -> must NOT ingest or render long reports
            ingested.clear()
            cb_payload = {
                "status": "RATE_LIMITED",
                "exitCode": 9,
                "changed": True,
                "circuitBreaker": {"tripped": True, "reason": "RATE_LIMITED"},
            }
            with (
                mock.patch(
                    "src.server.scheduler.subprocess.run",
                    return_value=mock.Mock(
                        returncode=9,
                        stdout=f"SYNC_RESULT {json.dumps(cb_payload)}\n",
                        stderr="",
                    ),
                ),
                mock.patch(
                    "src.server.scheduler.ingest_workspace",
                    side_effect=lambda _r, db_path: ingested.append(db_path),
                ),
            ):
                res_cb = run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)

            self.assertTrue(res_cb["circuitTripped"])
            self.assertEqual(ingested, [])

    def test_run_prod_sync_pipeline_ingests_before_long_reports(self) -> None:
        from src.server.scheduler import run_prod_sync_pipeline

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            events: list[str] = []
            seen_cmds: list[list[str]] = []

            sync_payload = {
                "status": "SYNCED",
                "exitCode": 0,
                "changed": True,
                "leagues": {"elite": {"steps": {"pbp": {"status": "BUILT", "week": 16}}}},
            }

            def _fake_sub(cmd: list[str], **_kw: Any) -> Any:
                seen_cmds.append(list(cmd))
                events.append("sync")
                return mock.Mock(
                    returncode=0,
                    stdout=f"SYNC_RESULT {json.dumps(sync_payload)}\n",
                    stderr="",
                )

            def _fake_ingest(_r: Path, db_path: Path) -> None:
                events.append(f"ingest:{db_path.name}")

            def _fake_long(_r: Path, **_kw: Any) -> dict[str, Any]:
                events.append("long")
                return {"status": "BUILT", "built": ["elite"]}

            with (
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_sub),
                mock.patch("src.server.scheduler.ingest_workspace", side_effect=_fake_ingest),
                mock.patch("src.sync_long.render_all_long_reports", side_effect=_fake_long),
            ):
                res = run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)

            self.assertEqual(res["exitCode"], 0)
            self.assertTrue(res["changed"])
            self.assertEqual(events, ["sync", "ingest:prod.db", "ingest:dev.db", "long"])
            self.assertIn("--skip-long", seen_cmds[0])
            self.assertIn("--ingest-db", seen_cmds[0])
            self.assertIn(str(prod_db), seen_cmds[0])
            self.assertIn(str(dev_db), seen_cmds[0])
            self.assertEqual(res["longReports"]["status"], "BUILT")

            # skip_long=True skips post-ingest long-report rendering
            events.clear()
            seen_cmds.clear()
            with (
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_sub),
                mock.patch("src.server.scheduler.ingest_workspace", side_effect=_fake_ingest),
                mock.patch("src.sync_long.render_all_long_reports", side_effect=_fake_long),
            ):
                res_fast = run_prod_sync_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    checkpoint="A",
                    skip_pbp=True,
                    skip_long=True,
                    skip_atlas=True,
                )

            self.assertEqual(events, ["sync", "ingest:prod.db", "ingest:dev.db"])
            self.assertIn("--skip-pbp", seen_cmds[0])
            self.assertIn("--skip-long", seen_cmds[0])
            self.assertIn("--skip-atlas", seen_cmds[0])
            self.assertNotIn("longReports", res_fast)

            # changed=False skips both ingest (when DB exists) and long reports
            prod_db.parent.mkdir(parents=True, exist_ok=True)
            prod_db.write_bytes(b"sqlite")
            dev_db.write_bytes(b"sqlite")
            events.clear()
            with (
                mock.patch(
                    "src.server.scheduler.subprocess.run",
                    return_value=mock.Mock(
                        returncode=0,
                        stdout='SYNC_RESULT {"status":"NO_CHANGE","changed":false}\n',
                        stderr="",
                    ),
                ),
                mock.patch("src.server.scheduler.ingest_workspace", side_effect=_fake_ingest),
                mock.patch("src.sync_long.render_all_long_reports", side_effect=_fake_long),
            ):
                run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)
            self.assertEqual(events, [])

    def test_scheduler_uses_post_sync_clock_for_failure_timestamp_and_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            gday = date(2026, 12, 21)
            kickoff = datetime(2026, 12, 22, 1, 15, 0)
            t_start = datetime(2026, 12, 22, 6, 32, 58)
            t_end = t_start + timedelta(minutes=13)
            current = [t_start]

            def _slow_failing_sync() -> dict[str, Any]:
                current[0] = t_end
                return {
                    "status": "SYNC_FAILED",
                    "exitCode": 1,
                    "detail": "boom",
                }

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"v2"'},
                sync_runner=_slow_failing_sync,
                clock=lambda: current[0],
                rng=random.Random(5),
            )
            self.assertEqual(sched.run_once(), "retry_scheduled")
            st = sched.get_runtime_state()
            self.assertEqual(st.last_run_at_utc, "2026-12-22T06:45:58Z")
            assert st.next_check_at_utc is not None
            next_dt = datetime.strptime(st.next_check_at_utc, "%Y-%m-%dT%H:%M:%SZ")
            self.assertGreaterEqual(
                (next_dt - t_end).total_seconds(), RETRY_BACKOFF_RANGE_SECONDS[0]
            )
            log_text = sched.log_file.read_text(encoding="utf-8")
            self.assertIn("2026-12-22T06:32:58Z", log_text)
            self.assertIn("2026-12-22T06:45:58Z] [WARN] sync pipeline failed:", log_text)

    def test_runtime_state_and_ops_not_blocked_during_probe_or_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            db_path = root / "data" / "prod.db"
            site_dir = root / "dist"
            site_dir.mkdir(parents=True, exist_ok=True)
            (site_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            gday = date(2026, 12, 21)
            kickoff = datetime(2026, 12, 22, 1, 15, 0)
            now = compute_probe_start_utc(gday, kickoff, season=2026)

            probe_entered = threading.Event()
            probe_release = threading.Event()
            sync_entered = threading.Event()
            sync_release = threading.Event()
            outcome: list[str] = []

            def _blocking_probe(_t: str, _n: str, _p: str | None) -> dict[str, Any]:
                probe_entered.set()
                probe_release.wait(timeout=5.0)
                return {"status": "changed", "etag": '"v-live"'}

            def _blocking_sync() -> dict[str, Any]:
                sync_entered.set()
                sync_release.wait(timeout=5.0)
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=db_path,
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=_blocking_probe,
                sync_runner=_blocking_sync,
                rng=random.Random(11),
            )
            cfg = ServerConfig(
                root=root,
                db_path=db_path,
                site_dir=site_dir,
                env_name="prod",
                default_league="elite",
                auto_sync=False,
                ops_token="ops-test-token",
            )
            app = create_app(cfg)
            app.state.scheduler = sched

            worker = threading.Thread(
                target=lambda: outcome.append(sched.run_once(now_utc=now)),
                daemon=True,
            )
            worker.start()
            try:
                self.assertTrue(probe_entered.wait(timeout=3.0))
                self.assertEqual(sched.get_runtime_state().phase, "probing")
                probe_release.set()

                self.assertTrue(sync_entered.wait(timeout=3.0))
                self.assertEqual(sched.get_runtime_state().phase, "syncing")

                st_h, _, body_h = _asgi_get(app, "/api/health")
                self.assertEqual(st_h, 200)
                self.assertEqual(
                    json.loads(body_h.decode("utf-8"))["scheduler"]["phase"], "syncing"
                )

                st_o, _, body_o = _asgi_get(
                    app,
                    "/api/ops/overview",
                    headers={"Authorization": "Bearer ops-test-token"},
                )
                self.assertEqual(st_o, 200)
                self.assertEqual(
                    json.loads(body_o.decode("utf-8"))["scheduler"]["phase"], "syncing"
                )
            finally:
                probe_release.set()
                sync_release.set()
                worker.join(timeout=5.0)

            self.assertEqual(outcome, ["synced"])
            self.assertEqual(sched.get_runtime_state().phase, "synced")

    def test_tuesday_rollover_window_lifecycle_and_checkpoint_f(self) -> None:
        from datetime import UTC

        from src.server.scheduler import format_utc_iso, run_prod_sync_pipeline

        tue_est = date(2026, 12, 22)
        r1 = compute_week_rollover_utc(tue_est, season=2026)
        r2 = compute_week_rollover_utc(tue_est, season=2026)
        self.assertEqual(r1, r2)
        r1_et = r1.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(r1_et.date(), tue_est)
        et_min = r1_et.hour * 60 + r1_et.minute
        self.assertGreaterEqual(et_min, WEEK_ROLLOVER_ET_START_MIN)
        self.assertLessEqual(et_min, WEEK_ROLLOVER_ET_END_MIN)
        # EST -> 16:25..16:50 BJT
        r1_bjt = r1.replace(tzinfo=UTC).astimezone(BJT_TZ)
        self.assertTrue(16 * 60 + 25 <= r1_bjt.hour * 60 + r1_bjt.minute <= 16 * 60 + 50)

        # EDT Tuesday -> 03:25..03:50 EDT = 15:25..15:50 BJT
        tue_edt = date(2026, 10, 13)
        r_edt = compute_week_rollover_utc(tue_edt, season=2026)
        r_edt_et = r_edt.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(r_edt_et.date(), tue_edt)
        self.assertGreaterEqual(r_edt_et.hour * 60 + r_edt_et.minute, WEEK_ROLLOVER_ET_START_MIN)
        self.assertLessEqual(r_edt_et.hour * 60 + r_edt_et.minute, WEEK_ROLLOVER_ET_END_MIN)
        r_edt_bjt = r_edt.replace(tzinfo=UTC).astimezone(BJT_TZ)
        self.assertTrue(15 * 60 + 25 <= r_edt_bjt.hour * 60 + r_edt_bjt.minute <= 15 * 60 + 50)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mon = date(2026, 12, 21)
            mon_ko = datetime(2026, 12, 22, 1, 15, 0)
            thu = date(2026, 12, 24)
            thu_ko = datetime(2026, 12, 25, 1, 15, 0)
            sync_calls = 0

            def fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(mon, mon_ko), (thu, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"mnf"'},
                sync_runner=fake_sync,
            )

            # Monday MNF completes at its post-kickoff probe window (~00:45-01:05 EST / 05:45-06:05 UTC)
            mnf_start = compute_probe_start_utc(mon, mon_ko, season=2026)
            self.assertEqual(sched.run_once(now_utc=mnf_start), "synced")
            self.assertEqual(sync_calls, 1)

            # Tuesday morning ET (30m after MNF sync) waits specifically for Tuesday rollover window
            self.assertEqual(
                sched.run_once(now_utc=mnf_start + timedelta(minutes=30)), "waiting_window"
            )
            st_wait = sched.get_runtime_state()
            self.assertEqual(st_wait.target_gameday, "2026-12-22")
            self.assertEqual(st_wait.next_check_at_utc, format_utc_iso(r1))

            # At rollover window -> triggers week_rollover and persists lastWeekRolloverDate
            self.assertEqual(sched.run_once(now_utc=r1), "week_rollover")
            self.assertEqual(sync_calls, 2)
            self.assertEqual(sched.get_runtime_state().phase, "week_rollover")
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted.get("lastWeekRolloverDate"), "2026-12-22")

            # Later Tuesday tick does not repeat rollover
            self.assertEqual(sched.run_once(now_utc=r1 + timedelta(minutes=30)), "waiting_window")
            self.assertEqual(sync_calls, 2)
            self.assertEqual(sched.get_runtime_state().target_gameday, "2026-12-24")

            # Off-season Tuesday (no game in past 3 days) stays idle
            off_sched = AutoSyncScheduler(
                root=root,
                db_path=root / "off" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [
                    (date(2026, 12, 10), datetime(2026, 12, 11, 1, 15))
                ],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": None},
                sync_runner=fake_sync,
            )
            self.assertEqual(off_sched.run_once(now_utc=r1), "idle")
            self.assertEqual(sync_calls, 2)

            # run_prod_sync_pipeline passes --checkpoint F when requested
            seen_cmds: list[list[str]] = []

            def _fake_run(cmd: list[str], **_kw: Any) -> Any:
                seen_cmds.append(list(cmd))
                return mock.Mock(
                    returncode=0,
                    stdout='SYNC_RESULT {"status":"NO_CHANGE","changed":false}\n',
                    stderr="",
                )

            with (
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_run),
                mock.patch("src.server.scheduler.ingest_workspace"),
            ):
                run_prod_sync_pipeline(root, root / "cp" / "prod.db", checkpoint="F")
            self.assertEqual(len(seen_cmds), 1)
            self.assertIn("--ignore-window", seen_cmds[0])
            self.assertNotIn("--force", seen_cmds[0])
            self.assertIn("--checkpoint", seen_cmds[0])
            idx = seen_cmds[0].index("--checkpoint")
            self.assertEqual(seen_cmds[0][idx + 1], "F")

            # NO_CHANGE with existing prod.db/dev.db skips build:web and ingest_workspace
            cp_dir = root / "cp"
            cp_dir.mkdir(parents=True, exist_ok=True)
            prod_db = cp_dir / "prod.db"
            dev_db = cp_dir / "dev.db"
            prod_db.write_bytes(b"sqlite")
            dev_db.write_bytes(b"sqlite")
            no_change_cmds: list[list[str]] = []

            def _fake_nc(cmd: list[str], **_kw: Any) -> Any:
                no_change_cmds.append(list(cmd))
                return mock.Mock(
                    returncode=0,
                    stdout='SYNC_RESULT {"status":"NO_CHANGE","changed":false}\n',
                    stderr="",
                )

            with (
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_nc),
                mock.patch("src.server.scheduler.ingest_workspace") as mock_ingest,
            ):
                run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)
            self.assertEqual(len(no_change_cmds), 1)
            mock_ingest.assert_not_called()

            # Missing prod.db still triggers initial ingest even when changed=False
            prod_db.unlink()
            with (
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_nc),
                mock.patch("src.server.scheduler.ingest_workspace") as mock_ingest2,
            ):
                run_prod_sync_pipeline(root, prod_db, mirror_db_path=dev_db)
            self.assertEqual(mock_ingest2.call_count, 1)
            self.assertEqual(mock_ingest2.call_args.kwargs["db_path"], prod_db)

    def test_weekly_open_waiting_window_and_external_state_hot_reload(self) -> None:
        from datetime import UTC

        from src.server.scheduler import (
            compute_weekly_open_utc,
            format_utc_iso,
            record_external_sync_result,
        )

        # Verify ET anchoring across EST and EDT
        open_est = compute_weekly_open_utc(date(2026, 12, 24), season=2026)
        open_est_et = open_est.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertGreaterEqual(open_est_et.hour * 60 + open_est_et.minute, WEEK_OPEN_ET_START_MIN)
        self.assertLessEqual(open_est_et.hour * 60 + open_est_et.minute, WEEK_OPEN_ET_END_MIN)
        open_est_bjt = open_est.replace(tzinfo=UTC).astimezone(BJT_TZ)
        self.assertTrue(19 * 60 + 5 <= open_est_bjt.hour * 60 + open_est_bjt.minute <= 19 * 60 + 25)

        open_edt = compute_weekly_open_utc(date(2026, 10, 8), season=2026)
        open_edt_et = open_edt.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertGreaterEqual(open_edt_et.hour * 60 + open_edt_et.minute, WEEK_OPEN_ET_START_MIN)
        self.assertLessEqual(open_edt_et.hour * 60 + open_edt_et.minute, WEEK_OPEN_ET_END_MIN)
        open_edt_bjt = open_edt.replace(tzinfo=UTC).astimezone(BJT_TZ)
        self.assertTrue(18 * 60 + 5 <= open_edt_bjt.hour * 60 + open_edt_bjt.minute <= 18 * 60 + 25)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            thu = date(2026, 12, 24)
            thu_ko = datetime(2026, 12, 25, 1, 15, 0)
            open_utc = compute_weekly_open_utc(thu, season=2026)
            probe_utc = compute_probe_start_utc(thu, thu_ko, season=2026)
            sync_calls = 0

            def fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(thu, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                sync_runner=fake_sync,
            )

            # Thursday morning BJT -> waits specifically for weekly open window
            morning_utc = datetime(2026, 12, 24, 5, 13, 0)
            self.assertEqual(sched.run_once(now_utc=morning_utc), "waiting_window")
            st_open_wait = sched.get_runtime_state()
            self.assertEqual(st_open_wait.target_gameday, "2026-12-24")
            self.assertEqual(st_open_wait.next_check_at_utc, format_utc_iso(open_utc))

            # At weekly open window -> triggers week_opened and clears old next_check_at
            self.assertEqual(sched.run_once(now_utc=open_utc), "week_opened")
            self.assertEqual(sync_calls, 1)
            self.assertEqual(sched.get_runtime_state().phase, "week_opened")

            # Next tick after week_opened waits for post-kickoff probe window (no premature probe)
            self.assertEqual(
                sched.run_once(now_utc=open_utc + timedelta(minutes=30)), "waiting_window"
            )
            st_probe_wait = sched.get_runtime_state()
            self.assertEqual(st_probe_wait.next_check_at_utc, format_utc_iso(probe_utc))

            # External sync-now.sh updates state_file while scheduler is alive -> hot reloaded
            record_external_sync_result(
                sched.state_file,
                status="PARTIAL_FAILED",
                exit_code=5,
                detail="old error",
                now_utc=datetime(2026, 12, 22, 9, 21, 14),
            )
            os.utime(sched.state_file, (time_val := 2000000000.0, time_val))
            sched_rl = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(thu, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                sync_runner=fake_sync,
            )
            # Simulate active cooldown cleared by external successful sync
            with sched_rl._lock:
                sched_rl._cooldown_reason = "rate_limit"
                sched_rl._cooldown_until = datetime(2026, 12, 25, 0, 0, 0)
                sched_rl._phase = "cooldown_rate_limit"

            # Verify record_external_sync_result preserves lastStatCorrectionDate
            existing_state = json.loads(sched_rl.state_file.read_text(encoding="utf-8"))
            existing_state["lastStatCorrectionDate"] = "2026-12-17"
            sched_rl.state_file.write_text(json.dumps(existing_state), encoding="utf-8")
            payload = record_external_sync_result(
                sched_rl.state_file,
                status="SYNCED",
                exit_code=0,
                now_utc=datetime(2026, 12, 24, 6, 0, 0),
            )
            os.utime(sched_rl.state_file, (time_val + 10.0, time_val + 10.0))
            self.assertIsNone(payload["cooldownReason"])
            self.assertEqual(payload["lastStatCorrectionDate"], "2026-12-17")
            st_reloaded = sched_rl.get_runtime_state()
            self.assertEqual(st_reloaded.last_run_status, "SYNCED")
            self.assertEqual(st_reloaded.last_run_at_utc, "2026-12-24T06:00:00Z")
            self.assertIsNone(st_reloaded.cooldown_reason)
            self.assertEqual(st_reloaded.phase, "idle")

            # Verify _handle_weekly_open invokes pipeline in panel-only fast track
            sched_fast = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                state_file=root / "data" / "fast-state.json",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(thu, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
            )
            with mock.patch(
                "src.server.scheduler.run_prod_sync_pipeline",
                return_value={"status": "SYNCED", "exitCode": 0, "changed": True},
            ) as mock_pipe:
                self.assertEqual(sched_fast.run_once(now_utc=open_utc), "week_opened")
            mock_pipe.assert_called_once()
            self.assertEqual(mock_pipe.call_args.kwargs["checkpoint"], "A")
            self.assertTrue(mock_pipe.call_args.kwargs["skip_pbp"])
            self.assertTrue(mock_pipe.call_args.kwargs["skip_long"])
            self.assertTrue(mock_pipe.call_args.kwargs["skip_atlas"])

    def test_staged_parallel_panel_and_pbp_pipeline_ordering_and_cleanup(self) -> None:
        from src.server.scheduler import run_prod_sync_pipeline

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            events: list[str] = []
            seen_prefetch_cmd: list[str] = []
            seen_panel_cmd: list[str] = []
            terminated = [False]

            class _FakePopen:
                def __init__(self, cmd: list[str], **_kw: Any) -> None:
                    seen_prefetch_cmd.extend(cmd)
                    events.append("prefetch:start")
                    self.returncode: int | None = None

                def communicate(self) -> tuple[str, str]:
                    events.append("prefetch:wait")
                    self.returncode = 0
                    return 'SYNC_RESULT {"status":"SYNCED"}\n', ""

                def poll(self) -> int | None:
                    return self.returncode

                def terminate(self) -> None:
                    terminated[0] = True
                    self.returncode = -15

                def wait(self, timeout: float | None = None) -> int:
                    return -15 if self.returncode is None else self.returncode

            def _fake_panel_run(cmd: list[str], **_kw: Any) -> Any:
                seen_panel_cmd.extend(cmd)
                events.append("panel:run")
                return mock.Mock(
                    returncode=0,
                    stdout='SYNC_RESULT {"status":"SYNCED","exitCode":0,"changed":true}\n',
                    stderr="",
                )

            def _fake_pbp(_r: Path, **kw: Any) -> dict[str, Any]:
                events.append(f"pbp:offline={kw.get('offline')}")
                return {
                    "status": "BUILT",
                    "exitCode": 0,
                    "changed": True,
                    "leagues": {"elite": {"steps": {"pbp": {"status": "BUILT", "week": 16}}}},
                }

            def _fake_long(_r: Path, **_kw: Any) -> dict[str, Any]:
                events.append("long")
                return {"status": "BUILT", "built": ["elite"]}

            with (
                mock.patch("src.server.scheduler.subprocess.Popen", side_effect=_FakePopen),
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_panel_run),
                mock.patch(
                    "src.server.scheduler.ingest_workspace",
                    side_effect=lambda _r, db_path: events.append(f"ingest:{db_path.name}"),
                ),
                mock.patch("src.sync_pbp.run_all_pbp_refresh", side_effect=_fake_pbp),
                mock.patch("src.sync_long.render_all_long_reports", side_effect=_fake_long),
            ):
                res = run_prod_sync_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    skip_atlas=True,
                    staged_panel_pbp=True,
                    season=2026,
                )

            self.assertEqual(res["exitCode"], 0)
            self.assertTrue(res["panelChanged"])
            self.assertTrue(res["pbpChanged"])
            self.assertFalse(terminated[0])
            self.assertIn("--tables", seen_prefetch_cmd)
            self.assertIn("core", seen_prefetch_cmd)
            self.assertIn("--skip-pbp", seen_panel_cmd)
            self.assertIn("--skip-long", seen_panel_cmd)
            self.assertIn("--skip-atlas", seen_panel_cmd)
            self.assertEqual(
                events,
                [
                    "prefetch:start",
                    "panel:run",
                    "ingest:prod.db",
                    "ingest:dev.db",
                    "prefetch:wait",
                    "pbp:offline=True",
                    "ingest:prod.db",
                    "ingest:dev.db",
                    "long",
                ],
            )

            # Circuit breaker during panel phase terminates background prefetch immediately
            terminated[0] = False
            with (
                mock.patch("src.server.scheduler.subprocess.Popen", side_effect=_FakePopen),
                mock.patch(
                    "src.server.scheduler.subprocess.run",
                    return_value=mock.Mock(
                        returncode=9,
                        stdout='SYNC_RESULT {"status":"RATE_LIMITED","circuitBreaker":{"tripped":true,"reason":"RATE_LIMITED"}}\n',
                        stderr="",
                    ),
                ),
                mock.patch("src.server.scheduler.ingest_workspace") as mock_ing,
            ):
                res_cb = run_prod_sync_pipeline(
                    root, prod_db, mirror_db_path=dev_db, staged_panel_pbp=True
                )
            self.assertTrue(res_cb["circuitTripped"])
            self.assertTrue(terminated[0])
            mock_ing.assert_not_called()

    def test_offpeak_atlas_window_and_gameday_priority(self) -> None:
        from src.server.scheduler import compute_offpeak_atlas_utc

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            bjt_day = date(2026, 12, 25)
            atlas_utc = compute_offpeak_atlas_utc(bjt_day, season=2026)
            # Confirm 03:10..03:50 BJT
            bjt_at = atlas_utc.replace(tzinfo=None) + timedelta(hours=8)
            self.assertEqual(bjt_at.date(), bjt_day)
            self.assertTrue(190 <= bjt_at.hour * 60 + bjt_at.minute <= 230)

            future_day = date(2026, 12, 27)
            future_ko = datetime(2026, 12, 27, 21, 25, 0)
            atlas_calls = 0

            def fake_atlas() -> dict[str, Any]:
                nonlocal atlas_calls
                atlas_calls += 1
                return {"status": "BUILT", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(future_day, future_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                atlas_runner=fake_atlas,
            )

            # Before off-peak window -> waiting_window
            self.assertEqual(
                sched.run_once(now_utc=atlas_utc - timedelta(minutes=15)), "waiting_window"
            )
            self.assertEqual(atlas_calls, 0)

            # Inside off-peak window with no due game -> runs atlas once
            self.assertEqual(sched.run_once(now_utc=atlas_utc), "atlas_synced")
            self.assertEqual(atlas_calls, 1)

            # Same BJT day does not re-trigger
            self.assertEqual(
                sched.run_once(now_utc=atlas_utc + timedelta(minutes=10)), "waiting_window"
            )
            self.assertEqual(atlas_calls, 1)

            # When game-day PBP probe IS due during off-peak window, PBP takes strict priority
            due_day = date(2026, 12, 24)
            due_ko = atlas_utc - timedelta(hours=5)
            sched_prio = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                state_file=root / "data" / "prio-state.json",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(due_day, due_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"new"'},
                atlas_runner=fake_atlas,
            )
            with mock.patch(
                "src.server.scheduler.run_prod_sync_pipeline",
                return_value={"status": "SYNCED", "exitCode": 0, "changed": True},
            ) as mock_pipe:
                self.assertEqual(sched_prio.run_once(now_utc=atlas_utc), "synced")
            mock_pipe.assert_called_once()
            self.assertTrue(mock_pipe.call_args.kwargs["skip_atlas"])
            self.assertTrue(mock_pipe.call_args.kwargs["staged_panel_pbp"])
            self.assertEqual(atlas_calls, 1)

            # Tuesday rollover also uses skip_atlas=True, staged_panel_pbp=True
            tue = date(2026, 12, 22)
            tue_rollover = compute_week_rollover_utc(tue, season=2026)
            sched_roll = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                state_file=root / "data" / "roll-state.json",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [
                    (date(2026, 12, 21), datetime(2026, 12, 22, 1, 15))
                ],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": None},
            )
            with mock.patch(
                "src.server.scheduler.run_prod_sync_pipeline",
                return_value={"status": "SYNCED", "exitCode": 0, "changed": True},
            ) as mock_roll:
                self.assertEqual(sched_roll.run_once(now_utc=tue_rollover), "week_rollover")
            mock_roll.assert_called_once()
            self.assertEqual(mock_roll.call_args.kwargs["checkpoint"], "F")
            self.assertTrue(mock_roll.call_args.kwargs["skip_atlas"])
            self.assertTrue(mock_roll.call_args.kwargs["staged_panel_pbp"])

    def test_check_gameday_pbp_coverage_with_parquet(self) -> None:
        import duckdb

        from src.server.scheduler import check_gameday_pbp_coverage

        with tempfile.TemporaryDirectory() as tmp:
            games_pq = Path(tmp) / "games.parquet"
            pbp_pq = Path(tmp) / "play_by_play_2026.parquet"

            # Missing files -> None
            cov, reason = check_gameday_pbp_coverage(pbp_pq, games_pq, 2026, date(2026, 12, 24))
            self.assertIsNone(cov)
            self.assertEqual(reason, "parquet_unavailable")

            conn = duckdb.connect(database=":memory:")
            try:
                conn.execute(
                    f"""
                    COPY (
                        SELECT '2026_15_KC_BUF' AS game_id, 2026 AS season, '2026-12-21' AS gameday
                        UNION ALL
                        SELECT '2026_16_HOU_PHI' AS game_id, 2026 AS season, '2026-12-24' AS gameday
                    ) TO '{games_pq.as_posix()}' (FORMAT PARQUET)
                    """
                )
                # Only W15 present -> W16 gameday returns False
                conn.execute(
                    f"""
                    COPY (
                        SELECT '2026_15_KC_BUF' AS game_id, 2026 AS season
                    ) TO '{pbp_pq.as_posix()}' (FORMAT PARQUET)
                    """
                )
                cov_miss, msg_miss = check_gameday_pbp_coverage(
                    pbp_pq, games_pq, 2026, date(2026, 12, 24)
                )
                self.assertFalse(cov_miss)
                self.assertIn("2026_16_HOU_PHI", msg_miss)

                # W16 game added -> returns True
                conn.execute(
                    f"""
                    COPY (
                        SELECT '2026_15_KC_BUF' AS game_id, 2026 AS season
                        UNION ALL
                        SELECT '2026_16_HOU_PHI' AS game_id, 2026 AS season
                    ) TO '{pbp_pq.as_posix()}' (FORMAT PARQUET)
                    """
                )
                cov_ok, msg_ok = check_gameday_pbp_coverage(
                    pbp_pq, games_pq, 2026, date(2026, 12, 24)
                )
                self.assertTrue(cov_ok)
                self.assertIn("1/1", msg_ok)
            finally:
                conn.close()

    def test_false_positive_etag_and_busy_locked_do_not_advance_last_synced_gameday(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            gday = date(2026, 12, 24)
            kickoff = datetime(2026, 12, 25, 1, 15, 0)
            probe_at = kickoff + timedelta(hours=5)

            probe_state = {"etag": '"w15-correction"'}
            cov_state: dict[str, Any] = {"val": (False, "尚缺 1/1 场 (2026_16_HOU_PHI)")}
            sync_result = {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": probe_state["etag"]},
                sync_runner=lambda: dict(sync_result),
                coverage_checker=lambda _p, _g, _s, _d: cov_state["val"],
                rng=random.Random(7),
            )

            # 1) Correction ETag triggers sync, but game_id missing -> retry_scheduled, lastSyncedGameday unchanged, etag saved
            self.assertEqual(sched.run_once(now_utc=probe_at), "retry_scheduled")
            st1 = sched.get_runtime_state()
            self.assertIsNone(st1.last_synced_gameday)
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertIsNone(persisted["lastSyncedGameday"])
            self.assertEqual(persisted["lastPbpEtag"], '"w15-correction"')

            # 2) BUSY_LOCKED -> retry_scheduled, does not advance lastSyncedGameday or overwrite etag
            probe_state["etag"] = '"w16-tnf"'
            sync_result["status"] = "BUSY_LOCKED"
            self.assertEqual(
                sched.run_once(now_utc=probe_at + timedelta(hours=1)), "retry_scheduled"
            )
            persisted2 = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertIsNone(persisted2["lastSyncedGameday"])
            self.assertEqual(persisted2["lastPbpEtag"], '"w15-correction"')

            # 3) Real W16 PBP arrives and coverage passes -> synced, advances lastSyncedGameday
            sync_result["status"] = "SYNCED"
            cov_state["val"] = (True, "已覆盖 1/1 场")
            self.assertEqual(sched.run_once(now_utc=probe_at + timedelta(hours=2)), "synced")
            st3 = sched.get_runtime_state()
            self.assertEqual(st3.last_synced_gameday, "2026-12-24")
            persisted3 = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted3["lastPbpEtag"], '"w16-tnf"')

    def test_local_sha_precheck_skips_sync_and_advances_etag_when_gameday_uncovered(self) -> None:
        import hashlib

        from src.server.scheduler import _probe_etag_matches_local_sha256

        fake_bytes = b"pre-downloaded-offpeak-pbp-parquet"
        local_sha = hashlib.sha256(fake_bytes).hexdigest()
        upstream_etag = f"sha256:{local_sha}"

        self.assertTrue(_probe_etag_matches_local_sha256(upstream_etag, local_sha))
        self.assertTrue(_probe_etag_matches_local_sha256(f"SHA256:{local_sha.upper()}", local_sha))
        self.assertFalse(_probe_etag_matches_local_sha256('"abc"', local_sha))
        self.assertFalse(_probe_etag_matches_local_sha256('W/"abc"', local_sha))
        self.assertFalse(_probe_etag_matches_local_sha256(f"sha256:{'0' * 64}", local_sha))
        self.assertFalse(_probe_etag_matches_local_sha256(upstream_etag, None))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            cache_dir = root / "_pbp_cache"
            cache_dir.mkdir(parents=True)
            (cache_dir / "play_by_play_2026.parquet").write_bytes(fake_bytes)

            gday = date(2026, 12, 25)
            kickoff = datetime(2026, 12, 26, 1, 15, 0)
            probe_at = kickoff + timedelta(hours=5)

            seen_prev_etags: list[str | None] = []
            sync_calls = 0
            cov_state: dict[str, Any] = {"val": (False, "尚缺 3/3 场 (2026_16_GB_CHI)")}

            def fake_probe(_t: str, _n: str, prev_etag: str | None) -> dict[str, Any]:
                seen_prev_etags.append(prev_etag)
                if prev_etag == upstream_etag:
                    return {"status": "not_modified", "etag": upstream_etag}
                return {"status": "changed", "etag": upstream_etag}

            def fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=fake_probe,
                sync_runner=fake_sync,
                coverage_checker=lambda _p, _g, _s, _d: cov_state["val"],
                rng=random.Random(9),
            )

            # 1) First probe sees changed sha256 matching local file which lacks gameday -> skips sync & persists etag
            self.assertEqual(sched.run_once(now_utc=probe_at), "retry_scheduled")
            self.assertEqual(sync_calls, 0)
            self.assertEqual(seen_prev_etags, [None])
            st1 = sched.get_runtime_state()
            self.assertIsNone(st1.last_synced_gameday)
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted["lastPbpEtag"], upstream_etag)
            self.assertIsNone(persisted["lastSyncedGameday"])

            # 2) Next retry passes persisted etag -> not_modified, still zero sync calls
            assert st1.next_check_at_utc is not None
            next_dt = datetime.strptime(st1.next_check_at_utc, "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(sched.run_once(now_utc=next_dt), "retry_scheduled")
            self.assertEqual(sync_calls, 0)
            self.assertEqual(seen_prev_etags, [None, upstream_etag])

            # 3) Matching local SHA with full coverage still triggers sync normally
            cov_state["val"] = (True, "已覆盖 3/3 场")
            sched_ok = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                state_file=root / "data" / "ok-state.json",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=fake_probe,
                sync_runner=fake_sync,
                coverage_checker=lambda _p, _g, _s, _d: cov_state["val"],
                rng=random.Random(9),
            )
            self.assertEqual(sched_ok.run_once(now_utc=probe_at), "synced")
            self.assertEqual(sync_calls, 1)

    def test_staged_pipeline_skips_pbp_export_when_post_prefetch_coverage_incomplete(self) -> None:
        from src.server.scheduler import run_prod_sync_pipeline

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            prod_db = Path(tmp) / "data" / "prod.db"
            dev_db = Path(tmp) / "data" / "dev.db"
            events: list[str] = []

            class _FakePopen:
                def __init__(self, _cmd: list[str], **_kw: Any) -> None:
                    events.append("prefetch:start")
                    self.returncode: int | None = None

                def communicate(self) -> tuple[str, str]:
                    events.append("prefetch:wait")
                    self.returncode = 0
                    return 'SYNC_RESULT {"status":"SYNCED"}\n', ""

                def poll(self) -> int | None:
                    return self.returncode

                def terminate(self) -> None:
                    self.returncode = -15

                def wait(self, timeout: float | None = None) -> int:
                    return -15 if self.returncode is None else self.returncode

            def _fake_panel_run(_cmd: list[str], **_kw: Any) -> Any:
                events.append("panel:run")
                return mock.Mock(
                    returncode=0,
                    stdout='SYNC_RESULT {"status":"SYNCED","exitCode":0,"changed":true}\n',
                    stderr="",
                )

            with (
                mock.patch("src.server.scheduler.subprocess.Popen", side_effect=_FakePopen),
                mock.patch("src.server.scheduler.subprocess.run", side_effect=_fake_panel_run),
                mock.patch(
                    "src.server.scheduler.ingest_workspace",
                    side_effect=lambda _r, db_path: events.append(f"ingest:{db_path.name}"),
                ),
                mock.patch("src.sync_pbp.run_all_pbp_refresh") as mock_pbp,
                mock.patch("src.sync_long.render_all_long_reports") as mock_long,
            ):
                res = run_prod_sync_pipeline(
                    root,
                    prod_db,
                    mirror_db_path=dev_db,
                    skip_atlas=True,
                    staged_panel_pbp=True,
                    season=2026,
                    target_gameday=date(2026, 12, 25),
                    coverage_checker=lambda *_a: (False, "尚缺 1/3 场 (2026_16_LA_SEA)"),
                )

            self.assertEqual(res["exitCode"], 0)
            self.assertEqual(res["status"], "PBP_INCOMPLETE")
            self.assertTrue(res["pbpIncomplete"])
            self.assertTrue(res["panelChanged"])
            self.assertFalse(res["pbpChanged"])
            self.assertEqual(
                events,
                ["prefetch:start", "panel:run", "ingest:prod.db", "ingest:dev.db", "prefetch:wait"],
            )
            mock_pbp.assert_not_called()
            mock_long.assert_not_called()

            # Scheduler handles pbpIncomplete=True by advancing lastPbpEtag & backing off
            gday = date(2026, 12, 25)
            kickoff = datetime(2026, 12, 26, 1, 15, 0)
            probe_at = kickoff + timedelta(hours=5)
            sched = AutoSyncScheduler(
                root=root,
                db_path=prod_db,
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"new-partial"'},
                sync_runner=lambda: dict(res),
                rng=random.Random(13),
            )
            self.assertEqual(sched.run_once(now_utc=probe_at), "retry_scheduled")
            st = sched.get_runtime_state()
            self.assertIsNone(st.last_synced_gameday)
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted["lastPbpEtag"], '"new-partial"')
            self.assertIn("pbp coverage incomplete", sched.log_file.read_text(encoding="utf-8"))

    def test_pbp_failed_with_incomplete_coverage_advances_etag_while_sync_failed_does_not(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            gday = date(2026, 12, 25)
            kickoff = datetime(2026, 12, 26, 1, 15, 0)
            probe_at = kickoff + timedelta(hours=5)

            # 1) PBP_FAILED + incomplete coverage -> advances lastPbpEtag and backs off
            s_pbp = AutoSyncScheduler(
                root=root,
                db_path=root / "pbp" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": "sha256:" + "a" * 64},
                sync_runner=lambda: {
                    "status": "PBP_FAILED",
                    "exitCode": 5,
                    "detail": "missing PBP",
                },
                coverage_checker=lambda *_a: (False, "尚缺 3/3 场"),
                rng=random.Random(3),
            )
            self.assertEqual(s_pbp.run_once(now_utc=probe_at), "retry_scheduled")
            persisted_pbp = json.loads(s_pbp.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted_pbp["lastPbpEtag"], "sha256:" + "a" * 64)
            self.assertIsNone(persisted_pbp["lastSyncedGameday"])

            # 2) SYNC_FAILED + incomplete coverage -> does NOT advance lastPbpEtag
            s_sync = AutoSyncScheduler(
                root=root,
                db_path=root / "sync" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(gday, kickoff)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": "sha256:" + "b" * 64},
                sync_runner=lambda: {
                    "status": "SYNC_FAILED",
                    "exitCode": 1,
                    "detail": "espn timeout",
                },
                coverage_checker=lambda *_a: (False, "尚缺 3/3 场"),
                rng=random.Random(3),
            )
            self.assertEqual(s_sync.run_once(now_utc=probe_at), "retry_scheduled")
            self.assertFalse(s_sync.state_file.exists())

    def test_daily_pbp_fallback_rescues_early_exhausted_saturday_game(self) -> None:
        from datetime import UTC

        sat = date(2026, 12, 26)
        sat_ko = datetime(2026, 12, 27, 1, 15, 0)  # 20:15 EST
        fallback_utc = compute_daily_pbp_fallback_utc(sat, sat_ko, season=2026)
        fb_et = fallback_utc.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(fb_et.date(), date(2026, 12, 27))
        self.assertGreaterEqual(fb_et.hour * 60 + fb_et.minute, DAILY_PBP_FALLBACK_ET_START_MIN)
        self.assertLessEqual(fb_et.hour * 60 + fb_et.minute, DAILY_PBP_FALLBACK_ET_END_MIN)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            probe_mode = {"status": "not_modified", "etag": '"v0"'}

            # Use short deterministic RNG hitting ~20m waits so 12 retries finish before 05:20 EST
            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(sat, sat_ko)],
                probe_fn=lambda _t, _n, _p: dict(probe_mode),
                sync_runner=lambda: {"status": "SYNCED", "exitCode": 0, "changed": True},
                rng=mock.Mock(uniform=lambda lo, _hi: lo),
            )
            now = compute_probe_start_utc(sat, sat_ko, season=2026)
            for _ in range(MAX_PROBE_RETRIES):
                self.assertEqual(sched.run_once(now_utc=now), "retry_scheduled")
                nxt = sched.get_runtime_state().next_check_at_utc
                assert nxt is not None
                now = datetime.strptime(nxt, "%Y-%m-%dT%H:%M:%SZ")

            # After 12th failure before 05:20 EST -> schedules single 05:20..05:40 ET fallback
            self.assertLess(now, fallback_utc)
            self.assertEqual(sched.run_once(now_utc=now), "retry_scheduled")
            st_fb = sched.get_runtime_state()
            assert st_fb.next_check_at_utc is not None
            fb_scheduled = datetime.strptime(st_fb.next_check_at_utc, "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(fb_scheduled, fallback_utc)
            self.assertIn("daily fallback scheduled", sched.log_file.read_text(encoding="utf-8"))

            # When nflverse daily 05:00 ET build lands -> synced
            probe_mode["status"] = "changed"
            probe_mode["etag"] = '"sat-daily"'
            self.assertEqual(sched.run_once(now_utc=fb_scheduled), "synced")
            self.assertEqual(sched.get_runtime_state().last_synced_gameday, sat.isoformat())

            # If fallback itself still fails -> finally exhausted (no infinite loop)
            sched_ex = AutoSyncScheduler(
                root=root,
                db_path=root / "ex" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(sat, sat_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                sync_runner=lambda: {"status": "SYNCED", "exitCode": 0, "changed": True},
                rng=mock.Mock(uniform=lambda lo, _hi: lo),
            )
            now2 = compute_probe_start_utc(sat, sat_ko, season=2026)
            for _ in range(MAX_PROBE_RETRIES + 1):
                self.assertEqual(sched_ex.run_once(now_utc=now2), "retry_scheduled")
                nxt2 = sched_ex.get_runtime_state().next_check_at_utc
                assert nxt2 is not None
                now2 = datetime.strptime(nxt2, "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(sched_ex.run_once(now_utc=now2), "exhausted")

    def test_thursday_stat_correction_window_priority_and_dedup(self) -> None:
        from datetime import UTC

        from src.server.scheduler import compute_weekly_open_utc, format_utc_iso

        thu_et = date(2026, 12, 24)
        sc_utc = compute_stat_correction_utc(thu_et, season=2026)
        sc_et = sc_utc.replace(tzinfo=UTC).astimezone(ET_TZ)
        self.assertEqual(sc_et.date(), thu_et)
        self.assertGreaterEqual(sc_et.hour * 60 + sc_et.minute, STAT_CORRECTION_ET_START_MIN)
        self.assertLessEqual(sc_et.hour * 60 + sc_et.minute, STAT_CORRECTION_ET_END_MIN)

        open_utc = compute_weekly_open_utc(thu_et, season=2026)
        self.assertLess(sc_utc, open_utc)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mon = date(2026, 12, 21)
            mon_ko = datetime(2026, 12, 22, 1, 15, 0)
            thu_ko = datetime(2026, 12, 25, 1, 15, 0)
            events: list[str] = []

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(mon, mon_ko), (thu_et, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                sync_runner=lambda: (
                    events.append("weekly_open")
                    or {"status": "SYNCED", "exitCode": 0, "changed": True}
                ),
                stat_correction_runner=lambda: (
                    events.append("stat_correction")
                    or {"status": "BUILT", "exitCode": 0, "changed": True}
                ),
            )
            with sched._lock:
                sched._last_synced_gameday = mon.isoformat()
                sched._last_atlas_sync_date = "2026-12-24"  # Offpeak atlas already ran today

            # Before 05:30 ET -> waits specifically for Stat Corrections window
            self.assertEqual(
                sched.run_once(now_utc=sc_utc - timedelta(minutes=20)), "waiting_window"
            )
            self.assertEqual(sched.get_runtime_state().next_check_at_utc, format_utc_iso(sc_utc))

            # Late start inside BOTH Stat Corrections & Weekly Open -> Stat Corrections runs FIRST
            self.assertEqual(sched.run_once(now_utc=open_utc), "stat_correction_synced")
            self.assertEqual(events, ["stat_correction"])
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted["lastStatCorrectionDate"], "2026-12-24")

            # Next tick immediately runs Weekly Open (dedupes Stat Corrections)
            self.assertEqual(sched.run_once(now_utc=open_utc + timedelta(minutes=1)), "week_opened")
            self.assertEqual(events, ["stat_correction", "weekly_open"])

            # End-of-season Thursday (no future game, last game 3 days ago) still triggers
            eos_sched = AutoSyncScheduler(
                root=root,
                db_path=root / "eos" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(mon, mon_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                stat_correction_runner=lambda: {"status": "BUILT", "exitCode": 0, "changed": True},
            )
            with eos_sched._lock:
                eos_sched._last_synced_gameday = mon.isoformat()
            self.assertEqual(
                eos_sched.run_once(now_utc=sc_utc - timedelta(minutes=10)), "waiting_window"
            )
            self.assertEqual(eos_sched.run_once(now_utc=sc_utc), "stat_correction_synced")

            # Pre-week / no recent game in past 1..6 days -> does NOT trigger
            quiet_sched = AutoSyncScheduler(
                root=root,
                db_path=root / "quiet" / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(thu_et, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                stat_correction_runner=lambda: (
                    events.append("should_not_run")
                    or {"status": "BUILT", "exitCode": 0, "changed": True}
                ),
            )
            self.assertEqual(quiet_sched.run_once(now_utc=sc_utc), "waiting_window")
            self.assertNotIn("should_not_run", events)

    def test_offpeak_atlas_offseason_throttles_to_thursday_only(self) -> None:
        from src.server.scheduler import compute_offpeak_atlas_utc

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            schedule = [(date(2026, 9, 10), datetime(2026, 9, 11, 0, 20))]
            calls: list[str] = []

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: schedule,
                probe_fn=lambda _t, _n, _p: {"status": "not_modified", "etag": '"v0"'},
                atlas_runner=lambda: (
                    calls.append("atlas") or {"status": "NO_CHANGE", "exitCode": 0}
                ),
            )

            # In offseason (May 2027, > 10d after last game):
            # Wednesday BJT -> skipped
            wed_utc = compute_offpeak_atlas_utc(date(2027, 5, 12), season=2026)
            self.assertEqual(sched.run_once(now_utc=wed_utc), "idle")
            self.assertEqual(calls, [])

            # Thursday BJT -> runs once
            thu_utc = compute_offpeak_atlas_utc(date(2027, 5, 13), season=2026)
            self.assertEqual(sched.run_once(now_utc=thu_utc), "atlas_synced")
            self.assertEqual(calls, ["atlas"])

            # Friday BJT -> skipped
            fri_utc = compute_offpeak_atlas_utc(date(2027, 5, 14), season=2026)
            self.assertEqual(sched.run_once(now_utc=fri_utc), "idle")
            self.assertEqual(calls, ["atlas"])

    def test_check_rollover_settled_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            cfg_dir = root / "config"
            leagues_dir = cfg_dir / "leagues"
            leagues_dir.mkdir(parents=True)
            (cfg_dir / "league.json").write_text(
                json.dumps({"defaultLeague": "alpha", "leagues": ["alpha", "beta", "gamma"]}),
                encoding="utf-8",
            )
            for slug, enabled in [("alpha", True), ("beta", True), ("gamma", False)]:
                (leagues_dir / f"{slug}.json").write_text(
                    json.dumps({"slug": slug, "syncEnabled": enabled}),
                    encoding="utf-8",
                )

            # No league.json files yet -> fail-open None
            settled, _ = check_rollover_settled(root)
            self.assertIsNone(settled)

            alpha_file = root / "preview-fusion" / "data" / "league.json"
            beta_file = root / "preview-fusion" / "data" / "beta" / "league.json"
            gamma_file = root / "preview-fusion" / "data" / "gamma" / "league.json"
            alpha_file.parent.mkdir(parents=True, exist_ok=True)
            beta_file.parent.mkdir(parents=True, exist_ok=True)
            gamma_file.parent.mkdir(parents=True, exist_ok=True)

            alpha_file.write_text(json.dumps({"week": 16, "phase": "closed"}), encoding="utf-8")
            beta_file.write_text(json.dumps({"week": 16, "phase": "current"}), encoding="utf-8")
            gamma_file.write_text(json.dumps({"week": 16, "phase": "current"}), encoding="utf-8")

            settled, detail = check_rollover_settled(root)
            self.assertFalse(settled)
            self.assertIn("beta:w16/current", detail)
            self.assertNotIn("gamma", detail)

            beta_file.write_text(json.dumps({"week": 16, "phase": "closed"}), encoding="utf-8")
            settled, detail = check_rollover_settled(root)
            self.assertTrue(settled)
            self.assertIn("2", detail)

    def test_tuesday_rollover_retries_when_unsettled_then_completes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mon = date(2026, 12, 28)
            mon_ko = datetime(2026, 12, 29, 1, 15, 0)
            thu = date(2026, 12, 31)
            thu_ko = datetime(2027, 1, 1, 1, 15, 0)
            tue = date(2026, 12, 29)
            r1 = compute_week_rollover_utc(tue, season=2026)

            sync_calls = 0
            settled_seq = iter(
                [
                    (False, "仍有联盟未结算 (elite:w16/current)"),
                    (True, "全部 3 盟已结算"),
                ]
            )

            def _fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                rng=random.Random(7),
                schedule_loader=lambda _p, _s: [(mon, mon_ko), (thu, thu_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"mnf"'},
                sync_runner=_fake_sync,
                rollover_settled_checker=lambda _r: next(settled_seq),
            )

            mnf_start = compute_probe_start_utc(mon, mon_ko, season=2026)
            self.assertEqual(sched.run_once(now_utc=mnf_start), "synced")
            self.assertEqual(sync_calls, 1)

            # First rollover attempt -> unsettled -> retry_scheduled
            self.assertEqual(sched.run_once(now_utc=r1), "retry_scheduled")
            self.assertEqual(sync_calls, 2)
            st1 = sched.get_runtime_state()
            self.assertEqual(st1.phase, "retry_scheduled")
            self.assertEqual(st1.retry_attempt, 1)
            self.assertIsNotNone(st1.next_check_at_utc)
            next_retry = datetime.strptime(st1.next_check_at_utc or "", "%Y-%m-%dT%H:%M:%SZ")
            wait_sec = (next_retry - r1).total_seconds()
            lo, hi = WEEK_ROLLOVER_RETRY_RANGE_SECONDS
            self.assertGreaterEqual(wait_sec, lo - 1)
            self.assertLessEqual(wait_sec, hi + 1)
            persisted1 = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertIsNone(persisted1.get("lastWeekRolloverDate"))

            # Intermediate tick preserves retry_scheduled phase and does not re-run sync
            self.assertEqual(sched.run_once(now_utc=r1 + timedelta(minutes=10)), "waiting_window")
            st_mid = sched.get_runtime_state()
            self.assertEqual(st_mid.phase, "retry_scheduled")
            self.assertEqual(st_mid.retry_attempt, 1)
            self.assertEqual(st_mid.next_check_at_utc, st1.next_check_at_utc)
            self.assertEqual(sync_calls, 2)

            # At retry time -> settled -> week_rollover persisted
            self.assertEqual(sched.run_once(now_utc=next_retry), "week_rollover")
            self.assertEqual(sync_calls, 3)
            st_done = sched.get_runtime_state()
            self.assertEqual(st_done.phase, "week_rollover")
            self.assertEqual(st_done.retry_attempt, 0)
            persisted2 = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted2.get("lastWeekRolloverDate"), "2026-12-29")

    def test_tuesday_rollover_retry_exhaustion_and_no_upcoming_gameday(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mon = date(2026, 12, 28)
            mon_ko = datetime(2026, 12, 29, 1, 15, 0)
            tue = date(2026, 12, 29)
            r1 = compute_week_rollover_utc(tue, season=2026)

            sync_calls = 0

            def _fake_sync() -> dict[str, Any]:
                nonlocal sync_calls
                sync_calls += 1
                return {"status": "SYNCED", "exitCode": 0, "changed": True}

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                rng=random.Random(11),
                schedule_loader=lambda _p, _s: [(mon, mon_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"mnf"'},
                sync_runner=_fake_sync,
                rollover_settled_checker=lambda _r: (False, "仍有联盟未结算 (elite:w16/current)"),
            )

            mnf_start = compute_probe_start_utc(mon, mon_ko, season=2026)
            self.assertEqual(sched.run_once(now_utc=mnf_start), "synced")
            self.assertEqual(sync_calls, 1)

            # Attempt 0 -> retry 1/2
            self.assertEqual(sched.run_once(now_utc=r1), "retry_scheduled")
            st1 = sched.get_runtime_state()
            self.assertEqual(st1.phase, "retry_scheduled")
            self.assertEqual(st1.retry_attempt, 1)

            # Idle/no-upcoming-gameday waiting branch preserves retry_scheduled
            self.assertEqual(sched.run_once(now_utc=r1 + timedelta(minutes=5)), "waiting_window")
            st_mid = sched.get_runtime_state()
            self.assertEqual(st_mid.phase, "retry_scheduled")
            self.assertEqual(st_mid.retry_attempt, 1)
            self.assertEqual(sync_calls, 2)

            # Retry 1 -> retry 2/2
            t_retry1 = datetime.strptime(st1.next_check_at_utc or "", "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(sched.run_once(now_utc=t_retry1), "retry_scheduled")
            st2 = sched.get_runtime_state()
            self.assertEqual(st2.retry_attempt, WEEK_ROLLOVER_MAX_RETRIES)

            # Retry 2 -> exhausted -> marks week_rollover and stops retrying
            t_retry2 = datetime.strptime(st2.next_check_at_utc or "", "%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(sched.run_once(now_utc=t_retry2), "week_rollover")
            self.assertEqual(sync_calls, 4)  # 1 MNF + 1 initial rollover + 2 retries
            st_done = sched.get_runtime_state()
            self.assertEqual(st_done.phase, "week_rollover")
            self.assertEqual(st_done.retry_attempt, 0)
            self.assertIn("复查已满", st_done.last_run_detail or "")
            persisted = json.loads(sched.state_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted.get("lastWeekRolloverDate"), "2026-12-29")

            # Further ticks stay idle
            self.assertEqual(sched.run_once(now_utc=t_retry2 + timedelta(minutes=30)), "idle")
            self.assertEqual(sync_calls, 4)

    def test_tuesday_rollover_circuit_trip_does_not_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jffl"
            mon = date(2026, 12, 28)
            mon_ko = datetime(2026, 12, 29, 1, 15, 0)
            tue = date(2026, 12, 29)
            r1 = compute_week_rollover_utc(tue, season=2026)

            def _trip_sync() -> dict[str, Any]:
                return {
                    "status": "RATE_LIMITED",
                    "exitCode": 2,
                    "changed": False,
                    "circuitTripped": True,
                    "circuitKind": "rate_limit",
                }

            sched = AutoSyncScheduler(
                root=root,
                db_path=root / "data" / "prod.db",
                season=2026,
                enabled=False,
                schedule_loader=lambda _p, _s: [(mon, mon_ko)],
                probe_fn=lambda _t, _n, _p: {"status": "changed", "etag": '"mnf"'},
                sync_runner=_trip_sync,
                rollover_settled_checker=lambda _r: (False, "仍有联盟未结算"),
            )

            self.assertEqual(sched.run_once(now_utc=r1), "circuit_tripped")
            st = sched.get_runtime_state()
            self.assertEqual(st.cooldown_reason, "rate_limit")
            self.assertEqual(st.phase, "cooldown_rate_limit")
            self.assertEqual(st.retry_attempt, 0)


if __name__ == "__main__":
    unittest.main()
