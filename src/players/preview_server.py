"""WB-04A 本地只读预览服务：静态 dist + 单一白名单路径映射的基础名单文件。

安全约束：仅允许绑定回环地址；基础名单只从仓库外数据目录按固定路由映射；
禁止目录列表与路径穿越；响应带 no-store 避免缓存未脱敏版本。仅用于本机调试。
"""

from __future__ import annotations

import argparse
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

BASE_LIST_ROUTE = "/data/center/base-list.json"
RECAP_ROUTE = "/data/center/draft-recap-2026.json"
SNAPSHOT_ROUTE = "/data/center/draft-snapshot-2027.json"
EXTRA_ROUTES = (RECAP_ROUTE, SNAPSHOT_ROUTE)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_PORT = 8797


class PreviewHandler(SimpleHTTPRequestHandler):
    base_list_file: Path | None = None
    extra_files: dict[str, Path] = {}
    dist_label = "dist"

    def _clean_path(self) -> str | None:
        raw = unquote(urlsplit(self.path).path)
        if "\x00" in raw or any(part == ".." for part in raw.split("/")):
            self.send_error(404, "Not Found")
            return None
        return raw

    def _serve_mapped(self, target: Path | None, *, head_only: bool, label: str) -> None:
        if target is None or not target.is_file():
            body = f"{label} not provisioned\n".encode()
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _serve_base_list(self, *, head_only: bool) -> None:
        self._serve_mapped(self.__class__.base_list_file, head_only=head_only, label="base list")

    def _mapped_target(self, path: str) -> tuple[Path | None, str] | None:
        if path == BASE_LIST_ROUTE:
            return self.__class__.base_list_file, "base list"
        if path in EXTRA_ROUTES:
            extras = self.__class__.extra_files or {}
            label = "draft recap" if path == RECAP_ROUTE else "draft snapshot"
            return extras.get(path), label
        return None

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler naming
        path = self._clean_path()
        if path is None:
            return
        mapped = self._mapped_target(path)
        if mapped is not None:
            self._serve_mapped(mapped[0], head_only=False, label=mapped[1])
            return
        super().do_GET()

    def do_HEAD(self):  # noqa: N802 - BaseHTTPRequestHandler naming
        path = self._clean_path()
        if path is None:
            return
        mapped = self._mapped_target(path)
        if mapped is not None:
            self._serve_mapped(mapped[0], head_only=True, label=mapped[1])
            return
        super().do_HEAD()

    def list_directory(self, path):  # type: ignore[no-untyped-def] - stdlib signature
        self.send_error(404, "Directory listing disabled")
        return None

    def log_message(self, format, *args):  # type: ignore[no-untyped-def] - stdlib signature
        sys.stderr.write(f"[wb04a-preview] {format % args}\n")


def create_server(
    dist_dir: Path | str | None,
    *,
    data_dir: Path | str | None = None,
    recap_file: Path | str | None = None,
    snapshot_file: Path | str | None = None,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
) -> ThreadingHTTPServer:
    """创建仅绑定回环地址的预览服务；仓库外数据文件仅映射固定白名单路由。"""
    if host not in LOOPBACK_HOSTS:
        raise ValueError("预览服务仅允许绑定回环地址（127.0.0.1 / localhost / ::1）")
    dist_path = Path(dist_dir).resolve() if dist_dir else None
    if dist_path is not None and not dist_path.is_dir():
        raise ValueError(f"dist 目录不存在：{dist_path}")
    base_file: Path | None = None
    if data_dir:
        candidate = Path(data_dir).resolve()
        if candidate.is_dir():
            candidate = candidate / "base-list.json"
        base_file = candidate

    extra_routes: dict[str, Path] = {}
    if recap_file:
        extra_routes[RECAP_ROUTE] = Path(recap_file).resolve()
    if snapshot_file:
        extra_routes[SNAPSHOT_ROUTE] = Path(snapshot_file).resolve()

    class BoundHandler(PreviewHandler):
        base_list_file = base_file
        extra_files = extra_routes

    if dist_path is not None:

        def handler_factory(*args, **kwargs):  # type: ignore[no-untyped-def]
            return BoundHandler(*args, directory=str(dist_path), **kwargs)

        server = ThreadingHTTPServer((host, port), handler_factory)  # type: ignore[arg-type]
    else:
        server = ThreadingHTTPServer((host, port), BoundHandler)
    server.daemon_threads = True
    server.base_list_file = base_file  # type: ignore[attr-defined]
    server.extra_files = extra_routes  # type: ignore[attr-defined]
    return server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WB-04A 本地只读预览：静态 dist + 仓库外基础名单（仅 127.0.0.1）",
    )
    parser.add_argument("--dist", required=True, help="Vite 构建产物目录（dist）")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="可选：基础名单 JSON 所在目录或文件（仓库外，仅映射 /data/center/base-list.json）",
    )
    parser.add_argument(
        "--recap-file",
        default=None,
        help="可选：2026 选秀复盘 JSON（仓库外，仅映射 /data/center/draft-recap-2026.json）",
    )
    parser.add_argument(
        "--snapshot-file",
        default=None,
        help="可选：2027 快照查询结果 JSON（仓库外，仅映射 /data/center/draft-snapshot-2027.json）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="绑定地址，仅允许回环地址")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口（默认 8797）")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        server = create_server(
            args.dist,
            data_dir=args.data_dir,
            recap_file=args.recap_file,
            snapshot_file=args.snapshot_file,
            host=args.host,
            port=args.port,
        )
    except ValueError as err:
        print(f"preview_server: {err}", file=sys.stderr)
        return 2
    host = args.host if args.host not in ("::1",) else "[::1]"
    mounted = getattr(server, "base_list_file", None)
    base_state = "已挂载" if mounted else "未挂载（基础名单将返回 404 降级提示）"
    print(
        f"WB-04A 预览服务：http://{host}:{args.port}/atlas/?center=1&league=elite\n"
        f"基础名单：{base_state}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
