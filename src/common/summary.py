"""同步流水线结构化诊断摘要与 GitHub Step Summary 渲染。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from src.common.io import atomic_write

STATUS_ICONS: dict[str, str] = {
    "SYNCED": "✅",
    "BUILT": "✅",
    "FETCHED": "✅",
    "DEPLOYED": "✅",
    "PACKED": "✅",
    "OK": "✅",
    "NO_CHANGE": "⏭️",
    "CACHED": "⏭️",
    "SKIP_OUTSIDE_WINDOW": "⏭️",
    "SKIP_NO_GAMES": "⏭️",
    "SKIPPED_NO_CHANGE": "⏭️",
    "DRY_RUN": "🧪",
    "DRY_RUN_OK": "🧪",
    "PARTIAL_FAILED": "⚠️",
    "ATLAS_WARN": "⚠️",
    "LONG_WARN": "⚠️",
    "SKIPPED_DISABLED": "⏭️",
    "SKIPPED_DRY_RUN": "⏭️",
    "SKIPPED_ALL_FAILED": "⏭️",
    "SKIPPED_PACK_FAILED": "⏭️",
    "BOOTSTRAPPED": "✅",
    "BOOTSTRAPPED_PARTIAL": "⚠️",
    "SKIPPED_NO_PBP": "⏭️",
    "SKIPPED_STALE_PBP": "⏭️",
}

STAGE_ORDER = (
    "fetch",
    "init",
    "build",
    "nflverse",
    "pbp",
    "long",
    "manifest",
    "atlas",
    "validate",
    "pack",
    "deploy",
)


def _status_icon(status: str, exit_code: Any = 0) -> str:
    if status in STATUS_ICONS:
        return STATUS_ICONS[status]
    if isinstance(exit_code, int) and exit_code == 0:
        return "✅"
    return "❌"


def _step_detail(step_name: str, info: dict[str, Any]) -> str:
    if info.get("detail"):
        return str(info["detail"])
    if info.get("stderr"):
        return str(info["stderr"]).splitlines()[-1][:160]
    if step_name == "fetch":
        cp = info.get("checkpoint")
        wk = info.get("week")
        rel = (info.get("release") or {}).get("released")
        parts = []
        if cp:
            parts.append(f"CP={cp}")
        if wk:
            parts.append(f"W{wk}")
        if rel is not None:
            parts.append(f"放行 {len(rel)} 场")
        if info.get("nextAt"):
            parts.append(f"下次={info['nextAt']}")
        return " · ".join(parts) or "-"
    if step_name == "build":
        diff = info.get("diffCount")
        wk = info.get("week")
        parts = [f"W{wk}"] if wk else []
        if diff is not None:
            parts.append(f"diff={diff}")
        return " · ".join(parts) or "-"
    if step_name == "nflverse":
        tables = info.get("tables")
        dl = info.get("downloaded")
        cached = info.get("cached")
        parts = [str(tables)] if tables else []
        if isinstance(dl, list):
            parts.append(f"下载 {len(dl)}")
        if isinstance(cached, list):
            parts.append(f"缓存 {len(cached)}")
        return " · ".join(parts) or "-"
    if step_name == "pbp":
        rows = info.get("pbpRows")
        games = info.get("nflGames")
        if rows is not None:
            return f"rows={rows} · games={games}"
        return "-"
    if step_name == "long":
        return str(info.get("output") or "-")[:160]
    if step_name == "manifest":
        return str(info.get("detail") or f"{info.get('count', 0)} leagues")
    if step_name == "atlas":
        parts = []
        total = info.get("totalPlayers")
        if total is not None:
            parts.append(f"{total}人")
        wks = info.get("weeksReg")
        if isinstance(wks, list) and wks:
            parts.append(f"W{wks[0]}–W{wks[-1]}")
        degraded = info.get("degradedFeatures")
        if isinstance(degraded, list) and degraded:
            parts.append(f"降级:{len(degraded)}项")
        return " · ".join(parts) or "-"
    if step_name == "pack":
        return str(info.get("out") or "-")
    if step_name == "deploy":
        proj = info.get("project")
        env = info.get("environment")
        entries = info.get("entries")
        deploy_url = info.get("deployUrl")
        parts = [str(x) for x in (proj, env) if x]
        if entries is not None:
            parts.append(f"{entries} files")
        summary_str = " / ".join(parts) or "-"
        return f"{summary_str} · {deploy_url}" if deploy_url else summary_str
    return "-"


def render_step_summary_markdown(
    result: dict[str, Any],
    *,
    event_name: str = "",
    run_url: str = "",
) -> str:
    """将 SYNC_RESULT 渲染为直观的 Markdown 诊断面板（适用于 $GITHUB_STEP_SUMMARY）。"""
    status = str(result.get("status") or "UNKNOWN")
    exit_code = result.get("exitCode", 0)
    icon = _status_icon(status, exit_code)

    lines = [f"## {icon} JFFL Sync 诊断报告 — `{status}`", ""]
    meta_parts = [f"exitCode=`{exit_code}`"]
    if event_name:
        meta_parts.append(f"触发=`{event_name}`")
    if result.get("startedAt"):
        meta_parts.append(f"开始=`{result['startedAt']}`")
    if result.get("finishedAt"):
        meta_parts.append(f"结束=`{result['finishedAt']}`")
    if result.get("durationSec") is not None:
        meta_parts.append(f"总耗时=`{result['durationSec']}s`")
    drift = result.get("scheduleDriftMin")
    if isinstance(drift, (int, float)):
        drift_flag = "⚠️ " if abs(drift) > 30 else ""
        meta_parts.append(f"{drift_flag}调度漂移=`{drift:+.1f}m`")
    if "changed" in result:
        meta_parts.append(f"数据变更=`{result['changed']}`")
    lines.append(" · ".join(meta_parts))
    if run_url:
        lines.append(f"\n运行详情: {run_url}")
    lines.append("")

    leagues: dict[str, Any] | None = (
        result.get("leagues") if isinstance(result.get("leagues"), dict) else None
    )
    if leagues:
        lines.extend(
            [
                "| 联盟 | 状态 | 变更 | 退出码 | 耗时 | 摘要 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for slug, l_raw in leagues.items():
            info_l = l_raw if isinstance(l_raw, dict) else {}
            l_st = str(info_l.get("status") or "UNKNOWN")
            l_rc = info_l.get("exitCode", 0)
            l_chg = "是" if info_l.get("changed") else "否"
            l_dur = info_l.get("durationSec")
            l_dur_s = f"{l_dur}s" if l_dur is not None else "-"
            raw_l_steps = info_l.get("steps")
            l_steps: dict[str, Any] = raw_l_steps if isinstance(raw_l_steps, dict) else {}
            l_note = "-"
            for s_name in reversed([s for s in STAGE_ORDER if s in l_steps]):
                s_info = l_steps.get(s_name) or {}
                if s_info.get("exitCode", 0) != 0 or s_name in ("build", "fetch", "long"):
                    d = _step_detail(s_name, s_info)
                    if d and d != "-":
                        l_note = f"{s_name}: {d}"
                        break
            l_note_clean = l_note.replace("|", "\\|").replace("\n", " ")[:160]
            l_icon = _status_icon(l_st, l_rc)
            lines.append(
                f"| `{slug}` | {l_icon} `{l_st}` | {l_chg} | `{l_rc}` | `{l_dur_s}` | {l_note_clean} |"
            )
        lines.append("")

    steps: dict[str, Any] = result.get("steps") or {}
    if steps:
        lines.extend(
            [
                "| 阶段 | 状态 | 退出码 | 耗时 | 摘要 / 报错 |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        ordered = [s for s in STAGE_ORDER if s in steps] + [
            s for s in steps if s not in STAGE_ORDER
        ]
        failed_notes: list[str] = []
        for name in ordered:
            info = steps.get(name) or {}
            st = str(info.get("status") or ("OK" if info.get("exitCode", 0) == 0 else "FAILED"))
            rc = info.get("exitCode", 0)
            dur = info.get("durationSec")
            dur_s = f"{dur}s" if dur is not None else "-"
            st_icon = _status_icon(st, rc)
            detail = _step_detail(name, info).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{name}` | {st_icon} `{st}` | `{rc}` | `{dur_s}` | {detail} |")
            if isinstance(rc, int) and rc != 0:
                failed_notes.append(f"- **`{name}`** (`{st}`, rc={rc}): {detail}")

        if failed_notes:
            lines.extend(["", "### 失败排查重点", *failed_notes])

    return "\n".join(lines).rstrip() + "\n"


def write_summary_outputs(
    result: dict[str, Any],
    *,
    summary_json_path: Path | None = None,
    step_summary_path: Path | None = None,
    event_name: str = "",
    run_url: str = "",
) -> None:
    """将全流程诊断 JSON 与 Markdown 面板分别写入指定文件与 $GITHUB_STEP_SUMMARY。"""
    if summary_json_path is not None:
        summary_json_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(
            summary_json_path,
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            validate_json=True,
        )

    target_md = step_summary_path
    if target_md is None:
        env_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
        if env_path:
            target_md = Path(env_path)
    if target_md is not None:
        target_md.parent.mkdir(parents=True, exist_ok=True)
        md = render_step_summary_markdown(result, event_name=event_name, run_url=run_url)
        with target_md.open("a", encoding="utf-8", newline="\n") as f:
            f.write(md + "\n")
