"""JFFL 统一命令行入口：`python -m src.cli <command> [args...]`。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from src.common.io import configure_utf8_stdout

SubcommandHandler = Callable[[list[str] | None], int]


def _pack_handler(argv: list[str] | None = None) -> int:
    from src.deploy.pack import main as pack_main

    try:
        rc = pack_main(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    return int(rc) if isinstance(rc, int) else 0


def _lazy_handler(module_path: str, func_name: str = "main") -> SubcommandHandler:
    def _run(argv: list[str] | None = None) -> int:
        mod = __import__(module_path, fromlist=[func_name])
        fn = getattr(mod, func_name)
        rc = fn(argv)
        return int(rc) if isinstance(rc, int) else 0

    return _run


COMMANDS: dict[str, tuple[str, SubcommandHandler]] = {
    "discover": (
        "自动探测当前 ESPN 凭据下可见的联盟及赛制兼容性",
        _lazy_handler("src.espn.discover"),
    ),
    "add-league": (
        "自动从 ESPN 拉取规则并生成 config/leagues/<slug>.json（可选 --bootstrap）",
        _lazy_handler("src.league.add_league"),
    ),
    "bootstrap": (
        "冷启动新联盟全流程：fetch → init → pbp → long → 凭据扫描（不部署线上）",
        _lazy_handler("src.league.bootstrap_flow"),
    ),
    "init": ("从 ESPN payload 冷启动初始化新联盟数据目录", _lazy_handler("src.league.bootstrap")),
    "fetch": ("从 ESPN 定时/手动抓取原始赛况（检查点 A–F）", _lazy_handler("src.espn.cli")),
    "build": (
        "将 espn_raw 转换为 league.json，并重算概率与红黑榜",
        _lazy_handler("src.league.build_cli"),
    ),
    "odds": ("独立重算季后赛资格、分区锁定与种子模拟模型", _lazy_handler("src.models.odds")),
    "pbp": ("刷新 nflverse parquet 缓存与逐档胜率曲线快照", _lazy_handler("src.pbp.refresh")),
    "atlas": (
        "球员数据图鉴数据源体检与分片构建（inspect / build）",
        _lazy_handler("src.atlas.cli"),
    ),
    "db": ("SQLite 数据库导入与状态查询（ingest / status）", _lazy_handler("src.db.cli")),
    "serve": ("启动 FastAPI 后端与静态站托管服务（uvicorn）", _lazy_handler("src.server.cli")),
    "release": (
        "安全更新生产槽 .live-release（构建/入库/重载/健康验收/失败回滚）",
        _lazy_handler("src.deploy.live"),
    ),
    "check": ("放行体检与离线逻辑自检（--self-test）", _lazy_handler("src.league.release_cli")),
    "cleanup": (
        "清理过期备份目录（_backup_sync/_backup_pbp）与旧 jffl-* 临时文件",
        _lazy_handler("src.deploy.cleanup"),
    ),
    "pack": ("生成腾讯云静态部署 zip 并执行凭据防泄露校验", _pack_handler),
    "deploy": ("一键部署静态站到腾讯云 EdgeOne Makers", _lazy_handler("src.deploy.edgeone")),
    "sync": ("串联全流程：fetch → build → pbp → long → pack/deploy", _lazy_handler("src.sync")),
    "logs": ("查看本地或线上同步日志与调度漂移历史", _lazy_handler("src.common.logging")),
}


def _build_parser() -> argparse.ArgumentParser:
    lines = "\n".join(f"  {name:<8} {desc}" for name, (desc, _) in COMMANDS.items())
    return argparse.ArgumentParser(
        prog="python -m src.cli",
        description="JFFL 周报静态站与数据链路统一 CLI",
        epilog=f"可用子命令：\n{lines}\n\n示例：\n  python -m src.cli check --self-test\n  python -m src.cli deploy --dry-run",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdout()
    args = list(sys.argv[1:] if argv is None else argv)

    if not args or args[0] in ("-h", "--help"):
        _build_parser().print_help()
        return 0

    cmd, rest = args[0], args[1:]
    entry = COMMANDS.get(cmd)
    if entry is None:
        sys.stderr.write(f"未知子命令: {cmd}\n可用子命令: {', '.join(COMMANDS)}\n")
        return 2

    _, handler = entry
    return handler(rest)


if __name__ == "__main__":
    sys.exit(main())
