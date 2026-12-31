"""球队头像本地化工具：下载外链球队头像并持久化到 preview-fusion/assets/teams/。"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.common.config import LeagueContext, get_default_league_slug, load_dotenv_if_present
from src.common.io import atomic_write
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    network_log_context,
    record_network_event,
)
from src.espn.credentials import read_cookies

try:
    import requests
except ImportError:
    requests = None

COOKIE_ALLOWED_HOSTS: frozenset[str] = frozenset({"mystique-api.fantasy.espn.com"})
ALLOWED_EXTS: tuple[str, ...] = (".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif")
MAX_AVATAR_BYTES = 2 * 1024 * 1024


def _detect_extension(content: bytes, content_type: str, url: str) -> str | None:
    """根据 Content-Type 与文件魔数校验图片格式并返回安全扩展名。"""
    if not content or len(content) > MAX_AVATAR_BYTES:
        return None
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype.startswith(("application/json", "text/html", "text/plain")):
        return None

    head = content[:256].lstrip()
    head_lower = head.lower()
    if content.startswith(b"\x89PNG\r\n\x1a\n") or ctype == "image/png":
        return ".png"
    if content.startswith(b"\xff\xd8\xff") or ctype in ("image/jpeg", "image/jpg"):
        return ".jpg"
    if (len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP") or (
        ctype == "image/webp"
    ):
        return ".webp"
    if content.startswith((b"GIF87a", b"GIF89a")) or ctype == "image/gif":
        return ".gif"
    if (
        "image/svg" in ctype
        or head_lower.startswith(b"<svg")
        or (head_lower.startswith(b"<?xml") and b"<svg" in content[:1024].lower())
    ):
        return ".svg"

    ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if ext in ALLOWED_EXTS and ctype.startswith("image/"):
        return ".jpg" if ext == ".jpeg" else ext
    return None


def _default_fetch(
    url: str,
    *,
    swid: str = "",
    espn_s2: str = "",
    timeout: float = 12.0,
) -> tuple[int, str, bytes]:
    """下载单个头像；仅对 mystique-api.fantasy.espn.com 附带 ESPN Cookie。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    send_cookies = host in COOKIE_ALLOWED_HOSTS and bool(swid and espn_s2)
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "image/*,*/*;q=0.8"}

    configured_mode, actual_route = detect_effective_route(url)
    t0 = time.monotonic()
    http_status: int | None = None
    byte_count: int | None = None
    outcome = "ok"
    err_text: str | None = None
    try:
        if requests is not None:
            cookies = {"SWID": swid, "espn_s2": espn_s2} if send_cookies else None
            resp = requests.get(url, headers=headers, cookies=cookies, timeout=(6.0, timeout))
            http_status = int(resp.status_code)
            raw = resp.content
            byte_count = len(raw)
            if http_status >= 400:
                outcome = "http_error"
                err_text = f"HTTP {http_status}"
            return http_status, str(resp.headers.get("Content-Type") or ""), raw

        req_headers = dict(headers)
        if send_cookies:
            req_headers["Cookie"] = f"SWID={swid}; espn_s2={espn_s2}"
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                http_status = int(getattr(resp, "status", 200))
                raw = resp.read(MAX_AVATAR_BYTES + 1)
                byte_count = len(raw)
                return (
                    http_status,
                    str(resp.headers.get("Content-Type") or ""),
                    raw,
                )
        except urllib.error.HTTPError as exc:
            http_status = int(exc.code)
            outcome = "http_error"
            err_text = f"HTTPError: HTTP {exc.code}"
            return http_status, "", b""
    except Exception as exc:
        outcome = classify_network_exception(exc)
        err_text = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        record_network_event(
            module="league.avatars",
            url=url,
            method="GET",
            purpose=host,
            configured_mode=configured_mode,
            final_route=actual_route,
            outcome=outcome,
            duration_sec=time.monotonic() - t0,
            bytes_count=byte_count,
            http_status=http_status,
            error=err_text,
            extra_secrets=(swid, espn_s2) if send_cookies else (),
        )


def find_existing_avatar(site_dir: Path, rel_dir: str, team_id: int) -> str | None:
    """若团队本地头像文件已存在，返回相对于 preview-fusion/ 的路径。"""
    base = site_dir / rel_dir
    for ext in ALLOWED_EXTS:
        candidate = base / f"{team_id}{ext}"
        if candidate.is_file() and candidate.stat().st_size > 0:
            return f"{rel_dir}/{team_id}{ext}"
    return None


def _is_network_exception(exc: BaseException) -> bool:
    if isinstance(exc, OSError):
        return True
    if requests is not None and isinstance(exc, requests.RequestException):
        return True
    return False


def localize_team_avatars(
    league: dict[str, Any],
    ctx: LeagueContext,
    *,
    dry_run: bool = False,
    download: bool = True,
    fetcher: Callable[..., tuple[int, str, bytes]] | None = None,
) -> dict[str, int]:
    """将外链球队头像本地化到 assets/teams/<slug>/，并就地改写 team['logo']。"""
    site_dir = ctx.root / "preview-fusion"
    default_slug = get_default_league_slug(ctx.root)
    rel_dir = "assets/teams" if ctx.slug == default_slug else f"assets/teams/{ctx.slug}"
    load_dotenv_if_present(ctx.root)
    swid, espn_s2 = read_cookies(ctx.credential_env_prefix)
    fetch_fn = fetcher or _default_fetch

    local = 0
    reused = 0
    downloaded = 0
    skipped = 0
    failed = 0
    network_down = False

    with network_log_context(ctx.root):
        for team in league.get("teams") or []:
            if not isinstance(team, dict):
                continue
            tid = team.get("id")
            if not isinstance(tid, int) or isinstance(tid, bool):
                continue

            logo = str(team.get("logo") or "").strip()
            if logo.startswith("assets/") and (site_dir / logo).is_file():
                local += 1
                continue

            existing = find_existing_avatar(site_dir, rel_dir, tid)
            if existing:
                team["logo"] = existing
                reused += 1
                continue

            if not download or dry_run or network_down or not logo.startswith("https://"):
                skipped += 1
                continue

            try:
                status, ctype, raw = fetch_fn(logo, swid=swid, espn_s2=espn_s2)
            except Exception as exc:
                if _is_network_exception(exc) and fetcher is None:
                    network_down = True
                    skipped += 1
                else:
                    failed += 1
                continue

            if status != 200:
                failed += 1
                continue
            ext = _detect_extension(raw, ctype, logo)
            if not ext:
                failed += 1
                continue

            target_dir = site_dir / rel_dir
            target_dir.mkdir(parents=True, exist_ok=True)
            target_file = target_dir / f"{tid}{ext}"
            tmp_file = target_dir / f"{tid}{ext}.tmp"
            atomic_write(tmp_file, "")  # ensure parent exists; replace below with raw bytes
            tmp_file.write_bytes(raw)
            os.replace(tmp_file, target_file)
            team["logo"] = f"{rel_dir}/{tid}{ext}"
            downloaded += 1

    return {
        "local": local,
        "reused": reused,
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
    }
