"""WB-04A 本地只读预览服务离线单测（仅回环地址、临时目录、零外网）。"""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from src.players.preview_server import (
    BASE_LIST_ROUTE,
    RECAP_ROUTE,
    SNAPSHOT_ROUTE,
    create_server,
)


class PreviewServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.dist = root / "dist"
        (self.dist / "atlas").mkdir(parents=True)
        (self.dist / "index.html").write_text("<html>home</html>", encoding="utf-8")
        (self.dist / "atlas" / "index.html").write_text("<html>atlas</html>", encoding="utf-8")
        (self.dist / "secret.txt").write_text("top-secret", encoding="utf-8")
        self.data_dir = root / "data"
        self.data_dir.mkdir()
        self.payload = {"schema": "wb04a-base-list-1", "players": [], "note": "基础名单"}
        (self.data_dir / "base-list.json").write_text(
            json.dumps(self.payload, ensure_ascii=False), encoding="utf-8"
        )
        self.servers: list[object] = []

    def tearDown(self) -> None:
        for server in self.servers:
            server.shutdown()  # type: ignore[attr-defined]
            server.server_close()  # type: ignore[attr-defined]
        self._tmp.cleanup()

    def _start(
        self,
        *,
        data_dir: Path | str | None = None,
        recap_file: Path | str | None = None,
        snapshot_file: Path | str | None = None,
    ) -> tuple[str, int]:
        server = create_server(
            self.dist,
            port=0,
            data_dir=data_dir,
            recap_file=recap_file,
            snapshot_file=snapshot_file,
        )
        self.servers.append(server)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host = str(server.server_address[0])
        port = int(server.server_address[1])
        return host, port

    def _request(
        self, host: str, port: int, method: str, path: str
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection(host, port, timeout=5)
        try:
            conn.request(method, path)
            resp = conn.getresponse()
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, body
        finally:
            conn.close()

    def test_rejects_non_loopback_host(self) -> None:
        for host in ("0.0.0.0", "192.168.1.10", "example.com", ""):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    create_server(self.dist, host=host, port=0)

    def test_rejects_missing_dist(self) -> None:
        with self.assertRaises(ValueError):
            create_server(self.dist / "missing", port=0)

    def test_serves_static_and_index(self) -> None:
        host, port = self._start()
        status, _, body = self._request(host, port, "GET", "/atlas/")
        self.assertEqual(status, 200)
        self.assertIn("atlas", body.decode("utf-8"))
        status, _, body = self._request(host, port, "GET", "/index.html")
        self.assertEqual(status, 200)
        self.assertIn("home", body.decode("utf-8"))

    def test_base_list_route_serves_json_with_no_store(self) -> None:
        host, port = self._start(data_dir=self.data_dir)
        status, headers, body = self._request(host, port, "GET", BASE_LIST_ROUTE)
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertIn("no-store", headers.get("cache-control", ""))
        doc = json.loads(body.decode("utf-8"))
        self.assertEqual(doc["schema"], "wb04a-base-list-1")
        self.assertEqual(doc["note"], "基础名单")

    def test_base_list_route_accepts_direct_file(self) -> None:
        host, port = self._start(data_dir=self.data_dir / "base-list.json")
        status, _, body = self._request(host, port, "GET", BASE_LIST_ROUTE)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["schema"], "wb04a-base-list-1")

    def test_head_on_base_list_has_no_body(self) -> None:
        host, port = self._start(data_dir=self.data_dir)
        status, headers, body = self._request(host, port, "HEAD", BASE_LIST_ROUTE)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers.get("content-length", "0")), 0)

    def test_missing_base_list_returns_404(self) -> None:
        host, port = self._start(data_dir=self.data_dir / "absent")
        status, _, body = self._request(host, port, "GET", BASE_LIST_ROUTE)
        self.assertEqual(status, 404)
        self.assertIn("not provisioned", body.decode("utf-8"))

    def test_unmounted_base_list_returns_404(self) -> None:
        host, port = self._start()
        status, _, body = self._request(host, port, "GET", BASE_LIST_ROUTE)
        self.assertEqual(status, 404)
        self.assertIn("not provisioned", body.decode("utf-8"))

    def test_unmounted_recap_and_snapshot_return_plain_404(self) -> None:
        host, port = self._start()
        for path, label in ((RECAP_ROUTE, "draft recap"), (SNAPSHOT_ROUTE, "draft snapshot")):
            with self.subTest(path=path):
                status, headers, body = self._request(host, port, "GET", path)
                self.assertEqual(status, 404)
                self.assertIn("text/plain", headers.get("content-type", ""))
                self.assertIn(f"{label} not provisioned", body.decode("utf-8"))

    def test_provisioned_recap_route_serves_json_with_no_store(self) -> None:
        recap = self.data_dir / "recap.json"
        recap.write_text(json.dumps({"schema": "wb04b3-recap-1"}), encoding="utf-8")
        host, port = self._start(recap_file=recap)
        status, headers, body = self._request(host, port, "GET", RECAP_ROUTE)
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(json.loads(body.decode("utf-8"))["schema"], "wb04b3-recap-1")
        status, _, body = self._request(host, port, "GET", SNAPSHOT_ROUTE)
        self.assertEqual(status, 404)
        self.assertIn("draft snapshot not provisioned", body.decode("utf-8"))

    def test_directory_listing_is_disabled(self) -> None:
        (self.dist / "empty").mkdir()
        host, port = self._start()
        status, _, body = self._request(host, port, "GET", "/empty/")
        self.assertEqual(status, 404)
        self.assertNotIn(b"Directory listing for", body)

    def test_path_traversal_is_rejected(self) -> None:
        host, port = self._start()
        for path in ("/../secret.txt", "/atlas/../../secret.txt", "/%2e%2e/secret.txt"):
            with self.subTest(path=path):
                status, _, body = self._request(host, port, "GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"top-secret", body)

    def test_null_byte_path_is_rejected(self) -> None:
        host, port = self._start()
        status, _, _ = self._request(host, port, "GET", "/index.html%00.txt")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
