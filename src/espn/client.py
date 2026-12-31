"""ESPN HTTP 客户端：公开赛程与私有联赛 payload 拉取。"""

from __future__ import annotations

import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from src.common.constants import BJT
from src.common.job_status import update_active_job
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    record_network_event,
)

try:  # 优先用 requests：自动处理 gzip/分块/重试，大响应比 urllib 稳得多
    import requests
except ImportError:  # 极端情况下退回标准库
    requests = None


DEFAULT_CONNECT_TIMEOUT = 15.0
DEFAULT_READ_TIMEOUT = 25.0
DEFAULT_TOTAL_TIMEOUT = 60.0
DEFAULT_DIRECT_TIMEOUT = 20.0
DEFAULT_PROGRESS_INTERVAL = 5.0
_STREAM_CHUNK_SIZE = 16384


class EspnFetchTimeoutError(TimeoutError):
    """ESPN 响应总耗时超过硬超时上限（主动断开以触发重试换连接）。"""


def _read_env_float(name: str, default: float, *, allow_zero: bool = False) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = float(raw.strip())
    except ValueError:
        return default
    if allow_zero and val == 0.0:
        return 0.0
    return val if val > 0 else default


def _should_stream_progress() -> bool:
    if os.environ.get("JFFL_JSON_ONLY") == "1":
        return False
    return sys.stderr.isatty() or os.environ.get("JFFL_STREAM_PROGRESS") == "1"


def _emit_espn_progress(
    total_bytes: int,
    elapsed: float,
    *,
    route_label: str = "",
    attempt_label: str = "",
) -> None:
    ts = datetime.now(BJT).strftime("%H:%M:%S")
    kb = total_bytes / 1024.0
    rate = (kb / elapsed) if elapsed > 0 else 0.0
    tag_parts = [p for p in (route_label, attempt_label) if p]
    tag = f" [{' '.join(tag_parts)}]" if tag_parts else ""
    msg = (
        f"[PROGRESS {ts}] [espn]{tag} 正在接收数据... "
        f"已收 {kb:.1f} KB | 耗时 {elapsed:.0f}s | 速率 {rate:.1f} KB/s"
    )
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()
    update_active_job(
        stage="espn.fetch",
        route=route_label,
        bytes_done=total_bytes,
        speed_kbps=rate,
        message=msg,
        min_interval_sec=2.0,
    )


ESPN_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://fantasy.espn.com",
    "Referer": "https://fantasy.espn.com/",
}

NFL_INJURY_STATUS_MAP: dict[str, str] = {
    "Out": "OUT",
    "Doubtful": "DOUBTFUL",
    "Questionable": "QUESTIONABLE",
    "Injured Reserve": "INJURY_RESERVE",
    "Suspension": "SUSPENSION",
    "Suspended": "SUSPENSION",
    "Active": "ACTIVE",
}

_ATHLETE_ID_RE = re.compile(r"/id/(\d+)")

LEGACY_LEAGUE_VIEWS: tuple[tuple[str, str], ...] = (
    ("view", "mSettings"),
    ("view", "mRoster"),
    ("view", "mMatchupScore"),
    ("view", "mTeam"),
    ("view", "mStandings"),
)

COMPACT_LEAGUE_VIEWS: tuple[tuple[str, str], ...] = (
    ("view", "mSettings"),
    ("view", "mBoxscore"),
    ("view", "mMatchupScore"),
    ("view", "mTeam"),
    ("view", "mStandings"),
    ("view", "kona_player_info"),
)


def _fetch_public_json(
    url: str,
    *,
    module: str = "espn.public",
    purpose: str = "",
    log_root: Path | None = None,
) -> dict[str, Any]:
    headers = dict(ESPN_BROWSER_HEADERS)
    configured_mode, actual_route = detect_effective_route(url)
    t0 = time.monotonic()
    http_status: int | None = None
    byte_count: int | None = None
    outcome = "ok"
    err_text: str | None = None
    try:
        if requests is not None:
            resp = requests.get(url, headers=headers, timeout=(10, 25))
            http_status = int(resp.status_code)
            byte_count = len(resp.content)
            resp.raise_for_status()
            data = resp.json()
        else:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=25) as resp:
                http_status = int(getattr(resp, "status", 200))
                raw = resp.read()
                byte_count = len(raw)
                data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except urllib.error.HTTPError as exc:
        http_status = int(exc.code)
        outcome = "http_error"
        err_text = f"HTTPError: HTTP {exc.code}"
        raise
    except Exception as exc:
        if http_status is not None and http_status >= 400:
            outcome = "http_error"
        else:
            outcome = classify_network_exception(exc)
        err_text = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        record_network_event(
            log_root,
            module=module,
            url=url,
            method="GET",
            purpose=purpose,
            configured_mode=configured_mode,
            final_route=actual_route,
            outcome=outcome,
            duration_sec=time.monotonic() - t0,
            bytes_count=byte_count,
            http_status=http_status,
            error=err_text,
        )


