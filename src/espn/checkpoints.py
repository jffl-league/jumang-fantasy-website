"""ESPN 检查点时间窗口与周次推进状态机。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from src.common.config import load_league_config

_DEFAULT_CHECKPOINTS: list[tuple[str, str, list[tuple[int, int, int]]]] = [
    ("A", "开新周", [(3, 18, 0)]),
    ("B", "周四夜赛", [(4, 11, 55), (4, 12, 55)]),
    ("C", "周日下午场", [(0, 8, 45), (0, 9, 45)]),
    ("D", "周日夜赛", [(0, 12, 30), (0, 13, 30)]),
    ("E", "周一夜赛", [(1, 12, 30), (1, 13, 30)]),
    ("F", "全周收官", [(1, 20, 0)]),
]


def resolve_checkpoint_schedule(
    config: dict[str, Any] | None = None,
) -> tuple[list[tuple[str, str, list[tuple[int, int, int]]]], timedelta, timedelta, int]:
    """从运行期配置解析检查点时间表、前后窗口容差与默认周次。"""
    cfg = config if isinstance(config, dict) else load_league_config()
    raw_cps = cfg.get("checkpoints")
    checkpoints = (
        [
            (
                str(item["tag"]),
                str(item["label"]),
                [(int(t[0]), int(t[1]), int(t[2])) for t in item["times"]],
            )
            for item in raw_cps
        ]
        if raw_cps
        else list(_DEFAULT_CHECKPOINTS)
    )
    before = timedelta(minutes=int(cfg.get("checkpointWindowBeforeMinutes", 15)))
    after = timedelta(minutes=int(cfg.get("checkpointWindowAfterMinutes", 180)))
    default_week = int(cfg.get("defaultWeek", 13))
    return checkpoints, before, after, default_week


# 保留模块级常量以兼容既有调用与单测，但主流程优先通过 resolve_checkpoint_schedule(cfg) 动态获取。
CHECKPOINTS, WINDOW_BEFORE, WINDOW_AFTER, _DEFAULT_WEEK = resolve_checkpoint_schedule()


def find_checkpoint(
    now_local: datetime,
    *,
    config: dict[str, Any] | None = None,
):
    """返回 (标签, 内容, 目标时间) 或 None。

    以「本周 / 上周 / 下周」三个偏移各检查一次，保证跨周也能命中。
    """
    checkpoints, win_before, win_after, _ = (
        resolve_checkpoint_schedule(config)
        if config is not None
        else (CHECKPOINTS, WINDOW_BEFORE, WINDOW_AFTER, _DEFAULT_WEEK)
    )
    best = None
    for tag, label, times in checkpoints:
        for weekday, hh, mm in times:
            for shift in (-7, 0, 7):
                days = (weekday - now_local.weekday()) + shift
                target = (now_local + timedelta(days=days)).replace(
                    hour=hh, minute=mm, second=0, microsecond=0
                )
                if target - win_before <= now_local <= target + win_after:
                    dist = abs((now_local - target).total_seconds())
                    if best is None or dist < best[3]:
                        best = (tag, label, target, dist)
    if best is None:
        return None
    return best[0], best[1], best[2]


def next_checkpoint(
    now_local: datetime,
    *,
    config: dict[str, Any] | None = None,
):
    """窗口外时给出下一次检查点，便于日志与调度排障。"""
    checkpoints = resolve_checkpoint_schedule(config)[0] if config is not None else CHECKPOINTS
    candidates = []
    for tag, label, times in checkpoints:
        for weekday, hh, mm in times:
            for shift in (0, 7):
                days = (weekday - now_local.weekday()) + shift
                target = (now_local + timedelta(days=days)).replace(
                    hour=hh, minute=mm, second=0, microsecond=0
                )
                if target > now_local:
                    candidates.append((target, tag, label))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    target, tag, label = candidates[0]
    return tag, label, target


def latest_past_checkpoint(
    now_local: datetime,
    *,
    config: dict[str, Any] | None = None,
):
    """超出检查点窗口时回溯最近刚过去的检查点 (tag, label, target)。"""
    checkpoints = resolve_checkpoint_schedule(config)[0] if config is not None else CHECKPOINTS
    candidates = []
    for tag, label, times in checkpoints:
        for weekday, hh, mm in times:
            for shift in (0, -7):
                days = (weekday - now_local.weekday()) + shift
                target = (now_local + timedelta(days=days)).replace(
                    hour=hh, minute=mm, second=0, microsecond=0
                )
                if target <= now_local:
                    candidates.append((target, tag, label))
    if not candidates:
        return None
    target, tag, label = max(candidates, key=lambda x: x[0])
    return tag, label, target


def resolve_week(
    baseline: dict[str, Any],
    checkpoint_tag: str | None = None,
    explicit: int | None = None,
    *,
    config: dict[str, Any] | None = None,
) -> int:
    """决定本轮要处理的对局周。

    规则（只用 league.json 自身状态，不猜 ESPN 的切周时机）：
      - 检查点 F 是「本周收官」，永远处理 week 那一周；F 重跑应得 NO_CHANGE，
        绝不能因为 ESPN 已切周就把刚收官的周报顶掉；
      - 其余检查点：上周已收官（phase=closed）或 A（开新周）→ 推进到 matchupPeriod；
      - 本周未收官（phase=current）→ 继续用 week，避免 MNF 还没打完就跳周。
    """
    if explicit:
        return int(explicit)
    week = baseline.get("week")
    mp = baseline.get("matchupPeriod")
    if isinstance(mp, int) and mp > 0 and isinstance(week, int) and mp > week:
        if checkpoint_tag == "F":
            return week
        if baseline.get("phase") == "closed" or checkpoint_tag == "A":
            return mp
    if isinstance(week, int) and week > 0:
        return week
    if config is not None:
        return int(config.get("defaultWeek", 13))
    return _DEFAULT_WEEK
