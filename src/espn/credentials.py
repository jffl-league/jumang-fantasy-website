"""ESPN Cookie 凭据读取、格式检查与只读在线体检。"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from src.common.config import load_league_config
from src.common.constants import BJT
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    record_network_event,
)
from src.common.protocol import emit_sync, redact, say
from src.espn.client import ESPN_BROWSER_HEADERS

try:
    import requests
except ImportError:
    requests = None

_CFG = load_league_config()
EXPECTED_TEAMS = int(_CFG.get("expectedTeams", 16))
EXPECTED_SCORING_ITEMS_MIN = int(_CFG.get("expectedScoringItemsMin", 10))


def read_cookies(env_prefix: str = "") -> tuple[str, str]:
    """读取 ESPN Cookie；若配置了按盟环境变量前缀则优先读取，否则回退公共环境变量。"""
    prefix = (env_prefix or "").strip()
    raw_swid = (os.environ.get(f"{prefix}ESPN_SWID") if prefix else None) or os.environ.get(
        "ESPN_SWID"
    )
    raw_s2 = (os.environ.get(f"{prefix}ESPN_S2") if prefix else None) or os.environ.get("ESPN_S2")
    swid = urllib.parse.unquote((raw_swid or "").strip())
    espn_s2 = (raw_s2 or "").strip()
    return swid, espn_s2


def cookie_problem(swid: str, espn_s2: str) -> str | None:
    """检查 Cookie 里是否残留中文占位符 / 全角字符（HTTP 头只接受 latin-1）。"""
    for name, value in (("ESPN_SWID", swid), ("ESPN_S2", espn_s2)):
        if not value:
            return None  # 缺失由 COOKIE_MISSING 处理
        bad = [(i, c) for i, c in enumerate(value) if ord(c) > 127]
        if bad:
            pos = bad[0][0]
            return (
                "%s 第 %d 个字符起含非 ASCII 字符（常见于未替换的中文占位符或全角符号）；"
                "请重新从浏览器复制纯英文/数字的 Cookie 值。" % (name, pos + 1)
            )
    return None


def _fail(code: int, status: str, detail: str, json_only: bool, secrets=(), **extra) -> int:
    msg = status + ": " + redact(detail, *secrets)
    if not json_only:
        say("[SYNC] " + msg)
    payload = {"status": status, "detail": redact(detail, *secrets), "exitCode": code}
    payload.update(extra)
    emit_sync(payload)
    return code


def check_credentials(
    season: int,
    league_id: int,
    json_only: bool,
    *,
    expected_teams: int | None = None,
    expected_scoring_items_min: int | None = None,
    env_prefix: str = "",
    log_root: Path | None = None,
) -> int:
    """凭据体检：只报告「已读取/缺失/格式错/失效」，不写文件、不输出 Cookie 值。"""
    min_teams = EXPECTED_TEAMS if expected_teams is None else int(expected_teams)
    min_items = (
        EXPECTED_SCORING_ITEMS_MIN
        if expected_scoring_items_min is None
        else int(expected_scoring_items_min)
    )
    swid, espn_s2 = read_cookies(env_prefix)
    present = {"ESPN_SWID": bool(swid), "ESPN_S2": bool(espn_s2)}
    if not swid or not espn_s2:
        return _fail(
            3,
            "CREDENTIAL_MISSING",
            "凭据状态：缺失。请在运行环境环境变量或项目根目录 .env 中"
            "设置 ESPN_SWID / ESPN_S2（不要写入任务提示词、代码或网站）。",
            json_only,
            credentialStatus="MISSING",
            present=present,
            swidUrlDecoded=bool(swid),
        )
    problem = cookie_problem(swid, espn_s2)
    if problem:
        return _fail(
            3,
            "CREDENTIAL_INVALID_FORMAT",
            "凭据状态：格式错误。" + problem,
            json_only,
            credentialStatus="INVALID_FORMAT",
            present=present,
            swidUrlDecoded=True,
        )

    url = (
        "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
        f"seasons/{season}/segments/0/leagues/{league_id}"
    )
    params = [("view", "mSettings"), ("view", "mTeam")]
    headers = dict(ESPN_BROWSER_HEADERS)
    status, raw = None, b""
    configured_mode, actual_route = detect_effective_route(url)
    t0 = time.monotonic()
    net_outcome = "ok"
    net_error: str | None = None
    try:
        if requests is not None:
            resp = requests.get(
                url,
                params=params,
                headers=headers,
                cookies={"SWID": swid, "espn_s2": espn_s2},
                timeout=(10, 30),
            )
            status, raw = resp.status_code, resp.content
        else:
            body = urllib.parse.urlencode(params)
            req = urllib.request.Request(
                url + "?" + body,
                headers=dict(headers, **{"Cookie": "SWID=%s; espn_s2=%s" % (swid, espn_s2)}),
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                status, raw = resp.status, resp.read()
        if status >= 400:
            net_outcome = "http_error"
            net_error = f"HTTP {status}"
    except urllib.error.HTTPError as e:
        status = e.code
        net_outcome = "http_error"
        net_error = f"HTTPError: HTTP {e.code}"
    except Exception as e:
        net_outcome = classify_network_exception(e)
        net_error = f"{type(e).__name__}: {e}"
        return _fail(
            6,
            "NETWORK_ERROR",
            "凭据状态：无法校验（网络错误 %s）；未写任何数据。" % type(e).__name__,
            json_only,
            credentialStatus="UNVERIFIED",
            present=present,
            swidUrlDecoded=True,
        )
    finally:
        record_network_event(
            log_root,
            module="espn.credentials",
            url=url,
            method="GET",
            purpose=f"league:{league_id}",
            configured_mode=configured_mode,
            final_route=actual_route,
            outcome=net_outcome,
            duration_sec=time.monotonic() - t0,
            bytes_count=len(raw) if raw else None,
            http_status=int(status) if status is not None else None,
            error=net_error,
            extra_secrets=(swid, espn_s2),
        )

    if status in (401, 403):
        return _fail(
            4,
            "CREDENTIAL_EXPIRED",
            "凭据状态：失效（ESPN 返回 HTTP %d）。保留上次成功数据，"
            "请在用户级环境变量中更新后重启 WorkBuddy。" % status,
            json_only,
            credentialStatus="EXPIRED",
            present=present,
            swidUrlDecoded=True,
        )
    if status == 404:
        return _fail(
            5,
            "NOT_FOUND",
            "凭据状态：已读取，但联赛端点返回 404（非 Cookie 问题）。",
            json_only,
            credentialStatus="NOT_FOUND",
            present=present,
            swidUrlDecoded=True,
        )
    if status is None or status >= 400:
        return _fail(
            6,
            "NETWORK_ERROR",
            "凭据状态：无法校验（HTTP %s）。" % status,
            json_only,
            credentialStatus="UNVERIFIED",
            present=present,
            swidUrlDecoded=True,
        )

    try:
        data = json.loads(raw.decode("utf-8"))
        items = ((data.get("settings") or {}).get("scoringSettings") or {}).get(
            "scoringItems"
        ) or []
        ok = len(items) >= min_items and len(data.get("teams") or []) >= min_teams
    except Exception:
        ok = False
    if not ok:
        return _fail(
            7,
            "INVALID_PAYLOAD",
            "凭据状态：响应结构异常，无法确认可用；未写任何数据。",
            json_only,
            credentialStatus="UNVERIFIED",
            present=present,
            swidUrlDecoded=True,
        )

    emit_sync(
        {
            "status": "CREDENTIAL_READY",
            "exitCode": 0,
            "credentialStatus": "READY",
            "present": present,
            "swidUrlDecoded": True,
            "season": season,
            "leagueId": league_id,
            "checkedAt": datetime.now(BJT).isoformat(timespec="seconds"),
        }
    )
    return 0