def fetch_scoreboard(season: int, week: int) -> tuple[int, list[str]]:
    """公开 ESPN 赛程，统计 final/total 与未完赛清单。"""
    url = (
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
        f"?dates={season}&seasons={season}&week={week}"
    )
    data = _fetch_public_json(url, module="espn.scoreboard", purpose=f"{season}w{week}")
    events = data.get("events") or []
    pending = [
        ev.get("shortName") or ev.get("name") or str(ev.get("id"))
        for ev in events
        if not ((ev.get("status") or {}).get("type") or {}).get("completed")
    ]
    return len(events), pending


def parse_nfl_injuries(data: Mapping[str, Any]) -> dict[int, str]:
    """纯函数：从公开 NFL injuries 响应解析 {player_id: ESPN_INJURY_STATUS}。"""
    out: dict[int, str] = {}
    for tm in data.get("injuries") or []:
        if not isinstance(tm, Mapping):
            continue
        for item in tm.get("injuries") or []:
            if not isinstance(item, Mapping):
                continue
            athlete = item.get("athlete")
            if not isinstance(athlete, Mapping):
                continue
            raw_pid = athlete.get("id")
            pid: int | None = None
            if raw_pid is not None and not isinstance(raw_pid, bool):
                try:
                    pid = int(raw_pid)
                except (TypeError, ValueError):
                    pid = None
            if pid is None:
                for lnk in athlete.get("links") or []:
                    if not isinstance(lnk, Mapping):
                        continue
                    match = _ATHLETE_ID_RE.search(str(lnk.get("href") or ""))
                    if match:
                        pid = int(match.group(1))
                        break
            raw_status = str(item.get("status") or "").strip()
            if pid is not None and raw_status:
                out[pid] = NFL_INJURY_STATUS_MAP.get(raw_status, raw_status.upper())
    return out


def fetch_nfl_injuries() -> dict[int, str]:
    """拉取公开 NFL 全联盟伤病状态表（可跨联盟共享复用）。"""
    url = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries"
    return parse_nfl_injuries(_fetch_public_json(url, module="espn.injuries", purpose="nfl"))


def hydrate_boxscore_payload(
    data: dict[str, Any],
    week: int | None,
    *,
    shared_injuries: Mapping[int, str] | None = None,
) -> tuple[dict[str, Any], bool]:
    """将紧凑 mBoxscore + kona_player_info payload 规范化为与 mRoster 等价的结构。

    返回 (hydrated_payload, complete)，若任一球队缺失阵容条目则 complete=False。
    """
    target_week: int | None = (
        week if isinstance(week, int) and not isinstance(week, bool) and week > 0 else None
    )
    if target_week is None:
        detected = (data.get("status") or {}).get("currentMatchupPeriod") or data.get(
            "scoringPeriodId"
        )
        if isinstance(detected, int) and not isinstance(detected, bool) and detected > 0:
            target_week = detected

    inj_by_pid: dict[int, str] = {}
    if shared_injuries:
        for pid, status in shared_injuries.items():
            if status:
                inj_by_pid[int(pid)] = str(status)
    for item in data.get("players") or []:
        if not isinstance(item, dict):
            continue
        pl = item.get("player")
        if not isinstance(pl, dict):
            continue
        pid = pl.get("id")
        if pid is None:
            pid = item.get("id")
        st = pl.get("injuryStatus")
        if isinstance(pid, int) and not isinstance(pid, bool) and st:
            inj_by_pid[pid] = str(st)

    roster_by_tid: dict[int, dict[str, Any]] = {}
    for m in data.get("schedule") or []:
        if not isinstance(m, dict):
            continue
        if target_week is not None and m.get("matchupPeriodId") != target_week:
            continue
        for side in ("home", "away"):
            side_data = m.get(side)
            if not isinstance(side_data, dict):
                continue
            tid = side_data.get("teamId")
            rfc = side_data.get("rosterForCurrentScoringPeriod")
            if (
                isinstance(tid, int)
                and not isinstance(tid, bool)
                and isinstance(rfc, dict)
                and isinstance(rfc.get("entries"), list)
                and rfc["entries"]
            ):
                entries: list[dict[str, Any]] = []
                for entry in rfc["entries"]:
                    if not isinstance(entry, dict):
                        continue
                    ec = dict(entry)
                    ppe = ec.get("playerPoolEntry")
                    if isinstance(ppe, dict):
                        ppe_c = dict(ppe)
                        pl = ppe_c.get("player")
                        if isinstance(pl, dict):
                            pl_c = dict(pl)
                            pid = pl_c.get("id")
                            if pid is None:
                                pid = ec.get("playerId")
                            st = (
                                inj_by_pid.get(pid, "ACTIVE")
                                if isinstance(pid, int) and not isinstance(pid, bool)
                                else "ACTIVE"
                            )
                            pl_c["injuryStatus"] = st
                            ec["injuryStatus"] = st
                            ppe_c["player"] = pl_c
                        ec["playerPoolEntry"] = ppe_c
                    entries.append(ec)
                roster_by_tid[tid] = {"entries": entries}

    teams = data.get("teams") or []
    for team in teams:
        if not isinstance(team, dict):
            continue
        existing_entries = (team.get("roster") or {}).get("entries")
        tid = team.get("id")
        if not existing_entries and isinstance(tid, int) and tid in roster_by_tid:
            team["roster"] = roster_by_tid[tid]

    data.pop("players", None)
    complete = bool(teams) and all(
        isinstance(t, dict) and bool((t.get("roster") or {}).get("entries")) for t in teams
    )
    return data, complete


