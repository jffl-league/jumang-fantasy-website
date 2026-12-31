"""统一结构化日志、调度漂移统计、脱敏清洗与 `python -m src.cli logs` 查询入口。"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT
from src.common.constants import BJT
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.protocol import redact
from src.espn.checkpoints import CHECKPOINTS, WINDOW_AFTER, WINDOW_BEFORE, find_checkpoint

SECRET_ENV_KEYS = (
    "ESPN_SWID",
    "ESPN_S2",
    "EDGEONE_API_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "NOTIFY_WEBHOOK_URL",
    "JFFL_OPS_TOKEN",
)
SENSITIVE_KEY_TOKENS = (
    "token",
    "cookie",
    "swid",
    "espn_s2",
    "secret",
    "password",
    "authorization",
    "webhook",
)
DEFAULT_JSONL_MAX = 50
DEFAULT_STATUS_MAX = 20


def collect_runtime_secrets() -> tuple[str, ...]:
    """收集当前进程环境变量中的已知敏感值用于日志脱敏。"""
    vals = []
    for k in SECRET_ENV_KEYS:
        v = os.environ.get(k, "").strip()
        if v:
            vals.append(v)
    return tuple(vals)


def sanitize_value(obj: Any, secrets: tuple[str, ...] = ()) -> Any:
    """递归脱敏任意 JSON 结构：掩码已知密钥值并替换敏感字段名对应的值。"""
    if isinstance(obj, str):
        return redact(obj, *secrets)
    if isinstance(obj, list):
        return [sanitize_value(item, secrets) for item in obj]
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            key_s = str(k)
            low = key_s.lower()
            if any(tok in low for tok in SENSITIVE_KEY_TOKENS):
                cleaned[key_s] = "[REDACTED]" if v else ""
            else:
                cleaned[key_s] = sanitize_value(v, secrets)
        return cleaned
    return obj


def _to_bjt(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=BJT)
    return dt.astimezone(BJT)


def compute_schedule_drift(
    started_at_bjt: datetime,
    checkpoint_tag: str | None = None,
    *,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """计算实际启动时刻相对于检查点目标时刻的调度漂移（分钟）。"""
    from src.espn.checkpoints import resolve_checkpoint_schedule

    checkpoints, win_before, win_after, _ = (
        resolve_checkpoint_schedule(config)
        if config is not None
        else (CHECKPOINTS, WINDOW_BEFORE, WINDOW_AFTER, 13)
    )
    now = _to_bjt(started_at_bjt)
    tag = (checkpoint_tag or "").strip().upper()

    if tag in {cp[0] for cp in checkpoints}:
        candidates: list[datetime] = []
        for cp_tag, _label, times in checkpoints:
            if cp_tag != tag:
                continue
            for py_wd, hh, mm in times:
                for shift in (-7, 0, 7):
                    days = (py_wd - now.weekday()) + shift
                    target = (now + timedelta(days=days)).replace(
                        hour=hh, minute=mm, second=0, microsecond=0
                    )
                    candidates.append(target)
        if candidates:
            target = min(candidates, key=lambda t: abs((now - t).total_seconds()))
            in_win = (target - win_before) <= now <= (target + win_after)
            return {
                "checkpoint": tag,
                "targetAt": target.isoformat(timespec="minutes"),
                "scheduleDriftMin": round((now - target).total_seconds() / 60.0, 1),
                "inWindow": in_win,
            }

    matched = find_checkpoint(now, config=config)
    if matched is not None:
        m_tag, _m_label, target = matched
        return {
            "checkpoint": m_tag,
            "targetAt": target.isoformat(timespec="minutes"),
            "scheduleDriftMin": round((now - target).total_seconds() / 60.0, 1),
            "inWindow": True,
        }

    past_targets: list[tuple[datetime, str]] = []
    for cp_tag, _label, times in checkpoints:
        for py_wd, hh, mm in times:
            for shift in (-7, 0):
                days = (py_wd - now.weekday()) + shift
                target = (now + timedelta(days=days)).replace(
                    hour=hh, minute=mm, second=0, microsecond=0
                )
                if target <= now:
                    past_targets.append((target, cp_tag))
    if not past_targets:
        return {
            "checkpoint": None,
            "targetAt": None,
            "scheduleDriftMin": None,
            "inWindow": False,
        }
    target, cp_tag = max(past_targets, key=lambda item: item[0])
    return {
        "checkpoint": cp_tag,
        "targetAt": target.isoformat(timespec="minutes"),
        "scheduleDriftMin": round((now - target).total_seconds() / 60.0, 1),
        "inWindow": False,
    }


def build_log_entry(
    result: dict[str, Any],
    *,
    trigger: str = "",
    run_id: str = "",
    run_url: str = "",
) -> dict[str, Any]:
    """从流水线 SYNC_RESULT 提取结构化、安全脱敏的单条历史日志记录。"""
    steps_raw = result.get("steps") or {}
    compact_steps: dict[str, dict[str, Any]] = {}
    failed_stage: str | None = None
    error_msg: str | None = None

    for name, raw_info in steps_raw.items():
        if not isinstance(raw_info, dict):
            continue
        rc = raw_info.get("exitCode", 0)
        st = str(raw_info.get("status") or ("OK" if rc == 0 else "FAILED"))
        step_entry: dict[str, Any] = {"status": st, "exitCode": rc}
        if raw_info.get("durationSec") is not None:
            step_entry["durationSec"] = raw_info["durationSec"]
        if raw_info.get("week") is not None:
            step_entry["week"] = raw_info["week"]
        if name == "deploy" and raw_info.get("deployUrl"):
            step_entry["deployUrl"] = raw_info["deployUrl"]
        compact_steps[name] = step_entry
        if isinstance(rc, int) and rc != 0 and failed_stage is None:
            failed_stage = name
            raw_err = raw_info.get("detail") or raw_info.get("stderr") or st
            error_msg = str(raw_err).replace("\n", " ").strip()[:240]

    leagues_raw = result.get("leagues")
    if failed_stage is None and isinstance(leagues_raw, dict):
        league_err_parts: list[str] = []
        for slug, raw_league in leagues_raw.items():
            if not isinstance(raw_league, dict):
                continue
            l_rc = raw_league.get("exitCode", 0)
            if not isinstance(l_rc, int) or isinstance(l_rc, bool) or l_rc == 0:
                continue
            l_status = str(raw_league.get("status") or "FAILED")
            l_steps = raw_league.get("steps")
            matched_step_name: str | None = None
            matched_reason = l_status
            if isinstance(l_steps, dict):
                for s_name, s_info in l_steps.items():
                    if not isinstance(s_info, dict):
                        continue
                    s_rc = s_info.get("exitCode", 0)
                    if isinstance(s_rc, int) and not isinstance(s_rc, bool) and s_rc != 0:
                        matched_step_name = str(s_name)
                        raw_reason = (
                            s_info.get("detail")
                            or s_info.get("stderr")
                            or s_info.get("output")
                            or s_info.get("status")
                            or l_status
                        )
                        matched_reason = str(raw_reason).replace("\n", " ").strip()
                        break
            if failed_stage is None:
                failed_stage = (
                    f"{slug}:{matched_step_name}" if matched_step_name else f"{slug}:{l_status}"
                )
            label = matched_step_name or l_status
            league_err_parts.append(f"{slug}({label}: {matched_reason})")
        if league_err_parts:
            error_msg = "; ".join(league_err_parts)[:240]

    if error_msg is None and result.get("detail"):
        error_msg = str(result["detail"]).replace("\n", " ").strip()[:240]

    deploy_url = (steps_raw.get("deploy") or {}).get("deployUrl")
    resolved_cp = result.get("checkpoint") or (steps_raw.get("fetch") or {}).get("checkpoint")
    entry: dict[str, Any] = {
        "runId": run_id or os.environ.get("GITHUB_RUN_ID", ""),
        "trigger": trigger or os.environ.get("GITHUB_EVENT_NAME") or "local",
        "startedAt": result.get("startedAt"),
        "finishedAt": result.get("finishedAt"),
        "durationSec": result.get("durationSec"),
        "status": result.get("status"),
        "exitCode": result.get("exitCode", 0),
        "changed": bool(result.get("changed", False)),
        "deployed": bool(result.get("deployed", False)),
        "checkpoint": resolved_cp,
        "targetAt": result.get("targetAt"),
        "scheduleDriftMin": result.get("scheduleDriftMin"),
        "inWindow": result.get("inWindow"),
        "failedStage": failed_stage,
        "error": error_msg,
        "deployUrl": deploy_url,
        "runUrl": run_url or os.environ.get("RUN_URL", "") or None,
        "steps": compact_steps,
    }
    return sanitize_value(entry, collect_runtime_secrets())


def append_jsonl_history(
    log_path: Path,
    entry: dict[str, Any],
    max_entries: int = DEFAULT_JSONL_MAX,
) -> list[dict[str, Any]]:
    """追加记录到滚动 JSONL 日志文件并仅保留最近 max_entries 条。"""
    records: list[dict[str, Any]] = []
    if log_path.is_file():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
                if isinstance(item, dict):
                    records.append(item)
            except json.JSONDecodeError:
                continue
    records.append(entry)
    if max_entries > 0:
        records = records[-max_entries:]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    atomic_write(log_path, body, validate_json=False)
    return records


def update_sync_status_file(
    status_path: Path,
    entry: dict[str, Any],
    max_entries: int = DEFAULT_STATUS_MAX,
) -> dict[str, Any]:
    """更新面向静态站点的脱敏只读健康状态快照 sync-status.json（按时间倒序）。"""
    secrets = collect_runtime_secrets()
    public_entry = sanitize_value(
        {
            "runId": entry.get("runId"),
            "trigger": entry.get("trigger"),
            "startedAt": entry.get("startedAt"),
            "finishedAt": entry.get("finishedAt"),
            "durationSec": entry.get("durationSec"),
            "status": entry.get("status"),
            "exitCode": entry.get("exitCode", 0),
            "changed": entry.get("changed", False),
            "deployed": entry.get("deployed", False),
            "checkpoint": entry.get("checkpoint"),
            "targetAt": entry.get("targetAt"),
            "scheduleDriftMin": entry.get("scheduleDriftMin"),
            "inWindow": entry.get("inWindow"),
            "failedStage": entry.get("failedStage"),
            "deployUrl": entry.get("deployUrl"),
            "steps": entry.get("steps") or {},
        },
        secrets,
    )

    prev_history: list[dict[str, Any]] = []
    last_success_at: str | None = None
    if status_path.is_file():
        try:
            old = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(old, dict):
                last_success_at = old.get("lastSuccessAt")
                if isinstance(old.get("history"), list):
                    prev_history = [x for x in old["history"] if isinstance(x, dict)]
        except Exception:
            prev_history = []

    if public_entry.get("exitCode") == 0 and public_entry.get("status") not in (
        "SKIP_OUTSIDE_WINDOW",
        "DRY_RUN",
    ):
        last_success_at = public_entry.get("finishedAt") or public_entry.get("startedAt")

    history = [public_entry, *prev_history]
    if max_entries > 0:
        history = history[:max_entries]

    snapshot = {
        "schemaVersion": 1,
        "updatedAt": public_entry.get("finishedAt") or public_entry.get("startedAt"),
        "lastSuccessAt": last_success_at,
        "latest": public_entry,
        "history": history,
    }
    status_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        status_path,
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return snapshot


def load_history(
    root: Path,
    *,
    source: str = "jsonl",
    status_path: Path | None = None,
) -> list[dict[str, Any]]:
    """读取同步日志历史并按时间倒序（最新在前）返回。"""
    if source == "status":
        target_status = status_path or (root / "preview-fusion" / "data" / "sync-status.json")
        if not target_status.is_file():
            return []
        try:
            data = json.loads(target_status.read_text(encoding="utf-8"))
        except Exception:
            return []
        hist = data.get("history") if isinstance(data, dict) else []
        return [x for x in hist if isinstance(x, dict)] if isinstance(hist, list) else []

    log_path = root / "logs" / "sync-history.jsonl"
    if not log_path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
            if isinstance(item, dict):
                records.append(item)
        except json.JSONDecodeError:
            continue
    records.reverse()
    return records


def format_history_table(
    entries: list[dict[str, Any]],
    *,
    tz: Any = None,
    tz_label: str | None = None,
) -> str:
    """将同步历史记录格式化为易读终端表格（默认按当前 shell TZ/系统时区转换）。"""
    if not entries:
        return "暂无同步日志记录。"
    from src.common.time_fmt import format_local_timestamp, resolve_display_tz

    resolved_tz, resolved_label, _ = resolve_display_tz()
    target_tz = tz if tz is not None else resolved_tz
    label = tz_label or resolved_label
    header = f"{f'时间({label})':<22} {'触发':<17} {'点':<4} {'漂移':<8} {'状态':<20} {'耗时':<7} {'详情'}"
    rows = [header, "-" * 94]
    for e in entries:
        ts = format_local_timestamp(e.get("startedAt"), tz=target_tz, include_seconds=True)
        trig = str(e.get("trigger") or "-")[:16]
        cp = str(e.get("checkpoint") or "-")
        drift = e.get("scheduleDriftMin")
        drift_s = f"{drift:+.1f}m" if isinstance(drift, (int, float)) else "-"
        st = str(e.get("status") or "-")[:19]
        dur = e.get("durationSec")
        dur_s = f"{dur}s" if dur is not None else "-"
        detail = (
            e.get("error")
            or e.get("deployUrl")
            or (f"fail={e['failedStage']}" if e.get("failedStage") else "-")
        )
        rows.append(f"{ts:<22} {trig:<17} {cp:<4} {drift_s:<8} {st:<20} {dur_s:<7} {detail}")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="查看本地 JSONL、sync-status.json 或全站网络路由日志")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument(
        "--source",
        choices=("jsonl", "status"),
        default="jsonl",
        help="日志来源（默认 logs/sync-history.jsonl；status 读取 preview-fusion/data/sync-status.json）",
    )
    ap.add_argument("--limit", type=int, default=20, help="最多显示条数（默认 20）")
    ap.add_argument("--failed-only", action="store_true", help="仅显示非零退出码或失败记录")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出日志")
    ap.add_argument(
        "--tz",
        default=None,
        help="展示时区（IANA 名称，如 America/Los_Angeles；默认跟随 TZ 环境变量或系统时区）",
    )
    ap.add_argument(
        "--auto-sync",
        action="store_true",
        help="读取并自动转换 logs/auto-sync.log 中的时间戳",
    )
    ap.add_argument(
        "--file",
        default=None,
        help="配合 --auto-sync 指定日志文件路径（默认 <root>/logs/auto-sync.log）",
    )
    ap.add_argument(
        "--network",
        action="store_true",
        help="查看全站出站网络路由日志（logs/network-route.jsonl，自动迁移旧 espn-network.jsonl）",
    )
    ap.add_argument("--hours", type=float, default=None, help="仅统计最近 N 小时（配合 --network）")
    ap.add_argument("--host", default=None, help="按目标域名过滤（配合 --network）")
    ap.add_argument("--module", default=None, help="按模块前缀过滤（配合 --network）")
    ap.add_argument(
        "--by-hour", action="store_true", help="按展示时区小时输出故障/切隧道分布（配合 --network）"
    )
    ap.add_argument("--raw", action="store_true", help="输出逐条明细（配合 --network）")
    args = ap.parse_args(argv)

    from src.common.time_fmt import localize_log_lines, resolve_display_tz

    configure_utf8_stdout()
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    display_tz, display_tz_label, display_tz_full = resolve_display_tz(args.tz)

    if args.auto_sync:
        log_file = Path(args.file) if args.file else (root / "logs" / "auto-sync.log")
        if not log_file.is_file():
            if args.json:
                print(
                    json.dumps(
                        {"file": str(log_file), "displayTz": display_tz_full, "lines": []},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                print(f"暂无日志文件：{log_file}")
            return 0
        raw_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        if args.limit > 0:
            raw_lines = raw_lines[-args.limit :]
        converted = localize_log_lines(raw_lines, tz=display_tz)
        if args.json:
            print(
                json.dumps(
                    {
                        "file": str(log_file),
                        "displayTz": display_tz_full,
                        "lines": converted,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            for line in converted:
                print(line)
        return 0

    if args.network:
        from src.common.network import (
            format_network_hourly_table,
            format_network_raw_table,
            format_network_summary_table,
            load_network_events,
            summarize_network_events,
        )

        events = load_network_events(
            root,
            hours=args.hours,
            host=args.host,
            module=args.module,
            failed_only=args.failed_only,
        )
        if args.raw:
            shown = events[: args.limit] if args.limit > 0 else events
            if args.json:
                print(json.dumps({"events": shown}, ensure_ascii=False, indent=2))
            else:
                print(format_network_raw_table(shown, tz=display_tz, tz_label=display_tz_label))
            return 0
        summary = summarize_network_events(events, tz=display_tz, tz_label=display_tz_label)
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(format_network_summary_table(summary))
            if args.by_hour:
                print("")
                print(format_network_hourly_table(summary, tz_label=display_tz_label))
        return 0

    entries = load_history(root, source=args.source)
    if args.failed_only:
        entries = [e for e in entries if e.get("exitCode", 0) != 0]
    if args.limit > 0:
        entries = entries[: args.limit]

    if args.json:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
    else:
        print(format_history_table(entries, tz=display_tz, tz_label=display_tz_label))
    return 0
