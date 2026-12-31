"""ESPN 定时抓取器 CLI 主流程。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.config import (
    REPO_ROOT,
    load_dotenv_if_present,
    load_league_config,
    resolve_league_context,
)
from src.common.constants import BJT
from src.common.http_tunnel import (
    resolve_direct_timeout as _resolve_shared_direct_timeout,
)
from src.common.http_tunnel import (
    resolve_host_policy,
    resolve_tunnel_proxy,
)
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.network import (
    detect_effective_route,
    network_log_context,
    record_network_event,
)
from src.common.protocol import emit_sync, redact, say
from src.espn.archive import archive_payload
from src.espn.checkpoints import (
    find_checkpoint,
    latest_past_checkpoint,
    next_checkpoint,
    resolve_checkpoint_schedule,
    resolve_week,
)
from src.espn.client import (
    fetch_league_payload,
    fetch_nfl_injuries,
    fetch_scoreboard,
)
from src.espn.credentials import (
    check_credentials,
    cookie_problem,
    read_cookies,
)
from src.league.reconcile import assess_matchups, load_byes, release_summary

DEFAULT_LEAGUE_ID = int(load_league_config().get("defaultLeagueId", 1669256142))
RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({500, 502, 503, 504})
DEFAULT_MAX_ATTEMPTS = 4
_retry_sleep = time.sleep


def _resolve_max_attempts() -> int:
    raw = os.environ.get("JFFL_ESPN_MAX_ATTEMPTS")
    if raw is None or not raw.strip():
        return DEFAULT_MAX_ATTEMPTS
    try:
        return max(1, int(raw.strip()))
    except ValueError:
        return DEFAULT_MAX_ATTEMPTS


def _resolve_fallback_proxy() -> str | None:
    return resolve_tunnel_proxy()


def _resolve_direct_timeout() -> float:
    return _resolve_shared_direct_timeout()


def _record_espn_network_log(
    root: Path,
    *,
    now_utc: datetime,
    league: str,
    season: int,
    week: int,
    checkpoint: str,
    outcome: str,
    configured_mode: str,
    final_route: str | None,
    used_fallback_proxy: bool,
    direct_failed: bool,
    attempts: list[dict[str, Any]],
    payload_bytes: int | None = None,
    extra_secrets: tuple[str, ...] = (),
) -> None:
    """将单次 ESPN 联赛抓取路由与耗时脱敏追加到统一 logs/network-route.jsonl（非阻断）。"""
    dur_sum = round(
        sum(
            float(a["durationSec"])
            for a in attempts
            if isinstance(a.get("durationSec"), (int, float))
            and not isinstance(a.get("durationSec"), bool)
        ),
        2,
    )
    last_http_status: int | None = None
    last_error: str | None = None
    for a in reversed(attempts):
        if last_http_status is None and isinstance(a.get("httpStatus"), int):
            last_http_status = a["httpStatus"]
        if last_error is None and a.get("error"):
            last_error = str(a["error"])
    league_url = (
        "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
        f"seasons/{season}/segments/0/leagues/{league}"
    )
    record_network_event(
        root,
        module="espn.league",
        url=league_url,
        method="GET",
        purpose=league,
        configured_mode=configured_mode,
        final_route=final_route or "unknown",
        outcome=outcome,
        duration_sec=dur_sum,
        switched_to_tunnel=used_fallback_proxy,
        direct_failed=direct_failed,
        bytes_count=payload_bytes,
        http_status=last_http_status,
        attempts=attempts,
        error=last_error,
        extra_fields={
            "league": league,
            "season": season,
            "week": week,
            "checkpoint": checkpoint,
        },
        extra_secrets=extra_secrets,
        now_utc=now_utc,
    )


def _retry_backoff_sec(attempt_index: int) -> float:
    """1-based 重试次数退避：第 1 次失败等 2s，第 2 次 4s，第 3 次 6s，上限 8s。"""
    return min(8.0, 2.0 * (attempt_index + 1))


def _emit_fetch_stderr(msg: str, *, json_only: bool) -> None:
    if not json_only:
        ts = datetime.now(BJT).strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {msg}\n")
        sys.stderr.flush()


def _load_shared_public(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_shared_public(path: Path | None, data: dict[str, Any]) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    except OSError:
        pass


def assess_release(
    root: Path,
    week: int,
    data: dict,
    baseline: dict,
    *,
    data_dir: Path | None = None,
) -> dict:
    """复用转换器的判定逻辑，给出本次抓取的逐场放行结论（失败不影响抓取结果）。"""
    try:
        verdicts = assess_matchups(data, baseline, week, load_byes(root, week, data_dir=data_dir))
        summary = release_summary(verdicts)
        summary["detail"] = [
            {"id": v["id"], "state": v["state"], "reasons": v["reasons"]} for v in verdicts
        ]
        return summary
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def fail(code: int, status: str, detail: str, json_only: bool, secrets=(), **extra) -> int:
    msg = status + ": " + redact(detail, *secrets)
    if not json_only:
        say("[SYNC] " + msg)
    payload = {"status": status, "detail": redact(detail, *secrets), "exitCode": code}
    payload.update(extra)
    emit_sync(payload)
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ESPN Fantasy 定时抓取器")
    ap.add_argument("--root", help="项目根目录（默认脚本所在目录）")
    ap.add_argument("--league", help="联盟配置 slug（默认按 config/league.json 解析）")
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--league-id", type=int)
    ap.add_argument(
        "--checkpoint",
        choices=("A", "B", "C", "D", "E", "F"),
        default=None,
        help="显式指定检查点 A–F（跳过窗口判断并锁定对应周次规则）",
    )
    ap.add_argument("--force", action="store_true", help="跳过检查点窗口判断")
    ap.add_argument(
        "--ignore-window",
        action="store_true",
        help="跳过检查点窗口判断（等同 --force）",
    )
    ap.add_argument(
        "--allow-delayed",
        action="store_true",
        help="超窗时自动回溯到最近已过的检查点继续抓取（供云端延迟 schedule 使用）",
    )
    ap.add_argument("--dry-run", action="store_true", help="只判断窗口与查公开赛程")
    ap.add_argument(
        "--check-credentials",
        action="store_true",
        help="只体检凭据状态（已读取/缺失/失效），不写数据、不输出 Cookie 值",
    )
    ap.add_argument(
        "--shared-public-file",
        help="可选：多盟单轮同步共享的公开赛程/伤病 JSON 缓存路径",
    )
    ap.add_argument("--json-only", action="store_true", help="只输出 SYNC_RESULT 一行")
    args = ap.parse_args(argv)

    configure_utf8_stdout()

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    load_dotenv_if_present(root)
    with network_log_context(root):
        return _run_main_inner(args, root)


def _run_main_inner(args: argparse.Namespace, root: Path) -> int:
    try:
        ctx = resolve_league_context(root, args.league)
    except ValueError as e:
        return fail(2, "INVALID_CONFIG", str(e), args.json_only)

    cfg = ctx.config
    expected_teams = int(cfg.get("expectedTeams", 16))
    expected_scoring_min = int(cfg.get("expectedScoringItemsMin", 10))
    keep_archives = int(cfg.get("keepArchives", 24))

    league_file = ctx.data_dir / "league.json"
    baseline = {}
    if league_file.exists():
        try:
            baseline = json.loads(league_file.read_text(encoding="utf-8"))
        except Exception as e:
            return fail(8, "IO_ERROR", "league.json 解析失败：%s" % e, args.json_only)

    season = args.season or baseline.get("season") or int(cfg.get("defaultSeason", 2026))
    week = args.week or baseline.get("week") or int(cfg.get("defaultWeek", 13))
    league_id = (
        args.league_id or baseline.get("leagueId") or int(cfg.get("defaultLeagueId", 1669256142))
    )

    if args.check_credentials:
        return check_credentials(
            season,
            league_id,
            args.json_only,
            expected_teams=expected_teams,
            expected_scoring_items_min=expected_scoring_min,
            env_prefix=ctx.credential_env_prefix,
        )

    now_bjt = datetime.now(BJT)
    now_utc = now_bjt.astimezone(UTC)

    delayed_fallback = False
    if args.checkpoint:
        cp_labels = {tag: label for tag, label, _ in resolve_checkpoint_schedule(cfg)[0]}
        checkpoint = (args.checkpoint, cp_labels.get(args.checkpoint, "显式指定"), now_bjt)
    else:
        checkpoint = find_checkpoint(now_bjt, config=cfg)
        if checkpoint is None and args.allow_delayed:
            checkpoint = latest_past_checkpoint(now_bjt, config=cfg)
            delayed_fallback = checkpoint is not None
        if checkpoint is None and not (args.force or args.ignore_window):
            nxt = next_checkpoint(now_bjt, config=cfg)
            if not args.json_only:
                say(
                    "[SYNC] 当前 %s 不在任何检查点窗口内，跳过且不请求 ESPN。"
                    % now_bjt.strftime("%Y-%m-%d %H:%M %a")
                )
                if nxt:
                    say(
                        "[SYNC] 下一次检查点：%s %s（%s）"
                        % (nxt[0], nxt[1], nxt[2].strftime("%Y-%m-%d %H:%M"))
                    )
            emit_sync(
                {
                    "status": "SKIP_OUTSIDE_WINDOW",
                    "exitCode": 0,
                    "league": ctx.slug,
                    "season": season,
                    "week": week,
                    "nowBjt": now_bjt.isoformat(timespec="seconds"),
                    "nextCheckpoint": (nxt[0] if nxt else None),
                    "nextAt": (nxt[2].isoformat(timespec="minutes") if nxt else None),
                }
            )
            return 0

    cp_tag = checkpoint[0] if checkpoint else "MANUAL"
    cp_label = checkpoint[1] if checkpoint else "手动触发"
    cp_at = checkpoint[2] if checkpoint else now_bjt
    if delayed_fallback and not args.json_only:
        say(
            "[SYNC] 当前超出检查点窗口，启用 --allow-delayed 回溯至最近检查点 %s（%s %s）"
            % (cp_tag, cp_label, cp_at.strftime("%m-%d %H:%M"))
        )

    auto_week = (not baseline) and (args.week is None)
    week = resolve_week(baseline, cp_tag, args.week, config=cfg)
    if not args.json_only:
        week_label = "自动探测" if (auto_week and not args.dry_run) else f"W{week}"
        say(
            "[SYNC] [%s] 检查点 %s（%s）%s  现在 %s  目标 %s"
            % (
                ctx.slug,
                cp_tag,
                cp_label,
                cp_at.strftime("%m-%d %H:%M"),
                now_bjt.strftime("%m-%d %H:%M"),
                week_label,
            )
        )

    shared_public_path = (
        Path(args.shared_public_file).resolve() if args.shared_public_file else None
    )
    shared_pub = _load_shared_public(shared_public_path)
    board_total, board_pending, board_error = None, [], None

    def _query_scoreboard(target_week: int) -> None:
        nonlocal board_total, board_pending, board_error
        cached_board = shared_pub.get("scoreboard")
        if (
            isinstance(cached_board, dict)
            and cached_board.get("season") == season
            and cached_board.get("week") == target_week
        ):
            board_total = cached_board.get("total")
            board_pending = list(cached_board.get("pending") or [])
            board_error = cached_board.get("error")
        else:
            for _attempt in range(2):
                try:
                    board_total, board_pending = fetch_scoreboard(season, target_week)
                    board_error = None
                    break
                except Exception as e:
                    board_error = type(e).__name__ + ": " + str(e)
            if shared_public_path is not None and board_error is None:
                shared_pub["scoreboard"] = {
                    "season": season,
                    "week": target_week,
                    "total": board_total,
                    "pending": board_pending,
                    "error": None,
                }
                _save_shared_public(shared_public_path, shared_pub)
        if not args.json_only:
            if board_error is None and board_total is not None:
                say(
                    "[SYNC] ESPN 公开赛程：%d/%d 场 final"
                    % (board_total - len(board_pending), board_total)
                )
                for g in board_pending:
                    say("[SYNC]   未完赛：" + g)
            else:
                say("[SYNC] 公开赛程查询失败（不阻断抓取）：" + (board_error or "未知错误"))

    if args.dry_run or not auto_week:
        _query_scoreboard(week)

    if args.dry_run:
        if not args.json_only:
            say("[SYNC] DRY_RUN：已跳过 Cookie 抓取与归档。")
        emit_sync(
            {
                "status": "DRY_RUN_OK",
                "exitCode": 0,
                "league": ctx.slug,
                "checkpoint": cp_tag,
                "delayed": delayed_fallback,
                "season": season,
                "week": week,
                "scoreboardTotal": board_total,
                "scoreboardPending": board_pending,
                "scoreboardError": board_error,
            }
        )
        return 0

    swid, espn_s2 = read_cookies(ctx.credential_env_prefix)
    if not swid or not espn_s2:
        return fail(
            3,
            "COOKIE_MISSING",
            "缺少 ESPN_SWID / ESPN_S2；请在运行环境变量或项目根目录 .env 中设置，不要写入脚本或对话。",
            args.json_only,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )
    problem = cookie_problem(swid, espn_s2)
    if problem:
        return fail(
            3,
            "COOKIE_INVALID",
            problem,
            args.json_only,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )

    shared_injuries: dict[int, str] | None = None
    cached_inj = shared_pub.get("injuries")
    if isinstance(cached_inj, dict):
        parsed_inj: dict[int, str] = {}
        for k, v in cached_inj.items():
            try:
                parsed_inj[int(k)] = str(v)
            except (TypeError, ValueError):
                continue
        shared_injuries = parsed_inj
    else:
        try:
            shared_injuries = fetch_nfl_injuries()
            if shared_public_path is not None:
                shared_pub["injuries"] = {str(k): v for k, v in shared_injuries.items()}
                _save_shared_public(shared_public_path, shared_pub)
        except Exception:
            shared_injuries = None

    if not args.json_only:
        say("[SYNC] 正在请求 ESPN 联赛数据...")
    week_param = None if auto_week else week
    raw = b""
    max_attempts = _resolve_max_attempts()
    fallback_proxy = _resolve_fallback_proxy()
    direct_timeout = _resolve_direct_timeout()
    league_api_url = (
        "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
        f"seasons/{season}/segments/0/leagues/{league_id}"
    )
    env_configured_mode, env_route = detect_effective_route(league_api_url)
    host_policy = resolve_host_policy(league_api_url) if fallback_proxy else "direct"
    configured_mode = (
        ("fallback_proxy" if host_policy == "direct_first" else host_policy)
        if fallback_proxy
        else env_configured_mode
    )
    secret_values: tuple[str, ...] = (swid, espn_s2) + ((fallback_proxy,) if fallback_proxy else ())
    attempts_log: list[dict[str, Any]] = []
    final_route: str | None = None
    final_emit_route: str | None = None
    used_fallback_proxy = False
    direct_failed = False

    def _log_network(outcome: str, *, payload_bytes: int | None = None) -> None:
        _record_espn_network_log(
            root,
            now_utc=now_utc,
            league=ctx.slug,
            season=season,
            week=week,
            checkpoint=cp_tag,
            outcome=outcome,
            configured_mode=configured_mode,
            final_route=final_route,
            used_fallback_proxy=used_fallback_proxy,
            direct_failed=direct_failed,
            attempts=attempts_log,
            payload_bytes=payload_bytes,
            extra_secrets=secret_values,
        )

    prev_json_only_env = os.environ.get("JFFL_JSON_ONLY")
    if args.json_only:
        os.environ["JFFL_JSON_ONLY"] = "1"
    try:
        for attempt in range(max_attempts):
            if fallback_proxy:
                if host_policy == "direct_only":
                    use_fallback_this_try = False
                elif host_policy == "tunnel_first":
                    use_fallback_this_try = attempt == 0
                else:
                    use_fallback_this_try = attempt >= 1
                route = "tunnel" if use_fallback_this_try else "direct"
                emit_route = "fallback_proxy" if use_fallback_this_try else "direct"
                route_label = "备用代理" if use_fallback_this_try else "直连"
            else:
                use_fallback_this_try = False
                route = env_route
                emit_route = env_route
                route_label = "环境代理" if env_route == "env_proxy" else "直连"
            _emit_fetch_stderr(
                f"[PROGRESS] [{ctx.slug}] 正在请求 ESPN 联赛数据"
                f"（第 {attempt + 1}/{max_attempts} 次尝试，路由：{route_label}）...",
                json_only=args.json_only,
            )
            t_attempt = time.monotonic()
            attempt_tag = f"try {attempt + 1}/{max_attempts}"
            try:
                if fallback_proxy:
                    if use_fallback_this_try:
                        raw = fetch_league_payload(
                            season,
                            week_param,
                            league_id,
                            swid,
                            espn_s2,
                            shared_injuries=shared_injuries,
                            proxy=fallback_proxy,
                            route_label=route,
                            attempt_label=attempt_tag,
                        )
                    else:
                        raw = fetch_league_payload(
                            season,
                            week_param,
                            league_id,
                            swid,
                            espn_s2,
                            shared_injuries=shared_injuries,
                            disable_env_proxy=True,
                            total_timeout_override=direct_timeout if attempt == 0 else None,
                            route_label=route,
                            attempt_label=attempt_tag,
                        )
                else:
                    raw = fetch_league_payload(
                        season,
                        week_param,
                        league_id,
                        swid,
                        espn_s2,
                        shared_injuries=shared_injuries,
                        route_label=route,
                        attempt_label=attempt_tag,
                    )
                dur = round(time.monotonic() - t_attempt, 2)
                attempts_log.append(
                    {
                        "attempt": attempt + 1,
                        "route": route,
                        "ok": True,
                        "durationSec": dur,
                        "bytes": len(raw),
                    }
                )
                final_route = route
                final_emit_route = emit_route
                if use_fallback_this_try:
                    used_fallback_proxy = True
                    first_err = attempts_log[0].get("error", "") if attempts_log else ""
                    first_dur = attempts_log[0].get("durationSec", 0) if attempts_log else 0
                    _emit_fetch_stderr(
                        f"[FALLBACK] [{ctx.slug}] 备用代理重试成功（{dur:.2f}s，"
                        f"首轮直连失败耗时 {first_dur}s：{redact(str(first_err), *secret_values)}）",
                        json_only=args.json_only,
                    )
                    if not args.json_only:
                        say(
                            "[SYNC] 已通过备用代理成功拉取 ESPN 数据（耗时 %.2fs，首轮直连失败耗时 %ss）"
                            % (dur, first_dur)
                        )
                break
            except urllib.error.HTTPError as e:
                dur = round(time.monotonic() - t_attempt, 2)
                err_text = redact(f"HTTPError: HTTP {e.code} {e.reason}", *secret_values)
                attempts_log.append(
                    {
                        "attempt": attempt + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "httpStatus": e.code,
                        "error": err_text,
                    }
                )
                if route == "direct":
                    direct_failed = True
                if e.code in RETRYABLE_HTTP_STATUSES and attempt + 1 < max_attempts:
                    wait = _retry_backoff_sec(attempt)
                    switch_hint = (
                        "切换至 JFFL_ESPN_FALLBACK_PROXY 备用代理"
                        if fallback_proxy
                        else "建立新连接"
                    )
                    _emit_fetch_stderr(
                        f"[RETRY] [{ctx.slug}] ESPN 临时错误（路由：{route_label}，HTTP {e.code}，"
                        f"耗时 {dur:.2f}s），{wait:.0f}s 后第 {attempt + 2}/{max_attempts} 次重试"
                        f"（{switch_hint}）...",
                        json_only=args.json_only,
                    )
                    if not args.json_only:
                        say(
                            "[SYNC] 联赛数据请求返回 HTTP %d，%.0fs 后第 %d/%d 次重试（%s）..."
                            % (e.code, wait, attempt + 2, max_attempts, switch_hint)
                        )
                    _retry_sleep(wait)
                    continue
                raise
            except Exception as e:
                dur = round(time.monotonic() - t_attempt, 2)
                err_text = redact(f"{type(e).__name__}: {e}", *secret_values)
                attempts_log.append(
                    {
                        "attempt": attempt + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "error": err_text,
                    }
                )
                if route == "direct":
                    direct_failed = True
                if attempt + 1 < max_attempts:
                    wait = _retry_backoff_sec(attempt)
                    switch_hint = (
                        "切换至 JFFL_ESPN_FALLBACK_PROXY 备用代理"
                        if fallback_proxy
                        else "建立新连接"
                    )
                    _emit_fetch_stderr(
                        f"[RETRY] [{ctx.slug}] ESPN 请求超时/中断（路由：{route_label}，"
                        f"{err_text}，耗时 {dur:.2f}s），{wait:.0f}s 后第 "
                        f"{attempt + 2}/{max_attempts} 次重试（{switch_hint}）...",
                        json_only=args.json_only,
                    )
                    if not args.json_only:
                        say(
                            "[SYNC] 联赛数据请求中断（%s），%.0fs 后第 %d/%d 次重试（%s）..."
                            % (type(e).__name__, wait, attempt + 2, max_attempts, switch_hint)
                        )
                    _retry_sleep(wait)
                    continue
                raise
    except urllib.error.HTTPError as e:
        if e.code == 429:
            _log_network("RATE_LIMITED")
            return fail(
                9,
                "RATE_LIMITED",
                "HTTP 429：触发 ESPN 限流，已立即停止重试并建议冷却。",
                args.json_only,
                secrets=secret_values,
                checkpoint=cp_tag,
                season=season,
                week=week,
            )
        if e.code in (401, 403):
            _log_network("AUTH_FAILED")
            return fail(
                4,
                "AUTH_FAILED",
                "HTTP %d：Cookie 无效或已过期，请重新登录 ESPN Fantasy 后更新环境变量。" % e.code,
                args.json_only,
                secrets=secret_values,
                checkpoint=cp_tag,
                season=season,
                week=week,
            )
        if e.code == 404:
            _log_network("NOT_FOUND")
            return fail(
                5,
                "NOT_FOUND",
                "HTTP 404：leagueId=%s 或端点地址有误（不是 Cookie 问题）。" % league_id,
                args.json_only,
                secrets=secret_values,
                checkpoint=cp_tag,
                season=season,
                week=week,
            )
        _log_network("NETWORK_ERROR")
        return fail(
            6,
            "NETWORK_ERROR",
            "HTTP %d：%s" % (e.code, e.reason),
            args.json_only,
            secrets=secret_values,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )
    except Exception as e:
        _log_network("NETWORK_ERROR")
        return fail(
            6,
            "NETWORK_ERROR",
            "%s: %s" % (type(e).__name__, e),
            args.json_only,
            secrets=secret_values,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )
    finally:
        if args.json_only:
            if prev_json_only_env is None:
                os.environ.pop("JFFL_JSON_ONLY", None)
            else:
                os.environ["JFFL_JSON_ONLY"] = prev_json_only_env

    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        _log_network("INVALID_PAYLOAD", payload_bytes=len(raw))
        return fail(
            7,
            "INVALID_PAYLOAD",
            "响应不是合法 JSON：%s" % e,
            args.json_only,
            secrets=secret_values,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )

    items = ((data.get("settings") or {}).get("scoringSettings") or {}).get("scoringItems") or []
    teams = data.get("teams") or []
    if len(items) < expected_scoring_min or len(teams) < expected_teams:
        _log_network("INVALID_PAYLOAD", payload_bytes=len(raw))
        return fail(
            7,
            "INVALID_PAYLOAD",
            "结构不符：scoringItems=%d、teams=%d（预期 ≥%d 与 %d）"
            % (len(items), len(teams), expected_scoring_min, expected_teams),
            args.json_only,
            secrets=secret_values,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )

    _log_network("FETCHED", payload_bytes=len(raw))

    if auto_week:
        detected = (data.get("status") or {}).get("currentMatchupPeriod") or data.get(
            "scoringPeriodId"
        )
        if isinstance(detected, int) and not isinstance(detected, bool) and detected > 0:
            week = detected
            if not args.json_only:
                say("[SYNC] [%s] 冷启动自动探测当前周次：W%d" % (ctx.slug, week))
        _query_scoreboard(week)

    try:
        path, digest = archive_payload(
            root,
            season,
            week,
            raw,
            now_utc,
            keep_archives=keep_archives,
            raw_dir=ctx.raw_dir,
        )
    except Exception as e:
        return fail(
            8,
            "IO_ERROR",
            "归档失败：%s" % e,
            args.json_only,
            checkpoint=cp_tag,
            season=season,
            week=week,
        )

    rel = path.relative_to(root).as_posix()
    if not args.json_only:
        say("[SYNC] payload %.1f KB  sha256=%s" % (len(raw) / 1024, digest[:16]))
        say("[SYNC] 已归档 " + rel)

    release = assess_release(root, week, data, baseline, data_dir=ctx.data_dir)
    if not args.json_only and "error" not in release:
        say(
            "[SYNC] 放行体检：可写 %s；部分 %s；暂不写 %s；数据不一致 %s"
            % (
                release.get("released"),
                release.get("partial"),
                release.get("kept"),
                release.get("held"),
            )
        )
        for item in release.get("detail") or []:
            if item["state"] in ("partial", "keep", "hold"):
                say(
                    "[SYNC]   matchup %s → %s（%s）"
                    % (item["id"], item["state"], "；".join(item["reasons"]))
                )

    emit_sync(
        {
            "status": "FETCHED",
            "exitCode": 0,
            "league": ctx.slug,
            "checkpoint": cp_tag,
            "checkpointLabel": cp_label,
            "checkpointAt": cp_at.isoformat(timespec="minutes"),
            "delayed": delayed_fallback,
            "season": season,
            "week": week,
            "leagueId": league_id,
            "scoreboardTotal": board_total,
            "scoreboardFinal": (None if board_total is None else board_total - len(board_pending)),
            "scoreboardPending": board_pending,
            "scoreboardError": board_error,
            "payloadBytes": len(raw),
            "payloadSha256": digest,
            "fetchRoute": final_emit_route or final_route,
            "usedFallbackProxy": used_fallback_proxy,
            "fetchAttempts": len(attempts_log),
            "archivedTo": rel,
            "release": release,
            "fetchedAt": now_utc.isoformat(timespec="seconds"),
        }
    )
    return 0