def _http_get_bytes(
    url: str,
    params: list[tuple[str, str]],
    headers: dict[str, str],
    swid: str,
    espn_s2: str,
    *,
    proxy: str | None = None,
    disable_env_proxy: bool = False,
    total_timeout_override: float | None = None,
    route_label: str = "",
    attempt_label: str = "",
) -> bytes:
    connect_timeout = _read_env_float("JFFL_ESPN_CONNECT_TIMEOUT", DEFAULT_CONNECT_TIMEOUT)
    read_timeout = _read_env_float("JFFL_ESPN_READ_TIMEOUT", DEFAULT_READ_TIMEOUT)
    if total_timeout_override is not None and total_timeout_override > 0:
        total_timeout = float(total_timeout_override)
    else:
        total_timeout = _read_env_float(
            "JFFL_ESPN_TOTAL_TIMEOUT", DEFAULT_TOTAL_TIMEOUT, allow_zero=True
        )
    if total_timeout > 0:
        connect_timeout = min(connect_timeout, total_timeout)
        read_timeout = min(read_timeout, total_timeout)
    progress_interval = _read_env_float("JFFL_ESPN_PROGRESS_INTERVAL", DEFAULT_PROGRESS_INTERVAL)
    stream_progress = _should_stream_progress()

    started = time.monotonic()
    last_progress = started
    total_bytes = 0
    chunks: list[bytes] = []

    if requests is not None:
        req_kwargs: dict[str, Any] = {
            "params": params,
            "headers": headers,
            "cookies": {"SWID": swid, "espn_s2": espn_s2},
            "timeout": (connect_timeout, read_timeout),
            "stream": True,
        }
        if proxy:
            req_kwargs["proxies"] = {"http": proxy, "https": proxy}

        def _consume_response(resp: Any) -> bytes:
            nonlocal last_progress, total_bytes
            if resp.status_code >= 400:
                # 转成 urllib 的 HTTPError，让调用方沿用同一套 401/403/404/429 分类
                raise urllib.error.HTTPError(
                    url, resp.status_code, resp.reason or "", cast(Any, resp.headers), None
                )
            for chunk in resp.iter_content(chunk_size=_STREAM_CHUNK_SIZE):
                if chunk:
                    chunks.append(chunk)
                    total_bytes += len(chunk)
                now = time.monotonic()
                elapsed = now - started
                if total_timeout > 0 and elapsed > total_timeout:
                    raise EspnFetchTimeoutError(
                        f"ESPN 响应总耗时超过 {total_timeout:.0f}s"
                        f"（已接收 {total_bytes / 1024:.1f} KB），主动断开连接以重试"
                    )
                if stream_progress and now - last_progress >= progress_interval:
                    _emit_espn_progress(
                        total_bytes,
                        elapsed,
                        route_label=route_label,
                        attempt_label=attempt_label,
                    )
                    last_progress = now
            return b"".join(chunks)

        if not proxy and disable_env_proxy:
            with requests.Session() as sess:
                sess.trust_env = False
                with sess.get(url, **req_kwargs) as resp:
                    return _consume_response(resp)
        with requests.get(url, **req_kwargs) as resp:
            return _consume_response(resp)

    body = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url + "?" + body,
        headers=dict(headers, **{"Cookie": "SWID=%s; espn_s2=%s" % (swid, espn_s2)}),
    )
    if proxy:
        opener: Any = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
        cm = opener.open(req, timeout=read_timeout)
    elif disable_env_proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        cm = opener.open(req, timeout=read_timeout)
    else:
        cm = urllib.request.urlopen(req, timeout=read_timeout)
    with cm as resp:
        while True:
            chunk = resp.read(_STREAM_CHUNK_SIZE)
            if not chunk:
                break
            chunks.append(chunk)
            total_bytes += len(chunk)
            now = time.monotonic()
            elapsed = now - started
            if total_timeout > 0 and elapsed > total_timeout:
                raise EspnFetchTimeoutError(
                    f"ESPN 响应总耗时超过 {total_timeout:.0f}s"
                    f"（已接收 {total_bytes / 1024:.1f} KB），主动断开连接以重试"
                )
            if stream_progress and now - last_progress >= progress_interval:
                _emit_espn_progress(
                    total_bytes,
                    elapsed,
                    route_label=route_label,
                    attempt_label=attempt_label,
                )
                last_progress = now
        declared = resp.headers.get("Content-Length")
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
    raw = b"".join(chunks)
    if declared and declared.isdigit() and len(raw) != int(declared):
        raise OSError("响应长度不完整：收到 %d 字节，声明 %s 字节" % (len(raw), declared))
    if "gzip" in encoding:
        raw = gzip.decompress(raw)
    elif "deflate" in encoding:
        raw = zlib.decompress(raw)
    return raw


