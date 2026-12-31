"""全站统一可控隧道重试策略、按域名路由计划、低速卡流异常与轻量 HTTP 执行器。"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from src.common.network import (
    OK_OUTCOMES,
    classify_network_exception,
    detect_effective_route,
    record_network_event,
)

HostPolicy = Literal["direct_first", "tunnel_first", "direct_only"]

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({500, 502, 503, 504})
DEFAULT_DIRECT_TIMEOUT = 20.0
DEFAULT_TUNNEL_RANGE_WORKERS = 1
DEFAULT_STALL_TIMEOUT_SEC = 30.0
DEFAULT_MIN_SPEED_KBS = 8.0
_VALID_POLICIES: frozenset[str] = frozenset({"direct_first", "tunnel_first", "direct_only"})


class DownloadStallError(OSError):
    """流式下载连续低速/卡流主动断流异常，用于触发切换路由重试。"""


def is_retryable_http_status(status: int) -> bool:
    return int(status) in RETRYABLE_HTTP_STATUSES


def resolve_tunnel_proxy(env: Mapping[str, str] | None = None) -> str | None:
    """读取统一备用隧道代理：JFFL_TUNNEL_PROXY > 旧 JFFL_ESPN_FALLBACK_PROXY。"""
    eff = os.environ if env is None else env
    for key in ("JFFL_TUNNEL_PROXY", "JFFL_ESPN_FALLBACK_PROXY"):
        raw = eff.get(key)
        if raw is not None and raw.strip():
            return raw.strip()
    return None


def resolve_direct_timeout(env: Mapping[str, str] | None = None) -> float:
    """读取首轮直连硬超时（秒）：JFFL_NET_DIRECT_TIMEOUT > 旧 JFFL_ESPN_DIRECT_TIMEOUT。"""
    eff = os.environ if env is None else env
    for key in ("JFFL_NET_DIRECT_TIMEOUT", "JFFL_ESPN_DIRECT_TIMEOUT"):
        raw = eff.get(key)
        if raw is None or not raw.strip():
            continue
        try:
            val = float(raw.strip())
        except ValueError:
            continue
        if val > 0:
            return val
    return DEFAULT_DIRECT_TIMEOUT


def resolve_tunnel_range_workers(env: Mapping[str, str] | None = None) -> int:
    """读取大文件切隧道重试时的并发分片上限（默认 1，范围 1..4）。"""
    eff = os.environ if env is None else env
    raw = (eff.get("JFFL_NET_TUNNEL_RANGE_WORKERS") or "").strip()
    if not raw:
        return DEFAULT_TUNNEL_RANGE_WORKERS
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_TUNNEL_RANGE_WORKERS
    return max(1, min(4, parsed))


def resolve_stall_config(env: Mapping[str, str] | None = None) -> tuple[float, float]:
    """读取 (stall_timeout_sec, min_speed_kbps)；timeout<=0 表示禁用低速断流。"""
    eff = os.environ if env is None else env
    raw_t = (eff.get("JFFL_NET_STALL_TIMEOUT") or "").strip()
    raw_s = (eff.get("JFFL_NET_MIN_SPEED_KBS") or "").strip()
    stall_sec = DEFAULT_STALL_TIMEOUT_SEC
    min_kbps = DEFAULT_MIN_SPEED_KBS
    if raw_t:
        try:
            val = float(raw_t)
            stall_sec = max(0.0, val)
        except ValueError:
            pass
    if raw_s:
        try:
            val = float(raw_s)
            min_kbps = max(0.0, val)
        except ValueError:
            pass
    return stall_sec, min_kbps


def resolve_host_policy(
    url: str,
    env: Mapping[str, str] | None = None,
) -> HostPolicy:
    """解析 JFFL_NET_HOST_POLICY（例：site.api.espn.com=direct_only,github.com=tunnel_first）。"""
    eff = os.environ if env is None else env
    raw = (eff.get("JFFL_NET_HOST_POLICY") or "").strip()
    if not raw:
        return "direct_first"
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    wildcard_policy: HostPolicy | None = None
    suffix_match: tuple[int, HostPolicy] | None = None

    for item in raw.split(","):
        if "=" not in item:
            continue
        pat_raw, pol_raw = item.split("=", 1)
        pat = pat_raw.strip().lower()
        pol = pol_raw.strip().lower()
        if not pat or pol not in _VALID_POLICIES:
            continue
        typed_pol: HostPolicy = pol  # type: ignore[assignment]
        if pat == "*":
            wildcard_policy = typed_pol
        elif pat == host:
            return typed_pol
        elif pat.startswith(".") and (host == pat[1:] or host.endswith(pat)):
            if suffix_match is None or len(pat) > suffix_match[0]:
                suffix_match = (len(pat), typed_pol)
        elif host.endswith("." + pat):
            if suffix_match is None or len(pat) > suffix_match[0]:
                suffix_match = (len(pat), typed_pol)

    if suffix_match is not None:
        return suffix_match[1]
    if wildcard_policy is not None:
        return wildcard_policy
    return "direct_first"


def build_route_plan(
    url: str,
    *,
    tunnel_proxy: str | None = None,
    env: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """根据域名策略与备用隧道配置生成有序尝试计划。"""
    eff = os.environ if env is None else env
    proxy = (tunnel_proxy if tunnel_proxy is not None else resolve_tunnel_proxy(eff)) or ""
    proxy = proxy.strip()
    if not proxy:
        cfg_mode, actual_route = detect_effective_route(url, env=eff)
        return [
            {
                "route": actual_route,
                "proxy": None,
                "disableEnvProxy": False,
                "configuredMode": cfg_mode,
            }
        ]

    policy = resolve_host_policy(url, eff)
    direct_step = {
        "route": "direct",
        "proxy": None,
        "disableEnvProxy": True,
        "configuredMode": policy,
    }
    tunnel_step = {
        "route": "tunnel",
        "proxy": proxy,
        "disableEnvProxy": False,
        "configuredMode": policy,
    }
    if policy == "direct_only":
        return [direct_step]
    if policy == "tunnel_first":
        return [tunnel_step, direct_step]
    return [direct_step, tunnel_step]


def requests_call(
    req_mod: Any,
    method: str,
    url: str,
    *,
    proxy: str | None = None,
    disable_env_proxy: bool = False,
    **kwargs: Any,
) -> Any:
    """兼容 requests 模块与测试桩 SimpleNamespace 的代理可控调用辅助。"""
    eff_kwargs = dict(kwargs)
    if proxy:
        eff_kwargs["proxies"] = {"http": proxy, "https": proxy}
    elif disable_env_proxy and hasattr(req_mod, "Session"):
        with req_mod.Session() as sess:
            sess.trust_env = False
            return sess.request(method.upper(), url, **eff_kwargs)
    fn = getattr(req_mod, method.lower())
    return fn(url, **eff_kwargs)


def urllib_open(
    req: urllib.request.Request,
    *,
    timeout: float,
    proxy: str | None = None,
    disable_env_proxy: bool = False,
) -> Any:
    """支持显式代理或强制忽略环境代理的 urllib urlopen 辅助。"""
    if proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
        return opener.open(req, timeout=timeout)
    if disable_env_proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def execute_http_with_tunnel(
    *,
    url: str,
    method: str = "GET",
    module: str,
    purpose: str = "",
    request_fn: Callable[[str | None, bool, float], tuple[int, bytes, Any]],
    base_timeout: float = 25.0,
    log_root: Path | None = None,
    extra_secrets: tuple[str, ...] = (),
    env: Mapping[str, str] | None = None,
) -> tuple[int, bytes, Any]:
    """按 build_route_plan 执行轻量 HTTP 请求；仅超时/断流/5xx 切路由重试，4xx 立即中止。"""
    eff = os.environ if env is None else env
    plan = build_route_plan(url, env=eff)
    direct_timeout = resolve_direct_timeout(eff)
    proxy_val = resolve_tunnel_proxy(eff)
    secrets = tuple(s for s in extra_secrets if s) + ((proxy_val,) if proxy_val else ())

    attempts: list[dict[str, Any]] = []
    direct_failed = False
    switched_to_tunnel = False
    total_dur = 0.0
    final_route = plan[0]["route"]
    configured_mode = plan[0]["configuredMode"]
    last_status: int | None = None
    last_bytes: int | None = None
    last_error: str | None = None
    outcome = "ok"

    try:
        for idx, step in enumerate(plan):
            route = str(step["route"])
            proxy = step["proxy"]
            disable_env = bool(step["disableEnvProxy"])
            is_last = idx == len(plan) - 1
            eff_timeout = (
                min(base_timeout, direct_timeout)
                if (route == "direct" and len(plan) > 1 and idx == 0)
                else base_timeout
            )
            final_route = route
            t0 = time.monotonic()
            try:
                status, raw, meta = request_fn(proxy, disable_env, eff_timeout)
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                last_status = int(status)
                last_bytes = len(raw) if raw is not None else None
                ok_http = last_status < 400
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": ok_http,
                        "durationSec": dur,
                        "httpStatus": last_status,
                        "bytes": last_bytes,
                    }
                )
                if ok_http:
                    outcome = "not_modified" if last_status == 304 else "ok"
                    if idx > 0 and route == "tunnel":
                        switched_to_tunnel = True
                    last_error = None
                    return last_status, raw, meta
                last_error = f"HTTP {last_status}"
                if route == "direct":
                    direct_failed = True
                if is_retryable_http_status(last_status) and not is_last:
                    continue
                outcome = "http_error"
                return last_status, raw, meta
            except urllib.error.HTTPError as exc:
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                last_status = int(exc.code)
                last_error = f"HTTPError: HTTP {last_status}"
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "httpStatus": last_status,
                        "error": last_error,
                    }
                )
                if route == "direct":
                    direct_failed = True
                if is_retryable_http_status(last_status) and not is_last:
                    continue
                outcome = "http_error"
                raise
            except Exception as exc:
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                exc_outcome = classify_network_exception(exc)
                last_error = f"{type(exc).__name__}: {exc}"
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "error": last_error,
                    }
                )
                if route == "direct":
                    direct_failed = True
                if not is_last:
                    continue
                outcome = exc_outcome
                raise
        raise AssertionError("unreachable")
    finally:
        if outcome not in OK_OUTCOMES and last_error is None:
            last_error = outcome
        record_network_event(
            log_root,
            module=module,
            url=url,
            method=method,
            purpose=purpose,
            configured_mode=configured_mode,
            final_route=final_route,
            outcome=outcome,
            duration_sec=total_dur,
            switched_to_tunnel=switched_to_tunnel,
            direct_failed=direct_failed,
            bytes_count=last_bytes,
            http_status=last_status,
            attempts=attempts,
            error=last_error,
            extra_secrets=secrets,
        )
