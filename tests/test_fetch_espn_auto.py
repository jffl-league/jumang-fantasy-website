import hashlib
import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from src.common.config import REPO_ROOT, load_dotenv_if_present
from src.common.constants import BJT
from src.common.protocol import redact
from src.espn import archive as espn_archive
from src.espn import cli as espn_cli
from src.espn.checkpoints import find_checkpoint, latest_past_checkpoint, next_checkpoint
from src.espn.credentials import cookie_problem, read_cookies


class TestCheckpointWindow(unittest.TestCase):
    def test_inside_checkpoint_windows_and_boundaries(self) -> None:
        # 2026-12-10 is Thursday -> Checkpoint A at 18:00 BJT
        thu_exact = datetime(2026, 12, 10, 18, 0, tzinfo=BJT)
        cp = find_checkpoint(thu_exact)
        self.assertIsNotNone(cp)
        assert cp is not None
        self.assertEqual(cp[0], "A")

        # 15 minutes before A is still inside window
        thu_before = thu_exact - timedelta(minutes=15)
        self.assertEqual(find_checkpoint(thu_before)[0], "A")  # type: ignore[index]

        # 16 minutes before A is outside window
        self.assertIsNone(find_checkpoint(thu_exact - timedelta(minutes=16)))

        # 2026-12-11 is Friday -> Checkpoint B at 12:55 BJT (+180m inclusive)
        fri_end = datetime(2026, 12, 11, 12, 55, tzinfo=BJT) + timedelta(minutes=180)
        cp_b = find_checkpoint(fri_end)
        self.assertIsNotNone(cp_b)
        assert cp_b is not None
        self.assertEqual(cp_b[0], "B")

    def test_outside_window_and_next_checkpoint(self) -> None:
        # Wednesday 09:00 BJT is outside all checkpoints; next is A (Thursday 18:00)
        wed_morning = datetime(2026, 12, 9, 9, 0, tzinfo=BJT)
        self.assertIsNone(find_checkpoint(wed_morning))
        nxt = next_checkpoint(wed_morning)
        self.assertIsNotNone(nxt)
        assert nxt is not None
        self.assertEqual(nxt[0], "A")

    def test_latest_past_checkpoint_and_allow_delayed_cli(self) -> None:
        # Monday 22:56 BJT (late after D 13:30) -> D
        mon_late = datetime(2026, 12, 14, 22, 56, tzinfo=BJT)
        cp_mon = latest_past_checkpoint(mon_late)
        self.assertIsNotNone(cp_mon)
        assert cp_mon is not None
        self.assertEqual(cp_mon[0], "D")

        # Tuesday 05:21 BJT (before E 12:30) -> D
        tue_early = datetime(2026, 12, 15, 5, 21, tzinfo=BJT)
        cp_tue = latest_past_checkpoint(tue_early)
        self.assertIsNotNone(cp_tue)
        assert cp_tue is not None
        self.assertEqual(cp_tue[0], "D")

        # Wednesday 09:00 BJT -> F (Tuesday 20:00)
        wed_morning = datetime(2026, 12, 9, 9, 0, tzinfo=BJT)
        cp_wed = latest_past_checkpoint(wed_morning)
        self.assertIsNotNone(cp_wed)
        assert cp_wed is not None
        self.assertEqual(cp_wed[0], "F")

        class _FakeDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return mon_late if tz is None else mon_late.astimezone(tz)

        with (
            mock.patch.object(espn_cli, "datetime", _FakeDateTime),
            mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, ["LAR @ SF"])),
        ):
            buf_skip = io.StringIO()
            with mock.patch("sys.stdout", buf_skip):
                rc_skip = espn_cli.main(["--root", str(REPO_ROOT), "--dry-run", "--json-only"])
            self.assertEqual(rc_skip, 0)
            res_skip = json.loads(
                next(
                    line.removeprefix("SYNC_RESULT ")
                    for line in buf_skip.getvalue().splitlines()
                    if line.startswith("SYNC_RESULT ")
                )
            )
            self.assertEqual(res_skip["status"], "SKIP_OUTSIDE_WINDOW")

            buf_delayed = io.StringIO()
            with mock.patch("sys.stdout", buf_delayed):
                rc_delayed = espn_cli.main(
                    ["--root", str(REPO_ROOT), "--dry-run", "--allow-delayed", "--json-only"]
                )
            self.assertEqual(rc_delayed, 0)
            res_delayed = json.loads(
                next(
                    line.removeprefix("SYNC_RESULT ")
                    for line in buf_delayed.getvalue().splitlines()
                    if line.startswith("SYNC_RESULT ")
                )
            )
            self.assertEqual(res_delayed["status"], "DRY_RUN_OK")
            self.assertEqual(res_delayed["checkpoint"], "D")
            self.assertTrue(res_delayed["delayed"])


