"""离线单元测试：nflverse Range 分片断点下载与可选镜像加速回退。"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.pbp import nflverse


class _MemResp:
    def __init__(
        self,
        status_code: int,
        content: bytes = b"",
        *,
        headers: dict[str, str] | None = None,
        json_data: Any = None,
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self._content = content
        self.headers = dict(headers or {})
        self._json = json_data
        self.url = url
        self.closed = False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._json

    def iter_content(self, size: int):
        for i in range(0, len(self._content), size):
            yield self._content[i : i + size]

    def close(self) -> None:
        self.closed = True


class TestNflverseDownloadHardening(unittest.TestCase):
    def test_build_mirror_download_url(self) -> None:
        raw = "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2026.parquet"
        self.assertIsNone(nflverse.build_mirror_download_url(raw, ""))
        self.assertIsNone(nflverse.build_mirror_download_url(raw, "   "))
        self.assertEqual(
            nflverse.build_mirror_download_url(raw, "https://proxy.example.com/"),
            f"https://proxy.example.com/{raw}",
        )
        self.assertEqual(
            nflverse.build_mirror_download_url(raw, "https://proxy.example.com/dl?u={url}"),
            f"https://proxy.example.com/dl?u={raw}",
        )

    def test_range_chunked_retries_only_failed_chunk_and_reassembles_bytes(self) -> None:
        payload = bytes((i * 31) % 256 for i in range(int(4.5 * 1024 * 1024)))
        chunk_size = 2 * 1024 * 1024
        lock = threading.Lock()
        hits: dict[str, int] = {}

        class _RangeSession:
            def get(self, url: str, headers=None, **_kw: Any) -> _MemResp:
                rng = str((headers or {}).get("Range") or "")
                assert rng.startswith("bytes=")
                start_s, end_s = rng[len("bytes=") :].split("-", 1)
                start, end = int(start_s), int(end_s)
                with lock:
                    hits[rng] = hits.get(rng, 0) + 1
                    count = hits[rng]
                if start == chunk_size and count == 1:
                    raise OSError("transient chunk drop")
                piece = payload[start : end + 1]
                return _MemResp(
                    206,
                    piece,
                    headers={"Content-Length": str(len(piece))},
                    url=url,
                )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_file = Path(tmp) / "pbp.parquet.tmp"
            total = nflverse._download_range_chunked(
                "https://release-assets.githubusercontent.com/pbp.parquet",
                tmp_file,
                len(payload),
                session=_RangeSession(),
                label="play_by_play_2026.parquet",
                workers=3,
                chunk_bytes=chunk_size,
                chunk_retries=3,
                backoffs=(0.0,),
            )
            self.assertEqual(total, len(payload))
            self.assertEqual(tmp_file.read_bytes(), payload)
            self.assertEqual(hits[f"bytes=0-{chunk_size - 1}"], 1)
            self.assertEqual(hits[f"bytes={chunk_size}-{2 * chunk_size - 1}"], 2)
            self.assertEqual(hits[f"bytes={2 * chunk_size}-{len(payload) - 1}"], 1)

    def test_download_url_falls_back_to_single_stream_when_range_ignored(self) -> None:
        payload = b"x" * (2 * 1024 * 1024 + 123)
        calls: list[dict[str, str]] = []

        class _IgnoreRangeSession:
            def get(self, url: str, headers=None, **_kw: Any) -> _MemResp:
                hdrs = dict(headers or {})
                calls.append(hdrs)
                if "Range" in hdrs:
                    return _MemResp(200, payload, url=url)
                return _MemResp(
                    200,
                    payload,
                    headers={
                        "Content-Length": str(len(payload)),
                        "Accept-Ranges": "bytes",
                    },
                    url=url,
                )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_file = Path(tmp) / "pbp.tmp"
            not_mod, _hdr = nflverse._download_url_to_tmp(
                _IgnoreRangeSession(),
                "https://release-assets.githubusercontent.com/pbp.parquet",
                tmp_file,
                headers={"User-Agent": "test"},
                label="pbp.parquet",
            )
            self.assertFalse(not_mod)
            self.assertEqual(tmp_file.read_bytes(), payload)
            self.assertTrue(any("Range" in c for c in calls))

    def test_download_asset_mirror_success_and_sha_mismatch_fallback(self) -> None:
        good_bytes = b"good-parquet-payload-123456"
        good_sha = hashlib.sha256(good_bytes).hexdigest()
        release_json = {
            "assets": [
                {
                    "id": 99,
                    "name": "games.parquet",
                    "size": len(good_bytes),
                    "digest": f"sha256:{good_sha}",
                    "browser_download_url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.parquet",
                }
            ]
        }

        class _MirrorSession:
            def __init__(self, mirror_resp: _MemResp) -> None:
                self.mirror_resp = mirror_resp
                self.seen_requests: list[tuple[str, dict[str, str]]] = []

            def get(self, url: str, headers=None, **_kw: Any) -> _MemResp:
                hdrs = dict(headers or {})
                self.seen_requests.append((url, hdrs))
                if "releases/tags/" in url:
                    return _MemResp(200, json_data=release_json, url=url)
                if "mirror.example.com" in url:
                    return self.mirror_resp
                return _MemResp(
                    200,
                    good_bytes,
                    headers={"Content-Length": str(len(good_bytes))},
                    url=url,
                )

        # 1) Mirror succeeds with matching sha256 and receives NO Authorization header
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "games.parquet"
            sess_ok = _MirrorSession(
                _MemResp(
                    200,
                    good_bytes,
                    headers={"Content-Length": str(len(good_bytes))},
                )
            )
            with mock.patch.dict(
                os.environ,
                {"JFFL_NFLVERSE_MIRROR": "https://mirror.example.com/", "GITHUB_TOKEN": "secret"},
                clear=False,
            ):
                changed = nflverse.download_asset(sess_ok, "schedules", "games.parquet", dest)
            self.assertTrue(changed)
            self.assertEqual(dest.read_bytes(), good_bytes)
            mirror_reqs = [r for r in sess_ok.seen_requests if "mirror.example.com" in r[0]]
            self.assertEqual(len(mirror_reqs), 1)
            self.assertNotIn("Authorization", mirror_reqs[0][1])
            self.assertFalse(any("releases/assets/" in u for u, _ in sess_ok.seen_requests))

        # 2) Mirror returns corrupted bytes -> SHA-256 fails -> cleans tmp & falls back to GitHub API
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "games.parquet"
            sess_bad = _MirrorSession(
                _MemResp(
                    200,
                    b"corrupted-bytes-00000000000",
                    headers={"Content-Length": str(len(good_bytes))},
                )
            )
            with mock.patch.dict(
                os.environ,
                {"JFFL_NFLVERSE_MIRROR": "https://mirror.example.com/", "GITHUB_TOKEN": "secret"},
                clear=False,
            ):
                changed = nflverse.download_asset(sess_bad, "schedules", "games.parquet", dest)
            self.assertTrue(changed)
            self.assertEqual(dest.read_bytes(), good_bytes)
            self.assertTrue(any("releases/assets/99" in u for u, _ in sess_bad.seen_requests))
            self.assertFalse(dest.with_name(dest.name + ".tmp").exists())

    def test_download_direct_mirror_fallback(self) -> None:
        payload = b"direct-parquet-ok"

        class _DirectSession:
            def __init__(self) -> None:
                self.urls: list[str] = []

            def get(self, url: str, **_kw: Any) -> _MemResp:
                self.urls.append(url)
                if "mirror.example.com" in url:
                    return _MemResp(502)
                return _MemResp(
                    200,
                    payload,
                    headers={"Content-Length": str(len(payload)), "ETag": '"v1"'},
                    url=url,
                )

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "games.parquet"
            sess = _DirectSession()
            with mock.patch.dict(
                os.environ,
                {"JFFL_NFLVERSE_MIRROR": "https://mirror.example.com/"},
                clear=False,
            ):
                changed = nflverse.download_direct(sess, "schedules", "games.parquet", dest)
            self.assertTrue(changed)
            self.assertEqual(dest.read_bytes(), payload)
            self.assertTrue(any("mirror.example.com" in u for u in sess.urls))
            self.assertTrue(any(u.startswith(nflverse.GITHUB_RELEASE_BASE) for u in sess.urls))


if __name__ == "__main__":
    unittest.main()
