"""ESPN HTTP 客户端：公开赛程与私有联赛 payload 拉取。"""

from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any, cast

try:  # 优先用 requests：自动处理 gzip/分块/重试，大响应比 urllib 稳得多
    import requests
except ImportError:  # 极端情况下退回标准库
    requests = None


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


def fetch_scoreboard(season: int, week: int) -> tuple[int, list[str]]:
    """公开 ESPN 赛程，统计 final/total 与未完赛清单。"""
    url = (
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
        f"?dates={season}&seasons={season}&week={week}"
    )
    headers = dict(ESPN_BROWSER_HEADERS)
    if requests is not None:
        resp = requests.get(
            url,
            headers=headers,
            timeout=(10, 60),
        )
        resp.raise_for_status()
        data = resp.json()
    else:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
    events = data.get("events") or []
    pending = [
        ev.get("shortName") or ev.get("name") or str(ev.get("id"))
        for ev in events
        if not ((ev.get("status") or {}).get("type") or {}).get("completed")
    ]
    return len(events), pending


def fetch_league_payload(
    season: int, week: int | None, league_id: int, swid: str, espn_s2: str
) -> bytes:
    url = (
        "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
        f"seasons/{season}/segments/0/leagues/{league_id}"
    )
    params = [
        ("view", "mSettings"),
        ("view", "mRoster"),
        ("view", "mMatchupScore"),
        ("view", "mTeam"),
        ("view", "mStandings"),
    ]
    if week is not None:
        params.append(("scoringPeriodId", str(week)))
    headers = dict(ESPN_BROWSER_HEADERS)

    if requests is not None:
        resp = requests.get(
            url,
            params=params,
            headers=headers,
            cookies={"SWID": swid, "espn_s2": espn_s2},
            timeout=(20, 180),
        )
        if resp.status_code >= 400:
            # 转成 urllib 的 HTTPError，让调用方沿用同一套 401/403/404 分类
            raise urllib.error.HTTPError(
                url, resp.status_code, resp.reason or "", cast(Any, resp.headers), None
            )
        return resp.content

    body = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url + "?" + body,
        headers=dict(headers, **{"Cookie": "SWID=%s; espn_s2=%s" % (swid, espn_s2)}),
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = resp.read()
        declared = resp.headers.get("Content-Length")
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
    if declared and declared.isdigit() and len(raw) != int(declared):
        raise OSError("响应长度不完整：收到 %d 字节，声明 %s 字节" % (len(raw), declared))
    if "gzip" in encoding:
        raw = gzip.decompress(raw)
    elif "deflate" in encoding:
        raw = zlib.decompress(raw)
    return raw
