"""`python -m src.cli serve` 命令行入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.common.config import REPO_ROOT, load_dotenv_if_present
from src.db.ingest import ingest_workspace
from src.server.app import create_app, resolve_server_config


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli serve",
        description="启动 JFFL FastAPI 后端与静态站托管服务",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="工作区根目录")
    parser.add_argument("--db", default=None, help="SQLite 数据库文件路径")
    parser.add_argument(
        "--site-dir", default=None, help="静态资源目录（默认 dist/ 或 preview-fusion/）"
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--env", default=None, help="环境标识（prod / dev，默认读取 JFFL_APP_ENV）")
    parser.add_argument(
        "--auto-ingest",
        action="store_true",
        help="启动前自动执行一次工作区数据幂等入库",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    import uvicorn

    args = _build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    load_dotenv_if_present(root)

    cfg = resolve_server_config(
        root=root,
        db_path=Path(args.db) if args.db else None,
        site_dir=Path(args.site_dir) if args.site_dir else None,
        env_name=args.env,
    )

    if args.auto_ingest or not cfg.db_path.is_file():
        ingest_workspace(cfg.root, db_path=cfg.db_path)

    app = create_app(cfg)
    uvicorn.run(app, host=args.host, port=int(args.port), log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