def fetch_league_payload(
    season: int,
    week: int | None,
    league_id: int,
    swid: str,
    espn_s2: str,
    *,
    compact: bool = True,
    shared_injuries: Mapping[int, str] | None = None,
    proxy: str | None = None,
    disable_env_proxy: bool = False,
    total_timeout_override: float | None = None,
    route_label: str = "",
    attempt_label: str = "",
) -> bytes:
    url = (
        "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
        f"seasons/{season}/segments/0/leagues/{league_id}"
    )
    headers = dict(ESPN_BROWSER_HEADERS)
    extra_kwargs: dict[str, Any] = {}
    if proxy is not None:
        extra_kwargs["proxy"] = proxy
    if disable_env_proxy:
        extra_kwargs["disable_env_proxy"] = True
    if total_timeout_override is not None:
        extra_kwargs["total_timeout_override"] = total_timeout_override
    if route_label:
        extra_kwargs["route_label"] = route_label
    if attempt_label:
        extra_kwargs["attempt_label"] = attempt_label

    if compact:
        compact_params = list(COMPACT_LEAGUE_VIEWS)
        if week is not None:
            compact_params.append(("scoringPeriodId", str(week)))
        stat_key = (
            f"00{season}{week:02d}"
            if isinstance(week, int) and not isinstance(week, bool)
            else f"00{season}"
        )
        filter_payload = {
            "players": {
                "filterStatus": {"value": ["ONTEAM"]},
                "filterInjured": {"value": True},
                "filterStatsForTopScoringPeriodIds": {
                    "value": 1,
                    "additionalValue": [stat_key],
                },
                "sortPercOwned": {"sortAsc": False, "sortPriority": 1},
                "limit": 500,
            }
        }
        compact_headers = dict(
            headers, **{"x-fantasy-filter": json.dumps(filter_payload, separators=(",", ":"))}
        )
        try:
            raw_compact = _http_get_bytes(
                url,
                compact_params,
                compact_headers,
                swid,
                espn_s2,
                **extra_kwargs,
            )
            parsed = json.loads(raw_compact.decode("utf-8"))
            if isinstance(parsed, dict):
                hydrated, complete = hydrate_boxscore_payload(
                    parsed, week, shared_injuries=shared_injuries
                )
                if complete:
                    return json.dumps(hydrated, ensure_ascii=False, separators=(",", ":")).encode(
                        "utf-8"
                    )
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise

    params = list(LEGACY_LEAGUE_VIEWS)
    if week is not None:
        params.append(("scoringPeriodId", str(week)))
    return _http_get_bytes(
        url,
        params,
        headers,
        swid,
        espn_s2,
        **extra_kwargs,
    )
