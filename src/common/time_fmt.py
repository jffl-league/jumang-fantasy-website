"""时区本地化与日志时间转换纯函数模块（仅依赖标准库）。

后端与日志文件保持权威 ISO-8601 UTC / 带偏移存储；展示层统一按
显式 --tz > 环境变量 TZ > 系统本地时区 > BJT 转换为统一的
``YYYY/MM/DD HH:MM:SS`` / ``YYYY/MM/DD HH:MM`` 格式并附时区偏移标签。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.common.constants import BJT

# 匹配调度器日志行首的双时间戳：[2026-12-31 15:25:00 BJT | 2026-12-31T07:25:00Z]
_AUTO_SYNC_PREFIX_RE = re.compile(
    r"^\[(?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) BJT \| "
    r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))\]"
)

# 匹配日志正文中的带明确时区 ISO-8601 时间戳（Z 或 ±HH:MM）
_ISO_TZ_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))\b")


def tz_offset_label(dt: datetime) -> str:
    """将 datetime 的 UTC 偏移格式化为 ``UTC`` / ``UTC+8`` / ``UTC-8`` / ``UTC+5:30``。"""
    offset = dt.utcoffset()
    if offset is None:
        return "UTC"
    total_min = int(round(offset.total_seconds() / 60))
    if total_min == 0:
        return "UTC"
    sign = "+" if total_min > 0 else "-"
    abs_min = abs(total_min)
    hh, mm = divmod(abs_min, 60)
    return f"UTC{sign}{hh}:{mm:02d}" if mm else f"UTC{sign}{hh}"


def _try_load_zoneinfo(name: str) -> ZoneInfo | None:
    cleaned = name.strip()
    if not cleaned:
        return None
    if cleaned.upper() == "UTC":
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def _system_local_tz() -> tuple[tzinfo, str]:
    try:
        local_now = datetime.now().astimezone()
        tz = local_now.tzinfo or BJT
        key = getattr(tz, "key", None)
        if isinstance(key, str) and key:
            return tz, key
        tz_name = local_now.tzname() or ""
        return tz, tz_name
    except Exception:
        return BJT, "Asia/Shanghai"


def resolve_display_tz(
    tz_name: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    ref_utc: datetime | None = None,
) -> tuple[tzinfo, str, str]:
    """解析展示时区，返回 ``(tzinfo, short_label, display_label)``。

    优先级：显式 ``tz_name`` > ``TZ`` 环境变量 > 系统本地时区 > ``BJT``。
    """
    source_env = env if env is not None else os.environ
    resolved_tz: tzinfo | None = None
    resolved_name = ""

    if tz_name and tz_name.strip():
        zi = _try_load_zoneinfo(tz_name)
        if zi is not None:
            resolved_tz = zi
            resolved_name = zi.key

    if resolved_tz is None:
        env_tz = (source_env.get("TZ") or "").strip()
        if env_tz:
            zi = _try_load_zoneinfo(env_tz)
            if zi is not None:
                resolved_tz = zi
                resolved_name = zi.key

    if resolved_tz is None:
        # 若环境有 TZ 但非 IANA（如 POSIX TZ），直接依赖系统 astimezone 兜底
        resolved_tz, resolved_name = _system_local_tz()

    anchor = ref_utc or datetime.now(UTC)
    anchor_utc = anchor.replace(tzinfo=UTC) if anchor.tzinfo is None else anchor.astimezone(UTC)
    local_anchor = anchor_utc.astimezone(resolved_tz)
    short_label = tz_offset_label(local_anchor)
    if resolved_name in ("UTC", "Etc/UTC", "") and short_label == "UTC":
        display_label = "UTC"
    elif resolved_name:
        display_label = f"{resolved_name} ({short_label})"
    else:
        display_label = short_label
    return resolved_tz, short_label, display_label


def parse_iso_timestamp(value: Any, *, naive_tz: tzinfo = BJT) -> datetime | None:
    """解析 ISO-8601 时间戳；若无时区偏移，按 ``naive_tz`` 解释。"""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=naive_tz)
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=naive_tz)
    return dt


def format_local_timestamp(
    value: Any,
    *,
    tz: tzinfo | None = None,
    include_seconds: bool = True,
    include_tz: bool = False,
    fallback: str = "-",
    naive_tz: tzinfo = BJT,
) -> str:
    """将时间戳格式化为统一 ``YYYY/MM/DD HH:MM[:SS]``（可选附时区偏移）。"""
    dt = parse_iso_timestamp(value, naive_tz=naive_tz)
    if dt is None:
        return fallback
    target_tz = tz if tz is not None else resolve_display_tz()[0]
    local_dt = dt.astimezone(target_tz)
    fmt = "%Y/%m/%d %H:%M:%S" if include_seconds else "%Y/%m/%d %H:%M"
    text = local_dt.strftime(fmt)
    if include_tz:
        return f"{text} {tz_offset_label(local_dt)}"
    return text


def localize_log_line(line: str, *, tz: tzinfo | None = None) -> str:
    """将单行日志中的 BJT|UTC 双时间戳前缀及正文内 ISO 时间戳转换为目标时区。"""
    target_tz = tz if tz is not None else resolve_display_tz()[0]

    def _replace_prefix(match: re.Match[str]) -> str:
        iso_utc = match.group(1)
        formatted = format_local_timestamp(
            iso_utc,
            tz=target_tz,
            include_seconds=True,
            include_tz=True,
            fallback="",
        )
        return f"[{formatted}]" if formatted else match.group(0)

    def _replace_iso(match: re.Match[str]) -> str:
        iso_str = match.group(1)
        formatted = format_local_timestamp(
            iso_str,
            tz=target_tz,
            include_seconds=True,
            include_tz=True,
            fallback="",
        )
        return formatted if formatted else match.group(0)

    updated = _AUTO_SYNC_PREFIX_RE.sub(_replace_prefix, line, count=1)
    # 若行首被替换为 [...]，后续正文里的 ISO 时间戳继续转换
    return _ISO_TZ_RE.sub(_replace_iso, updated)


def localize_log_lines(lines: Iterable[str], *, tz: tzinfo | None = None) -> list[str]:
    """批量转换日志行中的时间戳至目标时区。"""
    target_tz = tz if tz is not None else resolve_display_tz()[0]
    return [localize_log_line(line, tz=target_tz) for line in lines]


def fixed_offset_tz(hours: float) -> tzinfo:
    """辅助构造固定小时偏移时区。"""
    return tz_from_minutes(int(round(hours * 60)))


def utc_now_iso(*, timespec: str = "seconds", z_suffix: bool = True) -> str:
    """返回当前 UTC 时间 ISO-8601 字符串（默认 ``YYYY-MM-DDTHH:MM:SSZ``）。"""
    iso = datetime.now(tz=UTC).isoformat(timespec=timespec)
    return iso.replace("+00:00", "Z") if z_suffix else iso


def iso_utc_from_dt(dt: datetime, *, timespec: str = "seconds", z_suffix: bool = True) -> str:
    """将 datetime 转为 UTC ISO-8601 字符串。"""
    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    iso = aware.isoformat(timespec=timespec)
    return iso.replace("+00:00", "Z") if z_suffix else iso


def iso_from_epoch_sec(ts: float, *, timespec: str = "auto", z_suffix: bool = False) -> str:
    """将秒级 epoch 时间戳转为 UTC ISO-8601 字符串。"""
    iso = datetime.fromtimestamp(ts, tz=UTC).isoformat(timespec=timespec)
    return iso.replace("+00:00", "Z") if z_suffix else iso


def iso_from_epoch_ms(ms: Any) -> str:
    """将毫秒级 epoch 时间戳转为 UTC ISO-8601 ``Z`` 字符串；非法返回空串。"""
    if isinstance(ms, bool) or not isinstance(ms, (int, float)):
        return ""
    return (
        datetime.fromtimestamp(float(ms) / 1000.0, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def parse_iso_utc(raw: Any, *, allow_naive: bool = True) -> datetime | None:
    """解析 ISO-8601 字符串为 UTC 时区感知 datetime；非法返回 ``None``。"""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC) if allow_naive else None
    return parsed.astimezone(UTC)


def tz_from_minutes(minutes: int) -> tzinfo:
    from datetime import timezone

    return timezone(timedelta(minutes=minutes))
