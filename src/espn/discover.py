"""ESPN 账号联盟自动发现、赛制兼容性检查与单盟规则推导工具。"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, cast

from src.common.config import (
    REPO_ROOT,
    list_configured_leagues,
    load_dotenv_if_present,
    load_league_config,
)
from src.common.constants import NON_SCORING_SLOTS, SLOT_MAP
from src.common.io import configure_utf8_stdout
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    network_log_context,
    record_network_event,
)
from src.common.protocol import emit_sync, redact, say
from src.espn.client import ESPN_BROWSER_HEADERS
from src.espn.credentials import cookie_problem, read_cookies

try:
    import requests
except ImportError:
    requests = None

CANONICAL_STARTER_SLOT_IDS: tuple[int, ...] = (
    0,
    2,
    3,
    4,
    5,
    6,
    23,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    16,
    17,
)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def validate_slug(slug: str) -> str:
    """校验并规范化联盟 slug（仅允许小写字母、数字、下划线与连字符）。"""
    clean = (slug or "").strip().lower()
    if not _SLUG_RE.match(clean):
        raise ValueError(f"无效联盟 slug: {slug!r}（仅允许小写字母/数字开头，后接 a-z、0-9、-、_）")
    return clean


def parse_fan_leagues(fan_payload: dict[str, Any], *, game: str = "ffl") -> list[dict[str, Any]]:
    """从 ESPN Fan API preferences 中提取去重后的联盟清单。"""
    target_game = (game or "ffl").strip().lower()
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    for pref in fan_payload.get("preferences") or []:
        if not isinstance(pref, dict):
            continue
        md = pref.get("metaData") or {}
        entry = md.get("entry") or {}
        if not isinstance(entry, dict) or "groups" not in entry:
            continue
        raw_game = str(entry.get("abbrev") or "").strip().lower()
        if not raw_game:
            continue
        if target_game != "all" and raw_game != target_game:
            continue
        season_id = entry.get("seasonId")
        if not isinstance(season_id, int) or isinstance(season_id, bool):
            continue
        for grp in entry.get("groups") or []:
            if not isinstance(grp, dict):
                continue
            gid = grp.get("groupId")
            if not isinstance(gid, int) or isinstance(gid, bool):
                continue
            key = (raw_game, season_id, gid)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "game": raw_game,
                    "seasonId": season_id,
                    "leagueId": gid,
                    "name": str(grp.get("groupName") or f"League {gid}"),
                    "groupSize": grp.get("groupSize"),
                }
            )
    return out


def infer_roster_slots(lineup_slot_counts: dict[str, Any]) -> list[str]:
    """将 ESPN lineupSlotCounts 映射为前端/构建器使用的有序首发槽位数组。"""
    counts: dict[int, int] = {}
    for raw_id, raw_cnt in (lineup_slot_counts or {}).items():
        try:
            sid = int(raw_id)
            cnt = int(raw_cnt)
        except (TypeError, ValueError):
            continue
        if sid in NON_SCORING_SLOTS or cnt <= 0:
            continue
        counts[sid] = cnt

    ordered_ids = [sid for sid in CANONICAL_STARTER_SLOT_IDS if sid in counts]
    extra_ids = sorted(sid for sid in counts if sid not in CANONICAL_STARTER_SLOT_IDS)
    slots: list[str] = []
    for sid in [*ordered_ids, *extra_ids]:
        label = SLOT_MAP.get(sid)
        if not label:
            continue
        slots.extend([label] * counts[sid])
    return slots


def infer_league_config(
    payload: dict[str, Any],
    *,
    slug: str,
    name: str | None = None,
    short_name: str | None = None,
    code: str | None = None,
    order: int | None = None,
    common_cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """根据 ESPN mSettings/mTeam payload 自动推导最小单盟配置与兼容性警告。"""
    clean_slug = validate_slug(slug)
    settings = payload.get("settings") or {}
    scoring = settings.get("scoringSettings") or {}
    schedule = settings.get("scheduleSettings") or {}
    roster = settings.get("rosterSettings") or {}
    teams = payload.get("teams") or []

    scoring_type = str(scoring.get("scoringType") or "H2H_POINTS")
    enhancement = str(scoring.get("scoringEnhancementType") or "")
    league_id = payload.get("id")
    season_id = payload.get("seasonId") or (common_cfg or {}).get("defaultSeason") or 2026
    raw_name = str(settings.get("name") or f"League {league_id or clean_slug}").strip()
    display_name = (name or raw_name).strip()
    display_short = (short_name or display_name).strip()
    brand_code = (code or f"JFFL-{clean_slug.upper()}").strip()

    expected_teams = int(settings.get("size") or len(teams) or 16)
    divisions_raw = schedule.get("divisions") or []
    divisions = (
        max(1, len(divisions_raw)) if isinstance(divisions_raw, list) and divisions_raw else 1
    )
    playoff_teams = int(schedule.get("playoffTeamCount") or 0)
    reg_weeks = int(schedule.get("matchupPeriodCount") or 14)
    has_sep = playoff_teams > 0
    reseed = bool(schedule.get("playoffReseed", False)) if has_sep else False

    warnings: list[str] = []
    if scoring_type != "H2H_POINTS":
        detail = f"{scoring_type}/{enhancement}" if enhancement else scoring_type
        warnings.append(
            f"非 H2H_POINTS 赛制（{detail}）：现行 1v1 对局与 PBP 链路仅支持 H2H 积分盟"
        )
    if playoff_teams not in (0, 4, 6, 7, 8):
        warnings.append(
            f"季后赛球队数为 {playoff_teams}（前端对阵图目前支持 4 / 6 / 7 / 8 队或 0 队）"
        )

    cfg: dict[str, Any] = {
        "slug": clean_slug,
        "name": display_name,
        "shortName": display_short,
    }
    if order is not None:
        cfg["order"] = int(order)
    cfg.update(
        {
            "syncEnabled": True,
            "defaultLeagueId": int(league_id) if league_id is not None else None,
            "expectedTeams": expected_teams,
            "divisions": divisions,
            "playoffTeams": playoff_teams,
            "regularSeasonWeeks": reg_weeks,
            "hasSeparatePlayoffPeriods": has_sep,
            "reseed": reseed,
            "lockPostseasonSeeds": False,
            "relegation": None,
            "lockedPlayoffSeeds": {},
        }
    )

    inferred_slots = infer_roster_slots(roster.get("lineupSlotCounts") or {})
    common_slots = (common_cfg or {}).get("rosterSlots")
    if inferred_slots and inferred_slots != common_slots:
        cfg["rosterSlots"] = inferred_slots

    cfg["brand"] = {
        "title": display_name,
        "code": brand_code,
        "established": int(season_id),
        "logo": "assets/jffl-logo.webp",
        "qrcode": "assets/jffl-qrcode.png",
    }
    return cfg, warnings


def _redact_secrets(text: str, swid: str, espn_s2: str) -> str:
    return redact(
        text,
        swid,
        espn_s2,
        urllib.parse.quote(swid, safe=""),
        urllib.parse.quote(espn_s2, safe=""),
    )


def _http_get_json(
    url: str,
    *,
    params: list[tuple[str, str]] | None = None,
    swid: str = "",
    espn_s2: str = "",
    timeout: float = 20.0,
    module: str = "espn.discover",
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
            resp = requests.get(
                url,
                params=params,
                headers=headers,
                cookies={"SWID": swid, "espn_s2": espn_s2},
                timeout=(10.0, timeout),
            )
            http_status = int(resp.status_code)
            byte_count = len(resp.content)
            if resp.status_code >= 400:
                outcome = "http_error"
                err_text = f"HTTP {resp.status_code}"
                raise urllib.error.HTTPError(
                    url, resp.status_code, resp.reason or "", cast(Any, resp.headers), None
                )
            return cast(dict[str, Any], resp.json())

        full_url = url + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(
            full_url,
            headers={**headers, "Cookie": f"SWID={swid}; espn_s2={espn_s2}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http_status = int(getattr(resp, "status", 200))
            raw = resp.read()
            byte_count = len(raw)
            return cast(dict[str, Any], json.loads(raw.decode("utf-8")))
    except urllib.error.HTTPError as exc:
        http_status = int(exc.code)
        outcome = "http_error"
        err_text = f"HTTPError: HTTP {exc.code}"
        raise
    except Exception as exc:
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
            extra_secrets=(swid, espn_s2),
        )


def fetch_fan_leagues(swid: str, espn_s2: str) -> dict[str, Any]:
    """查询 ESPN Fan API 获取当前账号名下全部联赛列表。"""
    url = "https://fan.api.espn.com/apis/v2/fans/" + urllib.parse.quote(swid, safe="")
    return _http_get_json(
        url,
        swid=swid,
        espn_s2=espn_s2,
        module="espn.discover.fan",
        purpose="fan",
    )


def fetch_league_settings(
    season: int, league_id: int, swid: str, espn_s2: str, *, game: str = "ffl"
) -> dict[str, Any]:
    """拉取单个 ESPN 联盟的 mSettings / mTeam / mStatus 元数据。"""
    url = (
        f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/{game.lower()}/"
        f"seasons/{season}/segments/0/leagues/{league_id}"
    )
    return _http_get_json(
        url,
        params=[("view", "mSettings"), ("view", "mTeam"), ("view", "mStatus")],
        swid=swid,
        espn_s2=espn_s2,
        module="espn.discover.settings",
        purpose=f"{game}:{season}:{league_id}",
    )


def _configured_id_map(root: Path) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for slug in list_configured_leagues(root):
        try:
            cfg = load_league_config(root, league=slug)
        except ValueError:
            continue
        lid = cfg.get("defaultLeagueId")
        if isinstance(lid, int) and not isinstance(lid, bool):
            mapping[lid] = slug
    return mapping


def run_discover(
    args: argparse.Namespace,
    *,
    fan_fetcher: Any = None,
    settings_fetcher: Any = None,
) -> int:
    root = Path(args.root).resolve() if getattr(args, "root", None) else REPO_ROOT
    json_only = bool(getattr(args, "json_only", False))
    game = str(getattr(args, "game", "ffl") or "ffl").lower()
    no_details = bool(getattr(args, "no_details", False))

    load_dotenv_if_present(root)
    with network_log_context(root):
        return _run_discover_inner(
            args, root, json_only, game, no_details, fan_fetcher, settings_fetcher
        )


def _run_discover_inner(
    args: argparse.Namespace,
    root: Path,
    json_only: bool,
    game: str,
    no_details: bool,
    fan_fetcher: Any,
    settings_fetcher: Any,
) -> int:
    swid, espn_s2 = read_cookies()
    if not swid or not espn_s2:
        emit_sync({"status": "CREDENTIAL_MISSING", "exitCode": 3})
        if not json_only:
            say("[DISCOVER] 缺少 ESPN_SWID / ESPN_S2 凭据。")
        return 3
    problem = cookie_problem(swid, espn_s2)
    if problem:
        emit_sync({"status": "CREDENTIAL_INVALID_FORMAT", "detail": problem, "exitCode": 3})
        if not json_only:
            say("[DISCOVER] " + problem)
        return 3

    fetch_fan = fan_fetcher or fetch_fan_leagues
    fetch_settings = settings_fetcher or fetch_league_settings
    try:
        fan_payload = fetch_fan(swid, espn_s2)
    except urllib.error.HTTPError as exc:
        code = 4 if exc.code in (401, 403) else 6
        status = "AUTH_FAILED" if code == 4 else "NETWORK_ERROR"
        emit_sync({"status": status, "detail": f"HTTP {exc.code}", "exitCode": code})
        return code
    except Exception as exc:
        detail = _redact_secrets(f"{type(exc).__name__}: {exc}", swid, espn_s2)
        emit_sync({"status": "NETWORK_ERROR", "detail": detail, "exitCode": 6})
        return 6

    configured = _configured_id_map(root)
    raw_leagues = parse_fan_leagues(fan_payload, game=game)
    enriched: list[dict[str, Any]] = []
    for item in raw_leagues:
        lid = item["leagueId"]
        entry = {
            **item,
            "configuredSlug": configured.get(lid),
            "compatible": None,
            "warnings": [],
        }
        if not no_details and item["game"] == "ffl":
            try:
                detail_payload = fetch_settings(item["seasonId"], lid, swid, espn_s2, game="ffl")
                _, warnings = infer_league_config(detail_payload, slug="probe")
                st = detail_payload.get("settings") or {}
                sc = st.get("scoringSettings") or {}
                sh = st.get("scheduleSettings") or {}
                stat = detail_payload.get("status") or {}
                entry.update(
                    {
                        "name": st.get("name") or entry["name"],
                        "scoringType": sc.get("scoringType"),
                        "teams": len(detail_payload.get("teams") or []),
                        "divisions": len(sh.get("divisions") or []),
                        "playoffTeams": sh.get("playoffTeamCount"),
                        "currentWeek": stat.get("currentMatchupPeriod"),
                        "compatible": not warnings,
                        "warnings": warnings,
                    }
                )
            except Exception as exc:
                entry["detailError"] = _redact_secrets(type(exc).__name__, swid, espn_s2)
        enriched.append(entry)

    if not json_only:
        say(f"[DISCOVER] 发现 {len(enriched)} 个联赛（game={game}）：")
        for e in enriched:
            tag = f"已接入:{e['configuredSlug']}" if e["configuredSlug"] else "未接入"
            compat = (
                "兼容"
                if e.get("compatible") is True
                else ("需定制" if e.get("compatible") is False else "-")
            )
            say(
                f"  - [{e['game'].upper()}] {e['leagueId']} {e['name']} "
                f"(S{e['seasonId']} W{e.get('currentWeek', '?')} | {e.get('teams', e.get('groupSize', '?'))}队 | {tag} | {compat})"
            )
            for w in e.get("warnings") or []:
                say(f"      ! {w}")

    emit_sync({"status": "DISCOVERED", "exitCode": 0, "count": len(enriched), "leagues": enriched})
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="自动发现当前 ESPN 凭据下可见的联盟及赛制兼容性")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument(
        "--game", choices=("ffl", "all"), default="ffl", help="筛选游戏类型（默认 ffl）"
    )
    ap.add_argument("--no-details", action="store_true", help="跳过逐盟 mSettings 兼容性探测")
    ap.add_argument("--json-only", action="store_true", help="仅输出 SYNC_RESULT")
    args = ap.parse_args(argv)
    configure_utf8_stdout()
    return run_discover(args)
