"""WB-03 离线审计入口：显式本地路径、默认零网络、失败不覆盖已有产物。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from src.common.io import atomic_write, configure_utf8_stdout
from src.players import base_list, lineup, parse_market, registry

EXIT_OK = 0
EXIT_INPUT_ERROR = 2


def _write_json(path: Path, payload: Any) -> None:
    atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n", validate_json=True)


def _market_outputs(archive_path: Path) -> tuple[dict[str, Any], dict[str, Any], str]:
    doc = parse_market.load_archive(archive_path)
    parsed = parse_market.parse_archive(
        doc, source="espn_raw_w13", source_file=archive_path.name, observed_at=None
    )
    summary = parse_market.summarize_market_snapshot(parsed)
    markdown = parse_market.format_market_dictionary_markdown(summary)
    return summary, parsed, markdown


def _build_bundle(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, str]]:
    root = Path(args.root).resolve()
    parquet = Path(args.parquet).resolve() if args.parquet else None
    reg = registry.build_registry(root, players_parquet=parquet)
    summary = registry.summarize_registry(reg)
    audit = registry.audit_unmatched_players(reg)
    mapping_doc = lineup.build_position_mapping_document()
    unmatched_csv = registry.format_unmatched_csv(audit["records"])
    registry_summary = {
        "schema": "wb03-registry-audit-1",
        "registry": summary,
        "legacyAlignment": audit["legacyAlignment"],
        "uniqueUnmatchedPlayerCount": audit["uniqueUnmatchedPlayerCount"],
        "associationStatus": dict(
            Counter(record["associationStatus"] for record in audit["records"])
        ),
        "thresholdStatus": dict(Counter(record["thresholdStatus"] for record in audit["records"])),
        "evidenceLevel": dict(Counter(record["evidenceLevel"] for record in audit["records"])),
        "missingReasonEvidence": dict(
            Counter(record["missingReasonEvidence"] for record in audit["records"])
        ),
    }
    output: dict[str, Any] = {
        "ok": True,
        "root": root.as_posix(),
        "registry": summary,
        "legacyAlignment": audit["legacyAlignment"],
        "unmatchedPlayerCount": audit["uniqueUnmatchedPlayerCount"],
        "market": {"status": "skipped", "reason": "no_archive_argument"},
    }
    files_to_write: dict[str, str] = {
        "WB-03_未入图鉴20人复核.csv": unmatched_csv,
        "WB-03_位置与资格映射.json": json.dumps(mapping_doc, ensure_ascii=False, indent=2) + "\n",
        "WB-03_身份注册表明细汇总.json": json.dumps(registry_summary, ensure_ascii=False, indent=2)
        + "\n",
    }
    if args.market_archive:
        archive_path = Path(args.market_archive).resolve()
        market_summary, _, markdown = _market_outputs(archive_path)
        output["market"] = {
            "status": "parsed",
            "source": market_summary["meta"]["source"],
            "sourceFile": market_summary["meta"]["sourceFile"],
            "leagueId": market_summary["meta"]["leagueId"],
            "season": market_summary["meta"]["season"],
            "scoringPeriodId": market_summary["meta"]["scoringPeriodId"],
            "counts": market_summary["counts"],
            "adp": market_summary["adp"],
            "auctionValueAverage": market_summary["auctionValueAverage"],
            "draftRanks": market_summary["draftRanks"],
            "percent": market_summary["percent"],
            "stats": market_summary["stats"],
        }
        files_to_write["WB-03_市场字段字典与覆盖.md"] = markdown
    if args.base_list_out:
        out_path = Path(args.base_list_out).resolve()
        try:
            out_path.relative_to(root)
            inside_repo = True
        except ValueError:
            inside_repo = False
        if inside_repo:
            raise ValueError("--base-list-out 必须位于仓库目录之外，真实明细不得写入仓库或静态产物")
        doc = base_list.build_base_list(root, players_parquet=parquet)
        issues = base_list.validate_base_list(doc)
        if issues:
            raise ValueError(f"base_list_validation_failed:{','.join(issues[:3])}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(out_path, base_list.serialize_base_list(doc), validate_json=True)
        output["baseList"] = {
            "status": "written",
            "path": out_path.as_posix(),
            "dataVersion": doc["dataVersion"],
            "counts": doc["counts"],
        }
    if args.out_dir:
        out_dir = Path(args.out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, content in files_to_write.items():
            atomic_write(out_dir / name, content)
        output["written"] = sorted(files_to_write)
    return output, files_to_write


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WB-03 离线球员身份/资格/市场字段审计（不联网、不写数据库、只读本地文件）"
    )
    parser.add_argument("--root", required=True, help="仓库根目录（显式传入）")
    parser.add_argument("--parquet", default=None, help="可选本地 players.parquet（只读）")
    parser.add_argument(
        "--market-archive", default=None, help="可选本地 ESPN 归档 JSON 路径（只读）"
    )
    parser.add_argument(
        "--base-list-out",
        default=None,
        help="可选：WB-04A 脱敏基础名单 JSON 输出路径（必须位于仓库目录之外）",
    )
    parser.add_argument("--out-dir", default=None, help="可选输出目录；仅写入脱敏汇总产物")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        output, _ = _build_bundle(args)
    except Exception as exc:  # noqa: BLE001 - 明确分类并保持已有产物不变
        reason = getattr(exc, "reason", type(exc).__name__)
        detail = getattr(exc, "detail", "")
        payload = {
            "ok": False,
            "error": {"type": type(exc).__name__, "reason": reason, "detail": detail},
        }
        print(json.dumps(payload, ensure_ascii=False))
        return EXIT_INPUT_ERROR
    print(json.dumps(output, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