class TestCredentialsAndDotenv(unittest.TestCase):
    def test_load_dotenv_missing_returns_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"JFFL_ENV_DIR": ""}, clear=False):
                self.assertFalse(load_dotenv_if_present(Path(tmp)))

    def test_load_dotenv_parses_and_preserves_env_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "\n".join(
                    [
                        "# comment line",
                        "",
                        "ESPN_SWID='%7BFROM-DOTENV%7D'",
                        'export ESPN_S2="from-dotenv-s2"',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"ESPN_SWID": "%7BFROM-OS%7D", "JFFL_ENV_DIR": ""}, clear=True
            ):
                loaded = load_dotenv_if_present(root)
                self.assertTrue(loaded)
                # Pre-existing OS env must win over .env
                self.assertEqual(os.environ["ESPN_SWID"], "%7BFROM-OS%7D")
                # Missing key falls back to .env
                self.assertEqual(os.environ["ESPN_S2"], "from-dotenv-s2")
                swid, s2 = read_cookies()
                self.assertEqual(swid, "{FROM-OS}")
                self.assertEqual(s2, "from-dotenv-s2")

    def test_load_dotenv_three_tier_precedence_and_env_d_ordering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "env.d"
            root.mkdir()
            env_d.mkdir()
            (env_d / "01-main.env").write_text(
                "\n".join(
                    [
                        "ESPN_SWID=from-01",
                        "ESPN_S2=from-01-s2",
                        "EDGEONE_API_TOKEN=",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (env_d / "02-override.env").write_text(
                "ESPN_S2=from-02-s2\n",
                encoding="utf-8",
            )
            (root / ".env").write_text(
                "\n".join(
                    [
                        "ESPN_SWID=from-local",
                        "ESPN_S2=from-local-s2",
                        "EDGEONE_API_TOKEN=from-local-token",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"ESPN_SWID": "from-os"}, clear=True):
                loaded = load_dotenv_if_present(root, env_dir=env_d)
                self.assertTrue(loaded)
                # Tier 1: os.environ wins over env.d and .env
                self.assertEqual(os.environ["ESPN_SWID"], "from-os")
                # Tier 2: env.d wins over .env, and later filename overrides earlier
                self.assertEqual(os.environ["ESPN_S2"], "from-02-s2")
                # Empty placeholder in env.d does not block Tier 3 fallback
                self.assertEqual(os.environ["EDGEONE_API_TOKEN"], "from-local-token")

    def test_load_dotenv_uses_jffl_env_dir_env_var(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "custom_env_d"
            root.mkdir()
            env_d.mkdir()
            (env_d / "main.env").write_text("ESPN_S2=from-env-dir-var\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"JFFL_ENV_DIR": str(env_d)}, clear=True):
                loaded = load_dotenv_if_present(root)
                self.assertTrue(loaded)
                self.assertEqual(os.environ["ESPN_S2"], "from-env-dir-var")

    def test_load_dotenv_skips_unreadable_env_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            env_d = base / "locked_env_d"
            root.mkdir()
            env_d.mkdir()
            (root / ".env").write_text("ESPN_S2=from-local-fallback\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch.object(Path, "glob", side_effect=PermissionError("denied")),
            ):
                loaded = load_dotenv_if_present(root, env_dir=env_d)
                self.assertTrue(loaded)
                self.assertEqual(os.environ["ESPN_S2"], "from-local-fallback")

    def test_cookie_problem_and_redact(self) -> None:
        self.assertIsNone(cookie_problem("{ABC-123}", "valid_s2_token"))
        err = cookie_problem("请填入Cookie", "abc")
        self.assertIsNotNone(err)
        assert err is not None
        self.assertIn("非 ASCII", err)

        redacted = redact("SWID=secret1; espn_s2=secret2", "secret1", "secret2")
        self.assertEqual(redacted, "SWID=[REDACTED]; espn_s2=[REDACTED]")


class TestArchivePayload(unittest.TestCase):
    def test_archive_payload_writes_and_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_dir = root / "espn_raw"
            raw_dir.mkdir()
            # Pre-seed 3 older archives with distinct mtimes
            for idx in range(3):
                p = raw_dir / f"espn_2026w14_old{idx}_20261201T00000{idx}Z.json"
                p.write_bytes(b"{}")
                os.utime(p, (1000 + idx, 1000 + idx))

            payload = b'{"teams":[],"schedule":[]}'
            now_utc = datetime(2026, 12, 11, 7, 0, 0, tzinfo=UTC)
            with mock.patch.object(espn_archive, "KEEP_ARCHIVES", 2):
                archived_path, digest = espn_archive.archive_payload(
                    root, 2026, 14, payload, now_utc
                )

            self.assertTrue(archived_path.exists())
            self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
            remaining = list(raw_dir.glob("espn_*w*.json"))
            self.assertEqual(len(remaining), 2)
            self.assertIn(archived_path, remaining)


class TestCompactEspnClientAndSharedPublic(unittest.TestCase):
    def test_parse_nfl_injuries_maps_statuses_and_extracts_ids(self) -> None:
        from src.espn.client import parse_nfl_injuries

        raw = {
            "injuries": [
                {
                    "injuries": [
                        {"status": "Out", "athlete": {"id": "101"}},
                        {
                            "status": "Injured Reserve",
                            "athlete": {
                                "links": [
                                    {"href": "https://www.espn.com/nfl/player/_/id/202/sample"}
                                ]
                            },
                        },
                        {"status": "Questionable", "athlete": {"id": 303}},
                        {"status": "Doubtful", "athlete": {"id": 404}},
                        {"status": "Suspended", "athlete": {"id": 505}},
                        {"status": "Active", "athlete": {"id": 606}},
                    ]
                }
            ]
        }
        parsed = parse_nfl_injuries(raw)
        self.assertEqual(
            parsed,
            {
                101: "OUT",
                202: "INJURY_RESERVE",
                303: "QUESTIONABLE",
                404: "DOUBTFUL",
                505: "SUSPENSION",
                606: "ACTIVE",
            },
        )

    def test_hydrate_boxscore_payload_and_completeness_check(self) -> None:
        from src.espn.client import hydrate_boxscore_payload

        data = {
            "seasonId": 2026,
            "scoringPeriodId": 15,
            "teams": [{"id": 1}, {"id": 2}],
            "players": [
                {"id": 10, "player": {"id": 10, "injuryStatus": "QUESTIONABLE"}},
            ],
            "schedule": [
                {
                    "matchupPeriodId": 15,
                    "home": {
                        "teamId": 1,
                        "rosterForCurrentScoringPeriod": {
                            "entries": [
                                {
                                    "playerId": 10,
                                    "lineupSlotId": 0,
                                    "playerPoolEntry": {"player": {"id": 10, "fullName": "QB A"}},
                                },
                                {
                                    "playerId": 20,
                                    "lineupSlotId": 2,
                                    "playerPoolEntry": {"player": {"id": 20, "fullName": "RB B"}},
                                },
                            ]
                        },
                    },
                    "away": {
                        "teamId": 2,
                        "rosterForCurrentScoringPeriod": {
                            "entries": [
                                {
                                    "playerId": 30,
                                    "lineupSlotId": 4,
                                    "playerPoolEntry": {"player": {"id": 30, "fullName": "WR C"}},
                                }
                            ]
                        },
                    },
                }
            ],
        }
        hydrated, complete = hydrate_boxscore_payload(
            data, 15, shared_injuries={10: "OUT", 20: "INJURY_RESERVE"}
        )
        self.assertTrue(complete)
        self.assertNotIn("players", hydrated)
        t1_entries = hydrated["teams"][0]["roster"]["entries"]
        # kona_player_info overrides shared_injuries on conflicts
        self.assertEqual(t1_entries[0]["playerPoolEntry"]["player"]["injuryStatus"], "QUESTIONABLE")
        self.assertEqual(t1_entries[0]["injuryStatus"], "QUESTIONABLE")
        # shared_injuries fills IR players omitted by kona_player_info
        self.assertEqual(
            t1_entries[1]["playerPoolEntry"]["player"]["injuryStatus"], "INJURY_RESERVE"
        )
        # healthy player defaults to ACTIVE
        t2_entries = hydrated["teams"][1]["roster"]["entries"]
        self.assertEqual(t2_entries[0]["playerPoolEntry"]["player"]["injuryStatus"], "ACTIVE")

        # Missing team roster -> complete=False
        incomplete_data = {"teams": [{"id": 1}, {"id": 2}], "schedule": []}
        _res, complete_false = hydrate_boxscore_payload(incomplete_data, 15)
        self.assertFalse(complete_false)

    def test_fetch_league_payload_compact_and_fallbacks(self) -> None:
        import urllib.error

        from src.espn import client

        calls: list[tuple[list[tuple[str, str]], dict[str, str]]] = []
        compact_complete = json.dumps(
            {
                "teams": [{"id": 1}],
                "schedule": [
                    {
                        "matchupPeriodId": 15,
                        "home": {
                            "teamId": 1,
                            "rosterForCurrentScoringPeriod": {
                                "entries": [
                                    {
                                        "playerId": 10,
                                        "playerPoolEntry": {"player": {"id": 10}},
                                    }
                                ]
                            },
                        },
                    }
                ],
            }
        ).encode("utf-8")

        def _fake_ok(_url, params, headers, _swid, _s2):
            calls.append((list(params), dict(headers)))
            return compact_complete

        with mock.patch.object(client, "_http_get_bytes", side_effect=_fake_ok):
            raw = client.fetch_league_payload(
                2026, 15, 123, "{S}", "s2", shared_injuries={10: "INJURY_RESERVE"}
            )
        self.assertEqual(len(calls), 1)
        self.assertIn(("view", "mBoxscore"), calls[0][0])
        self.assertIn("x-fantasy-filter", calls[0][1])
        parsed = json.loads(raw.decode("utf-8"))
        self.assertEqual(
            parsed["teams"][0]["roster"]["entries"][0]["playerPoolEntry"]["player"]["injuryStatus"],
            "INJURY_RESERVE",
        )

        # HTTP 400 falls back to legacy mRoster; HTTP 429 must NOT fall back
        calls.clear()

        def _fake_400(_url, params, headers, _swid, _s2):
            calls.append((list(params), dict(headers)))
            if ("view", "mBoxscore") in params:
                raise urllib.error.HTTPError(_url, 400, "Bad Request", {}, None)  # type: ignore[arg-type]
            return b'{"teams":[{"id":1,"roster":{"entries":[{}]}}]}'

        with mock.patch.object(client, "_http_get_bytes", side_effect=_fake_400):
            client.fetch_league_payload(2026, 15, 123, "{S}", "s2")
        self.assertEqual(len(calls), 2)
        self.assertIn(("view", "mRoster"), calls[1][0])

        calls.clear()

        def _fake_429(_url, params, headers, _swid, _s2):
            calls.append((list(params), dict(headers)))
            raise urllib.error.HTTPError(_url, 429, "Too Many Requests", {}, None)  # type: ignore[arg-type]

        with (
            mock.patch.object(client, "_http_get_bytes", side_effect=_fake_429),
            self.assertRaises(urllib.error.HTTPError),
        ):
            client.fetch_league_payload(2026, 15, 123, "{S}", "s2")
        self.assertEqual(len(calls), 1)

        # Incomplete compact payload falls back to legacy mRoster
        calls.clear()

        def _fake_incomplete(_url, params, headers, _swid, _s2):
            calls.append((list(params), dict(headers)))
            if ("view", "mBoxscore") in params:
                return b'{"teams":[{"id":1},{"id":2}],"schedule":[]}'
            return b'{"teams":[{"id":1},{"id":2}]}'

        with mock.patch.object(client, "_http_get_bytes", side_effect=_fake_incomplete):
            client.fetch_league_payload(2026, 15, 123, "{S}", "s2")
        self.assertEqual(len(calls), 2)
        self.assertIn(("view", "mRoster"), calls[1][0])

    def test_fetch_cli_reuses_shared_public_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "league.json").write_text(
                json.dumps({"defaultLeague": "elite", "leagues": ["elite"]}),
                encoding="utf-8",
            )
            (cfg_dir / "leagues" / "elite.json").write_text(
                json.dumps(
                    {
                        "slug": "elite",
                        "defaultLeagueId": 1669256142,
                        "expectedTeams": 1,
                        "expectedScoringItemsMin": 1,
                    }
                ),
                encoding="utf-8",
            )
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            (data_dir / "league.json").write_text(
                json.dumps({"leagueId": 1669256142, "season": 2026, "week": 15}),
                encoding="utf-8",
            )
            shared_file = root / "shared-public.json"
            payload_bytes = json.dumps(
                {
                    "settings": {"scoringSettings": {"scoringItems": [{"statId": 0}]}},
                    "teams": [{"id": 1}],
                    "schedule": [],
                }
            ).encode("utf-8")

            with (
                mock.patch.dict(
                    os.environ, {"ESPN_SWID": "{TEST}", "ESPN_S2": "s2test"}, clear=False
                ),
                mock.patch.object(
                    espn_cli, "fetch_scoreboard", return_value=(16, [])
                ) as mock_board,
                mock.patch.object(
                    espn_cli, "fetch_nfl_injuries", return_value={10: "INJURY_RESERVE"}
                ) as mock_inj,
                mock.patch.object(
                    espn_cli, "fetch_league_payload", return_value=payload_bytes
                ) as mock_league,
                mock.patch("sys.stdout", io.StringIO()),
            ):
                rc1 = espn_cli.main(
                    [
                        "--root",
                        str(root),
                        "--force",
                        "--shared-public-file",
                        str(shared_file),
                        "--json-only",
                    ]
                )
                rc2 = espn_cli.main(
                    [
                        "--root",
                        str(root),
                        "--force",
                        "--shared-public-file",
                        str(shared_file),
                        "--json-only",
                    ]
                )
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertEqual(mock_board.call_count, 1)
            self.assertEqual(mock_inj.call_count, 1)
            self.assertEqual(
                mock_league.call_args_list[0].kwargs["shared_injuries"],
                {10: "INJURY_RESERVE"},
            )
            self.assertEqual(
                mock_league.call_args_list[1].kwargs["shared_injuries"],
                {10: "INJURY_RESERVE"},
            )
            # Ensure cookies are never written into shared-public cache
            shared_text = shared_file.read_text(encoding="utf-8")
            self.assertNotIn("TEST", shared_text)
            self.assertNotIn("s2test", shared_text)

    def test_explicit_checkpoint_f_pins_week_and_find_latest_raw_prefers_target_week(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            raw_dir = root / "espn_raw"
            data_dir.mkdir(parents=True)
            raw_dir.mkdir(parents=True)
            (data_dir / "league.json").write_text(
                json.dumps(
                    {
                        "season": 2026,
                        "week": 15,
                        "matchupPeriod": 16,
                        "phase": "closed",
                        "leagueId": 1669256142,
                    }
                ),
                encoding="utf-8",
            )

            # Tuesday 17:16 BJT is outside F window (20:00 BJT), and closer to E (12:30/13:30)
            tue_1716 = datetime(2026, 12, 22, 17, 16, tzinfo=BJT)

            class _FakeDateTime(datetime):
                @classmethod
                def now(cls, tz=None):
                    return tue_1716 if tz is None else tue_1716.astimezone(tz)

            buf = io.StringIO()
            with (
                mock.patch.object(espn_cli, "datetime", _FakeDateTime),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch("sys.stdout", buf),
            ):
                rc = espn_cli.main(
                    [
                        "--root",
                        str(root),
                        "--checkpoint",
                        "F",
                        "--ignore-window",
                        "--dry-run",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc, 0)
            res = json.loads(
                next(
                    line.removeprefix("SYNC_RESULT ")
                    for line in buf.getvalue().splitlines()
                    if line.startswith("SYNC_RESULT ")
                )
            )
            self.assertEqual(res["checkpoint"], "F")
            self.assertEqual(res["week"], 15)
            self.assertFalse(res["delayed"])

            # find_latest_raw prefers matching week over newer cross-week raw
            w15 = raw_dir / "espn_2026w15_aaa_20261222T080000Z.json"
            w16 = raw_dir / "espn_2026w16_bbb_20261222T091657Z.json"
            w15.write_text("{}", encoding="utf-8")
            w16.write_text("{}", encoding="utf-8")
            os.utime(w15, (1000.0, 1000.0))
            os.utime(w16, (2000.0, 2000.0))
            self.assertEqual(espn_archive.find_latest_raw(raw_dir, week=15, season=2026), w15)
            self.assertEqual(espn_archive.find_latest_raw(raw_dir, week=16, season=2026), w16)
            # Fallback to latest espn_*.json when requested week is absent
            self.assertEqual(espn_archive.find_latest_raw(raw_dir, week=14, season=2026), w16)
            self.assertIsNone(espn_archive.find_latest_raw(root / "missing", week=15, season=2026))

    def test_http_get_bytes_streams_progress_and_enforces_total_timeout(self) -> None:
        from src.espn import client

        class _FakeResp:
            def __init__(self, chunks: list[bytes], status_code: int = 200) -> None:
                self._chunks = chunks
                self.status_code = status_code
                self.reason = "OK"
                self.headers: dict[str, str] = {}

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *_args) -> None:
                return None

            def iter_content(self, chunk_size: int = 16384):
                _ = chunk_size
                yield from self._chunks

        # 1) Emits [PROGRESS ...] to stderr on slow trickle download
        clock_ticks = iter([0.0, 6.0, 12.0])
        err_buf = io.StringIO()
        fake_requests = mock.Mock()
        fake_requests.get.return_value = _FakeResp([b"abc", b"def"])
        with (
            mock.patch.object(client, "requests", fake_requests),
            mock.patch.object(client.time, "monotonic", side_effect=lambda: next(clock_ticks)),
            mock.patch.dict(
                os.environ,
                {
                    "JFFL_STREAM_PROGRESS": "1",
                    "JFFL_ESPN_PROGRESS_INTERVAL": "5",
                    "JFFL_ESPN_TOTAL_TIMEOUT": "60",
                },
                clear=False,
            ),
            mock.patch("sys.stderr", err_buf),
        ):
            data = client._http_get_bytes("https://example.com", [], {}, "{S}", "s2")
        self.assertEqual(data, b"abcdef")
        self.assertIn("[PROGRESS", err_buf.getvalue())
        self.assertIn("正在接收数据", err_buf.getvalue())

        # 2) Raises EspnFetchTimeoutError when total elapsed exceeds limit
        timeout_ticks = iter([0.0, 61.0])
        fake_requests.get.return_value = _FakeResp([b"x" * 100, b"y" * 100])
        with (
            mock.patch.object(client, "requests", fake_requests),
            mock.patch.object(client.time, "monotonic", side_effect=lambda: next(timeout_ticks)),
            mock.patch.dict(
                os.environ,
                {"JFFL_ESPN_TOTAL_TIMEOUT": "60", "JFFL_JSON_ONLY": "1"},
                clear=False,
            ),
            self.assertRaises(client.EspnFetchTimeoutError),
        ):
            client._http_get_bytes("https://example.com", [], {}, "{S}", "s2")

    def test_fetch_cli_retries_timeout_and_503_but_not_429_or_401(self) -> None:
        import urllib.error

        from src.espn import client

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            (data_dir / "league.json").write_text(
                json.dumps({"season": 2026, "week": 15, "leagueId": 1669256142}),
                encoding="utf-8",
            )
            valid_payload = json.dumps(
                {
                    "settings": {
                        "scoringSettings": {"scoringItems": [{"id": i} for i in range(12)]}
                    },
                    "teams": [{"id": i} for i in range(1, 17)],
                }
            ).encode("utf-8")

            # Retries EspnFetchTimeoutError + HTTP 503 and succeeds on 3rd attempt
            attempts = [
                client.EspnFetchTimeoutError("too slow"),
                urllib.error.HTTPError("https://x", 503, "Service Unavailable", None, None),  # type: ignore[arg-type]
                valid_payload,
            ]
            sleeps: list[float] = []
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "ESPN_SWID": "{TEST-SWID}",
                        "ESPN_S2": "test_s2_value_1234567890",
                        "JFFL_ESPN_MAX_ATTEMPTS": "4",
                    },
                    clear=False,
                ),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                mock.patch.object(
                    espn_cli, "fetch_league_payload", side_effect=attempts
                ) as mock_fl,
                mock.patch.object(espn_cli, "_retry_sleep", side_effect=sleeps.append),
                mock.patch("sys.stdout", out_buf),
                mock.patch("sys.stderr", err_buf),
            ):
                rc = espn_cli.main(["--root", str(root), "--force"])
            self.assertEqual(rc, 0)
            self.assertEqual(mock_fl.call_count, 3)
            self.assertEqual(sleeps, [2.0, 4.0])
            self.assertIn("[RETRY]", err_buf.getvalue())
            self.assertIn('"status": "FETCHED"', out_buf.getvalue())

            # HTTP 429 and 401 must NEVER retry
            for code, expected_rc, expected_status in (
                (429, 9, "RATE_LIMITED"),
                (401, 4, "AUTH_FAILED"),
            ):
                out_buf = io.StringIO()
                sleeps.clear()
                with (
                    mock.patch.dict(
                        os.environ,
                        {
                            "ESPN_SWID": "{TEST-SWID}",
                            "ESPN_S2": "test_s2_value_1234567890",
                            "JFFL_ESPN_MAX_ATTEMPTS": "4",
                        },
                        clear=False,
                    ),
                    mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                    mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                    mock.patch.object(
                        espn_cli,
                        "fetch_league_payload",
                        side_effect=urllib.error.HTTPError("https://x", code, "err", None, None),  # type: ignore[arg-type]
                    ) as mock_fl,
                    mock.patch.object(espn_cli, "_retry_sleep", side_effect=sleeps.append),
                    mock.patch("sys.stdout", out_buf),
                ):
                    rc_err = espn_cli.main(["--root", str(root), "--force", "--json-only"])
                self.assertEqual(rc_err, expected_rc)
                self.assertEqual(mock_fl.call_count, 1)
                self.assertEqual(sleeps, [])
                self.assertIn(f'"status": "{expected_status}"', out_buf.getvalue())

    def test_http_get_bytes_proxy_and_direct_override(self) -> None:
        from src.espn import client

        class _FakeResp:
            def __init__(self, body: bytes = b"ok") -> None:
                self._body = body
                self.status_code = 200
                self.reason = "OK"
                self.headers: dict[str, str] = {}

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *_args) -> None:
                return None

            def iter_content(self, chunk_size: int = 16384):
                _ = chunk_size
                yield self._body

        # 1) Explicit proxy passes proxies dict to requests.get
        fake_requests = mock.Mock()
        fake_requests.get.return_value = _FakeResp(b"proxied")
        with (
            mock.patch.object(client, "requests", fake_requests),
            mock.patch.dict(os.environ, {"JFFL_JSON_ONLY": "1"}, clear=False),
        ):
            data = client._http_get_bytes(
                "https://example.com",
                [],
                {},
                "{S}",
                "s2",
                proxy="http://127.0.0.1:18080",
            )
        self.assertEqual(data, b"proxied")
        _, kwargs = fake_requests.get.call_args
        self.assertEqual(
            kwargs["proxies"],
            {"http": "http://127.0.0.1:18080", "https": "http://127.0.0.1:18080"},
        )

        # 2) disable_env_proxy uses Session with trust_env=False and clamps timeout
        fake_sess = mock.Mock()
        fake_sess.trust_env = True
        fake_sess.get.return_value = _FakeResp(b"direct")
        fake_sess.__enter__ = mock.Mock(return_value=fake_sess)
        fake_sess.__exit__ = mock.Mock(return_value=False)
        fake_requests = mock.Mock()
        fake_requests.Session.return_value = fake_sess
        with (
            mock.patch.object(client, "requests", fake_requests),
            mock.patch.dict(
                os.environ,
                {
                    "JFFL_JSON_ONLY": "1",
                    "JFFL_ESPN_CONNECT_TIMEOUT": "15",
                    "JFFL_ESPN_READ_TIMEOUT": "25",
                },
                clear=False,
            ),
        ):
            data = client._http_get_bytes(
                "https://example.com",
                [],
                {},
                "{S}",
                "s2",
                disable_env_proxy=True,
                total_timeout_override=12.0,
            )
        self.assertEqual(data, b"direct")
        fake_requests.get.assert_not_called()
        self.assertFalse(fake_sess.trust_env)
        _, sess_kwargs = fake_sess.get.call_args
        self.assertNotIn("proxies", sess_kwargs)
        self.assertEqual(sess_kwargs["timeout"], (12.0, 12.0))

    def test_fetch_cli_fallback_proxy_and_network_log(self) -> None:
        import urllib.error

        from src.espn import client

        proxy_url = "http://user:pass@127.0.0.1:18080"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            (data_dir / "league.json").write_text(
                json.dumps({"season": 2026, "week": 15, "leagueId": 1669256142}),
                encoding="utf-8",
            )
            valid_payload = json.dumps(
                {
                    "settings": {
                        "scoringSettings": {"scoringItems": [{"id": i} for i in range(12)]}
                    },
                    "teams": [{"id": i} for i in range(1, 17)],
                }
            ).encode("utf-8")

            env = {
                "ESPN_SWID": "{SECRET-SWID}",
                "ESPN_S2": "secret_s2_value_1234567890",
                "JFFL_ESPN_MAX_ATTEMPTS": "4",
                "JFFL_ESPN_FALLBACK_PROXY": proxy_url,
                "JFFL_ESPN_DIRECT_TIMEOUT": "15",
            }
            log_path = root / "logs" / "network-route.jsonl"

            # 1) Direct times out -> 2nd attempt uses fallback proxy and succeeds
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            sleeps: list[float] = []
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                mock.patch.object(
                    espn_cli,
                    "fetch_league_payload",
                    side_effect=[
                        client.EspnFetchTimeoutError(f"slow via {proxy_url}"),
                        valid_payload,
                    ],
                ) as mock_fl,
                mock.patch.object(espn_cli, "_retry_sleep", side_effect=sleeps.append),
                mock.patch("sys.stdout", out_buf),
                mock.patch("sys.stderr", err_buf),
            ):
                rc = espn_cli.main(["--root", str(root), "--force"])
            self.assertEqual(rc, 0)
            self.assertEqual(mock_fl.call_count, 2)
            self.assertEqual(sleeps, [2.0])
            first_kwargs = mock_fl.call_args_list[0].kwargs
            second_kwargs = mock_fl.call_args_list[1].kwargs
            self.assertTrue(first_kwargs.get("disable_env_proxy"))
            self.assertEqual(first_kwargs.get("total_timeout_override"), 15.0)
            self.assertIsNone(first_kwargs.get("proxy"))
            self.assertEqual(second_kwargs.get("proxy"), proxy_url)
            self.assertIn("JFFL_ESPN_FALLBACK_PROXY", err_buf.getvalue())
            self.assertIn("[FALLBACK]", err_buf.getvalue())
            self.assertNotIn(proxy_url, err_buf.getvalue())
            self.assertNotIn(proxy_url, out_buf.getvalue())

            sync_line = [
                ln for ln in out_buf.getvalue().splitlines() if ln.startswith("SYNC_RESULT ")
            ][-1]
            sync_data = json.loads(sync_line[len("SYNC_RESULT ") :])
            self.assertEqual(sync_data["fetchRoute"], "fallback_proxy")
            self.assertTrue(sync_data["usedFallbackProxy"])
            self.assertEqual(sync_data["fetchAttempts"], 2)

            log_text = log_path.read_text(encoding="utf-8")
            self.assertNotIn("{SECRET-SWID}", log_text)
            self.assertNotIn("secret_s2_value_1234567890", log_text)
            self.assertNotIn(proxy_url, log_text)
            rec = json.loads(log_text.splitlines()[-1])
            self.assertEqual(rec["module"], "espn.league")
            self.assertEqual(rec["host"], "lm-api-reads.fantasy.espn.com")
            self.assertEqual(rec["outcome"], "FETCHED")
            self.assertEqual(rec["finalRoute"], "tunnel")
            self.assertTrue(rec["switchedToTunnel"])
            self.assertTrue(rec["directFailed"])
            self.assertEqual(rec["attemptCount"], 2)
            self.assertEqual(rec["attempts"][0]["route"], "direct")
            self.assertFalse(rec["attempts"][0]["ok"])
            self.assertEqual(rec["attempts"][1]["route"], "tunnel")
            self.assertTrue(rec["attempts"][1]["ok"])

            # 2) Direct succeeds on first try
            out_buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                mock.patch.object(
                    espn_cli, "fetch_league_payload", return_value=valid_payload
                ) as mock_fl,
                mock.patch("sys.stdout", out_buf),
            ):
                rc = espn_cli.main(["--root", str(root), "--force", "--json-only"])
            self.assertEqual(rc, 0)
            self.assertEqual(mock_fl.call_count, 1)
            rec2 = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual(rec2["outcome"], "FETCHED")
            self.assertEqual(rec2["finalRoute"], "direct")
            self.assertFalse(rec2["switchedToTunnel"])
            self.assertFalse(rec2["directFailed"])
            self.assertEqual(rec2["attemptCount"], 1)

            # 2b) Global HTTPS_PROXY without fallback proxy reports env_proxy (not direct)
            env_proxy = {
                "ESPN_SWID": "{SECRET-SWID}",
                "ESPN_S2": "secret_s2_value_1234567890",
                "HTTPS_PROXY": proxy_url,
            }
            out_buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, env_proxy, clear=False),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                mock.patch.object(espn_cli, "fetch_league_payload", return_value=valid_payload),
                mock.patch("sys.stdout", out_buf),
            ):
                os.environ.pop("JFFL_ESPN_FALLBACK_PROXY", None)
                rc_env = espn_cli.main(["--root", str(root), "--force", "--json-only"])
            self.assertEqual(rc_env, 0)
            rec_env = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual(rec_env["finalRoute"], "env_proxy")
            self.assertEqual(rec_env["configuredMode"], "env_proxy")
            self.assertFalse(rec_env["directFailed"])

            # 3) HTTP 429 and 401 abort immediately without switching to fallback proxy
            for code, expected_rc, expected_outcome in (
                (429, 9, "RATE_LIMITED"),
                (401, 4, "AUTH_FAILED"),
            ):
                out_buf = io.StringIO()
                with (
                    mock.patch.dict(os.environ, env, clear=False),
                    mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                    mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                    mock.patch.object(
                        espn_cli,
                        "fetch_league_payload",
                        side_effect=urllib.error.HTTPError("https://x", code, "err", None, None),  # type: ignore[arg-type]
                    ) as mock_fl,
                    mock.patch("sys.stdout", out_buf),
                ):
                    rc_err = espn_cli.main(["--root", str(root), "--force", "--json-only"])
                self.assertEqual(rc_err, expected_rc)
                self.assertEqual(mock_fl.call_count, 1)
                rec_err = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
                self.assertEqual(rec_err["outcome"], expected_outcome)
                self.assertTrue(rec_err["directFailed"])
                self.assertFalse(rec_err["switchedToTunnel"])
                self.assertEqual(rec_err["attemptCount"], 1)


if __name__ == "__main__":
    unittest.main()
