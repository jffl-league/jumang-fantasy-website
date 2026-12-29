"""`python -m src.cli db <ingest|status>` 命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.common.config import REPO_ROOT
from src.db.ingest import ingest_workspace
from src.db.schema import default_db_path
from src.db.store import JfflStore


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli db",
        description="JFFL SQLite (WAL) 数据库导入与状态查询",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_ingest = sub.add_parser("ingest", help="将 preview-fusion/data 与 atlas/data 幂等导入 SQLite")
    p_ingest.add_argument("--root", default=str(REPO_ROOT), help="工作区根目录")
    p_ingest.add_argument(
        "--db", default=None, help="目标 SQLite 文件路径（默认 <root>/data/jffl.db）"
    )
    p_ingest.add_argument(
        "--league",
        action="append",
        dest="leagues",
        default=None,
        help="仅导入指定联盟（可重复传入；默认全部联盟）",
    )
    p_ingest.add_argument(
        "--skip-atlas",
        action="store_true",
        help="跳过图鉴数据导入",
    )

    p_status = sub.add_parser("status", help="查看 SQLite 数据库表统计、WAL 状态与联盟版本")
    p_status.add_argument("--root", default=str(REPO_ROOT), help="工作区根目录")
    p_status.add_argument(
        "--db", default=None, help="目标 SQLite 文件路径（默认 <root>/data/jffl.db）"
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    db_path = Path(args.db).resolve() if args.db else default_db_path(root)

    if args.action == "ingest":
        result = ingest_workspace(
            root,
            db_path=db_path,
            leagues=args.leagues,
            include_atlas=not args.skip_atlas,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.action == "status":
        if not db_path.is_file():
            sys.stderr.write(f"数据库文件不存在: {db_path}\n")
            return 1
        with JfflStore(db_path) as store:
            summary = store.status_summary()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
