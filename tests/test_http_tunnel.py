"""离线单元测试：统一可控隧道重试（JFFL_TUNNEL_PROXY）、域名策略、卡流检测与大文件限并发。"""

from __future__ import annotations

import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from src.common import http_tunnel as ht
from src.common import network as net
from src.pbp import nflverse


class TestTunnelPolicyAndConfig(unittest.TestCase):
    def test_config_precedence_and_bounds(self) -> None:
        self.assertEqual(
            ht.resolve_tunnel_proxy(
                {
                    "JFFL_TUNNEL_PROXY": "http://127.0.0.1:18080",
                    "JFFL_ESPN_FALLBACK_PROXY": "http://127.0.0.1:9999",
                }
            ),
            "http://127.0.0.1:18080",
        )
        self.assertEqual(
            ht.resolve_tunnel_proxy({"JFFL_ESPN_FALLBACK_PROXY": "http://127.0.0.1:9999"}),
            "http://127.0.0.1:9999",
        )
        self.assertEqual(
            ht.resolve_direct_timeout(
                {"JFFL_NET_DIRECT_TIMEOUT": "12", "JFFL_ESPN_DIRECT_TIMEOUT": "30"}
            ),
            12.0,
        )
        self.assertEqual(ht.resolve_tunnel_range_workers({}), 1)
        self.assertEqual(ht.resolve_tunnel_range_workers({"JFFL_NET_TUNNEL_RANGE_WORKERS": "9"}), 4)
        self.assertEqual(ht.resolve_tunnel_range_workers({"JFFL_NET_TUNNEL_RANGE_WORKERS": "0"}), 1)
        self.assertEqual(ht.resolve_stall_config({}), (30.0, 8.0))
        self.assertEqual(
            ht.resolve_stall_config({"JFFL_NET_STALL_TIMEOUT": "0", "JFFL_NET_MIN_SPEED_KBS": "4"}),
            (0.0, 4.0),
        )

    def test_host_policy_and_route_plan(self) -> None:
        env = {
            "JFFL_TUNNEL_PROXY": "http://127.0.0.1:18080",
            "JFFL_NET_HOST_POLICY": "site.api.espn.com=direct_only,.github.com=tunnel_first,*=direct_first",
        }
        p_site = ht.build_route_plan(
            "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard", env=env
        )
        self.assertEqual([s["route"] for s in p_site], ["direct"])

        p_gh = ht.build_route_plan("https://api.github.com/repos/x/y", env=env)
        self.assertEqual([s["route"] for s in p_gh], ["tunnel", "direct"])

        p_lm = ht.build_route_plan(
            "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026", env=env
        )
        self.assertEqual([s["route"] for s in p_lm], ["direct", "tunnel"])


class TestExecuteHttpWithTunnel(unittest.TestCase):
    def test_direct_timeout_switches_to_tunnel_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {"JFFL_TUNNEL_PROXY": "http://127.0.0.1:18080"}
            calls: list[tuple[str | None, bool, float]] = []

            def _req(proxy: str | None, disable_env: bool, timeout: float):
                calls.append((proxy, disable_env, timeout))
                if len(calls) == 1:
                    raise TimeoutError("direct timed out")
                return 200, b'{"ok":true}', None

            status, raw, _ = ht.execute_http_with_tunnel(
                url="https://site.api.espn.com/test",
                module="espn.scoreboard",
                purpose="2026w16",
                request_fn=_req,
                base_timeout=25.0,
                log_root=root,
                env=env,
            )
            self.assertEqual(status, 200)
            self.assertEqual(raw, b'{"ok":true}')
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], None)
            self.assertTrue(calls[0][1])
            self.assertEqual(calls[0][2], 20.0)
            self.assertEqual(calls[1][0], "http://127.0.0.1:18080")

            events = net.load_network_events(root)
            self.assertEqual(len(events), 1)
            ev = events[0]
            self.assertEqual(ev["finalRoute"], "tunnel")
            self.assertTrue(ev["switchedToTunnel"])
            self.assertTrue(ev["directFailed"])
            self.assertEqual(ev["attemptCount"], 2)

    def test_direct_503_switches_but_401_and_429_abort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {"JFFL_TUNNEL_PROXY": "http://127.0.0.1:18080"}

            # 503 retries via tunnel
            n = [0]

            def _req_503(_p, _d, _t):
                n[0] += 1
                return (503, b"", None) if n[0] == 1 else (200, b"ok", None)

            st, _, _ = ht.execute_http_with_tunnel(
                url="https://site.api.espn.com/a",
                module="espn.injuries",
                request_fn=_req_503,
                log_root=root,
                env=env,
            )
            self.assertEqual(st, 200)
            self.assertEqual(n[0], 2)

            # 401 and 429 abort immediately
            for code in (401, 429):
                m = [0]

                def _req_4xx(_p, _d, _t, c=code, counter=m):
                    counter[0] += 1
                    raise urllib.error.HTTPError("https://x", c, "err", None, None)  # type: ignore[arg-type]

                with self.assertRaises(urllib.error.HTTPError):
                    ht.execute_http_with_tunnel(
                        url="https://lm-api-reads.fantasy.espn.com/x",
                        module="espn.credentials",
                        request_fn=_req_4xx,
                        log_root=root,
                        env=env,
                    )
                self.assertEqual(m[0], 1)


class TestNflverseStallAndTunnelConcurrency(unittest.TestCase):
    def test_stream_to_file_raises_stall_error(self) -> None:
        class _SlowResp:
            def iter_content(self, _sz: int = 65536):
                yield b"a" * 1024
                yield b"b" * 1024

        t = [0.0]

        def _fake_mono() -> float:
            val = t[0]
            t[0] += 15.0
            return val

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("src.pbp.nflverse.time.monotonic", side_effect=_fake_mono):
                with self.assertRaises(ht.DownloadStallError):
                    nflverse._stream_to_file(
                        _SlowResp(),
                        Path(tmp) / "slow.bin",
                        expected_size=4096,
                        label="slow.bin",
                        stall_timeout_sec=10.0,
                        min_speed_kbps=50.0,
                    )

    def test_download_direct_switches_to_tunnel_with_workers_cap_1(self) -> None:
        seen_workers: list[int | None] = []
        seen_routes: list[str] = []

        def _fake_dl_to_tmp(
            _sess,
            _url,
            tmp: Path,
            *,
            route_label: str = "",
            workers_override: int | None = None,
            **_kw,
        ):
            seen_routes.append(route_label)
            seen_workers.append(workers_override)
            if route_label == "direct":
                raise ht.DownloadStallError("stalled on direct")
            tmp.write_bytes(b"PARQUET_OK")
            return False, {"ETag": '"e1"'}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "_pbp_cache" / "games.parquet"
            dest.parent.mkdir(parents=True, exist_ok=True)
            env = {
                "JFFL_TUNNEL_PROXY": "http://127.0.0.1:18080",
                "JFFL_NET_TUNNEL_RANGE_WORKERS": "1",
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                net.network_log_context(root),
                mock.patch.object(nflverse, "_download_url_to_tmp", side_effect=_fake_dl_to_tmp),
            ):
                changed = nflverse.download_direct(object(), "schedules", "games.parquet", dest)

            self.assertTrue(changed)
            self.assertEqual(dest.read_bytes(), b"PARQUET_OK")
            self.assertEqual(seen_routes, ["direct", "tunnel"])
            self.assertEqual(seen_workers, [None, 1])

            events = net.load_network_events(root)
            self.assertEqual(len(events), 1)
            ev = events[0]
            self.assertEqual(ev["finalRoute"], "tunnel")
            self.assertTrue(ev["switchedToTunnel"])
            self.assertTrue(ev["directFailed"])
            self.assertEqual(ev["attemptCount"], 2)
            self.assertIn("stall", ev["attempts"][0]["error"].lower())


if __name__ == "__main__":
    unittest.main()
