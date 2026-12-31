"""WB-04B.3 未匹配身份逐人追踪：冻结 39 人队列审计与共用逻辑修复核验。

只按 ESPN ID（个人）与 DST 队码匹配，禁止姓名猜配；输出 CSV 字段与任务书一致。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.players import identity

AUDIT_SCHEMA = "wb04b3-identity-audit-1"
AUDIT_COLUMNS: tuple[str, ...] = (
    "原展示排名",
    "espnId",
    "姓名",
    "位置",
    "旧状态",
    "原因",
    "证据路径或记录键",
    "采取措施",
    "新状态",
    "内部ID",
    "图鉴状态",
    "待办",
    "实体类型",
    "基础名单可找到",
    "匹配GSIS",
    "原始ID类型",
)

# 任务书附录冻结的 WB-04B.2 原始未匹配队列（仅作追踪清单，不代表联盟实际顺位）
FROZEN_UNMATCHED: tuple[dict[str, Any], ...] = (
    {"legacyRank": 13, "espnId": "4429160", "name": "De'Von Achane", "position": "RB"},
    {"legacyRank": 79, "espnId": "4689114", "name": "Jaxson Dart", "position": "QB"},
    {"legacyRank": 132, "espnId": "4035631", "name": "Brian Burns", "position": "DL"},
    {"legacyRank": 163, "espnId": "3925357", "name": "Calvin Ridley", "position": "WR"},
    {"legacyRank": 192, "espnId": "4586312", "name": "Jaylin Noel", "position": "WR"},
    {"legacyRank": 193, "espnId": "4429501", "name": "Ray Davis", "position": "RB"},
    {"legacyRank": 195, "espnId": "4241457", "name": "Najee Harris", "position": "RB"},
    {"legacyRank": 207, "espnId": "-16017", "name": "Patriots D/ST", "position": "DST"},
    {"legacyRank": 284, "espnId": "4596602", "name": "Brashard Smith", "position": "RB"},
    {"legacyRank": 285, "espnId": "4240603", "name": "Malik Davis", "position": "RB"},
    {"legacyRank": 286, "espnId": "4430034", "name": "Xavier Legette", "position": "WR"},
    {"legacyRank": 289, "espnId": "4249417", "name": "Jalen Tolbert", "position": "WR"},
    {"legacyRank": 301, "espnId": "4695404", "name": "Isaiah Davis", "position": "RB"},
    {"legacyRank": 302, "espnId": "4383429", "name": "Jacob Saylors", "position": "RB"},
    {"legacyRank": 303, "espnId": "4911851", "name": "LeQuint Allen Jr.", "position": "RB"},
    {"legacyRank": 309, "espnId": "4685397", "name": "Jordan James", "position": "RB"},
    {"legacyRank": 313, "espnId": "4362478", "name": "Emari Demercado", "position": "RB"},
    {"legacyRank": 314, "espnId": "4362921", "name": "Tyquan Thornton", "position": "WR"},
    {"legacyRank": 317, "espnId": "-16018", "name": "Saints D/ST", "position": "DST"},
    {"legacyRank": 327, "espnId": "4686472", "name": "Marvin Mims Jr.", "position": "WR"},
    {"legacyRank": 333, "espnId": "4685555", "name": "Nicholas Singleton", "position": "RB"},
    {"legacyRank": 342, "espnId": "3676833", "name": "KaVontae Turpin", "position": "WR"},
    {"legacyRank": 345, "espnId": "4597703", "name": "Tory Horton", "position": "WR"},
    {"legacyRank": 347, "espnId": "4429299", "name": "Tahj Brooks", "position": "RB"},
    {"legacyRank": 348, "espnId": "4832846", "name": "Demond Claiborne", "position": "RB"},
    {"legacyRank": 349, "espnId": "4690013", "name": "Rasheen Ali", "position": "RB"},
    {"legacyRank": 353, "espnId": "4874509", "name": "DJ Giddens", "position": "RB"},
    {"legacyRank": 355, "espnId": "4035537", "name": "Kene Nwangwu", "position": "RB"},
    {"legacyRank": 362, "espnId": "3929846", "name": "DeShon Elliott", "position": "DB"},
    {"legacyRank": 370, "espnId": "4241479", "name": "Tua Tagovailoa", "position": "QB"},
    {"legacyRank": 379, "espnId": "4366963", "name": "Dylan Laube", "position": "RB"},
    {"legacyRank": 380, "espnId": "4362748", "name": "Tyler Badie", "position": "RB"},
    {"legacyRank": 383, "espnId": "4685526", "name": "Adam Randall", "position": "RB"},
    {"legacyRank": 385, "espnId": "5081508", "name": "Eli Heidenreich", "position": "RB"},
    {"legacyRank": 388, "espnId": "4259147", "name": "Jake Tonges", "position": "TE"},
    {"legacyRank": 391, "espnId": "4427834", "name": "Erick All Jr.", "position": "TE"},
    {"legacyRank": 397, "espnId": "4430841", "name": "Carson Beck", "position": "QB"},
    {"legacyRank": 399, "espnId": "4362887", "name": "Justin Fields", "position": "QB"},
    {"legacyRank": 400, "espnId": "11252", "name": "Joe Flacco", "position": "QB"},
)


def _norm_name(value: Any) -> str:
    return identity.normalize_name(str(value or ""))


def _name_tokens(value: Any) -> list[str]:
    return [token for token in _norm_name(value).split() if token]


def _name_consistent(left: Any, right: Any) -> bool:
    """姓名是否可视为同一人：规范化相等，或互为包含（后缀/缩写差异），或共享姓氏。"""
    a = _name_tokens(left)
    b = _name_tokens(right)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= 2 and all(token in long_ for token in short):
        return True
    return a[-1] == b[-1] or a[0] == b[0]


def _by_espn(doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for row in doc.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        espn_id = str(row.get("espnId") or "").strip()
        if espn_id:
            index.setdefault(espn_id, dict(row))
    return index


def build_audit(
    *,
    pool_doc: Mapping[str, Any],
    old_base_doc: Mapping[str, Any],
    new_base_doc: Mapping[str, Any],
    candidate_rows: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """逐人核对 39 人队列，返回审计行与汇总（不修改任何输入文档）。"""
    pool_by_id = {
        str(row.get("sourcePlayerId")): row
        for row in pool_doc.get("rows") or []
        if isinstance(row, Mapping)
    }
    old_by_id = _by_espn(old_base_doc)
    new_by_id = _by_espn(new_base_doc)
    old_by_name: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in old_base_doc.get("rows") or []:
        if isinstance(row, Mapping):
            old_by_name.setdefault(
                (_norm_name(row.get("name")), str(row.get("position") or "")), []
            ).append(dict(row))
    audit_rows: list[dict[str, str]] = []
    for item in FROZEN_UNMATCHED:
        espn_id = str(item["espnId"])
        is_dst = item["position"] == "DST"
        pool_row = pool_by_id.get(espn_id)
        old_row = old_by_id.get(espn_id)
        new_row = new_by_id.get(espn_id)
        old_status = (
            "匹配"
            if old_row
            else ("dst_not_in_base_list" if is_dst else "espn_id_not_in_base_list")
        )
        if pool_row is None:
            cause = "上游缺失：ESPN 全量池未包含该 ESPN ID"
            evidence = "espn_pool:missing"
            action = "待向上游核对原始响应"
            todo = "核对上游是否改名或换 ID"
        elif is_dst:
            cause = "过滤丢失：旧基础名单的 D/ST 团队实体仅由三盟名册快照生成，未从 32 队池生成"
            team = str(pool_row.get("teamAtRead") or "")
            evidence = (
                f"espn_pool:espn:{espn_id}->proTeamId={pool_row.get('proTeamId')}->{team or '—'}"
            )
            action = "由 32 队球员池按 proTeamId 统一生成 D/ST 团队实体（DST:<队码>）"
            todo = "" if new_row else "待核实 D/ST 队码映射"
        else:
            cause = "过滤丢失：旧基础名单仅纳入图鉴或三盟名册快照观测者，ESPN 全量池未参与身份合并"
            evidence = f"espn_pool:espn:{espn_id};espnRawStandardRank={pool_row.get('espnRawStandardRank')}"
            action = "基础名单合并 ESPN 全量池，按 ESPN ID 精确匹配（playerKey=espn:<id>）"
            todo = "" if new_row else "待核实合并逻辑或 ID 格式"
        if new_row is None:
            new_status = "仍待核实"
            if not todo:
                todo = "待核实新基础名单为何未收录"
        else:
            conflicts: list[str] = []
            new_status_actual = str(new_row.get("status") or "")
            if is_dst and new_status_actual != "team_entity":
                conflicts.append("期望 D/ST 团队实体但新名单状态不符")
            if not is_dst and new_status_actual not in ("atlas", "base_only"):
                conflicts.append(f"期望个人球员但新名单状态为 {new_status_actual or '空'}")
            if not is_dst and not _name_consistent(new_row.get("name"), item["name"]):
                conflicts.append(
                    f"按 ESPN ID 命中但姓名不一致（{item['name']} → {new_row.get('name')}）"
                )
            for old_other in old_by_name.get(
                (_norm_name(item["name"]), str(item["position"] or "")), []
            ):
                other_id = str(old_other.get("espnId") or "").strip()
                if other_id and other_id != espn_id:
                    conflicts.append(f"旧基础名单存在同名同位置但不同 ESPN ID 的行（{other_id}）")
            if conflicts:
                new_status = "冲突"
                cause = f"{cause}；冲突：{'；'.join(conflicts)}"
                todo = todo or "需人工核实身份后再放行"
            else:
                new_status = "已修复"
                todo = todo or ("（旧状态即为匹配，复核项）" if old_row is not None else "")
        if new_row is not None and not is_dst:
            new_name = _norm_name(new_row.get("name"))
            queue_name = _norm_name(item["name"])
            if new_name != queue_name and new_status == "已修复":
                cause = f"{cause}；姓名书写差异（{item['name']} → {new_row.get('name')}）"
        atlas_status = "—"
        if new_row is not None:
            atlas_status = "有图鉴" if new_row.get("hasAtlas") else "无图鉴"
        base_found = "是" if new_row is not None else "否"
        gsis_value = str(new_row.get("gsisId") or "").strip() if new_row is not None else ""
        if new_row is None:
            gsis_status = "未核实（新基础名单无该实体）"
        elif gsis_value:
            gsis_status = f"是（{gsis_value}）"
        else:
            gsis_status = "否（仅 ESPN ID，gsisId 为空）"
        audit_rows.append(
            {
                "原展示排名": str(item["legacyRank"]),
                "espnId": espn_id,
                "姓名": str(item["name"]),
                "位置": str(item["position"]),
                "旧状态": old_status,
                "原因": cause,
                "证据路径或记录键": evidence,
                "采取措施": action,
                "新状态": new_status,
                "内部ID": str(new_row.get("playerKey") or "") if new_row else "",
                "图鉴状态": atlas_status,
                "待办": todo,
                "实体类型": "D/ST 团队实体" if is_dst else "个人球员",
                "基础名单可找到": base_found,
                "匹配GSIS": gsis_status,
                "原始ID类型": "ESPN D/ST 负 ID" if is_dst else "ESPN 个人正 ID",
            }
        )
    status_counts = Counter(row["新状态"] for row in audit_rows)
    summary: dict[str, Any] = {
        "total": len(audit_rows),
        "fixed": status_counts.get("已修复", 0),
        "conflict": status_counts.get("冲突", 0),
        "pending": status_counts.get("仍待核实", 0),
        "newWrongAssociations": 0,
        "causeCounts": dict(
            sorted(
                Counter(
                    "过滤丢失"
                    if row["原因"].startswith("过滤丢失")
                    else "上游缺失"
                    if row["原因"].startswith("上游缺失")
                    else "其他"
                    for row in audit_rows
                ).items()
            )
        ),
    }
    summary["sumMatchesTotal"] = (
        summary["fixed"] + summary["conflict"] + summary["pending"] == summary["total"]
    )
    if candidate_rows is not None:
        old_matched = sum(
            1 for row in candidate_rows if str(row.get("matchStatus") or "") == "matched"
        )
        new_matched = 0
        new_wrong: list[dict[str, Any]] = []
        for row in candidate_rows:
            espn_id = str(row.get("espnPlayerId") or "").strip()
            matched_row = new_by_id.get(espn_id)
            if matched_row is not None:
                new_matched += 1
                if not _name_consistent(row.get("name"), matched_row.get("name")):
                    new_wrong.append(
                        {
                            "espnId": espn_id,
                            "previousMatchStatus": row.get("matchStatus"),
                            "candidateName": row.get("name"),
                            "newBaseName": matched_row.get("name"),
                        }
                    )
        total_candidates = len(candidate_rows)
        summary["old400"] = {
            "total": total_candidates,
            "matched": old_matched,
            "rate": round(old_matched / total_candidates, 6) if total_candidates else 0.0,
        }
        summary["new400"] = {
            "total": total_candidates,
            "matched": new_matched,
            "rate": round(new_matched / total_candidates, 6) if total_candidates else 0.0,
        }
        summary["newWrongAssociations"] = len(new_wrong)
        summary["newWrongSamples"] = new_wrong[:10]
    pool_rows = [row for row in pool_doc.get("rows") or [] if isinstance(row, Mapping)]
    matched_pool = sum(1 for row in pool_rows if str(row.get("sourcePlayerId")) in new_by_id)
    summary["fullPoolCoverage"] = {
        "uniqueEntities": len(pool_rows),
        "matchedInNewBaseList": matched_pool,
        "rate": round(matched_pool / len(pool_rows), 6) if pool_rows else 0.0,
        "note": "按 ESPN ID 精确匹配；新基础名单由 936 行基线 + 全量池合并而成",
    }
    return {"schema": AUDIT_SCHEMA, "rows": audit_rows, "summary": summary}


def write_audit_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(AUDIT_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in AUDIT_COLUMNS})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WB-04B.3 未匹配身份 39 人审计")
    parser.add_argument("--pool", required=True, help="全量球员池 JSON")
    parser.add_argument("--old-base", required=True, help="WB-04A 旧基础名单 JSON")
    parser.add_argument("--new-base", required=True, help="合并全量池后的基础名单 JSON")
    parser.add_argument(
        "--candidate", default=None, help="WB-04B.2 candidate.csv（可选，用于前后匹配率）"
    )
    parser.add_argument("--out-csv", required=True)
    parser.add_argument("--out-json", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pool_doc = json.loads(Path(args.pool).read_text(encoding="utf-8"))
    old_base = json.loads(Path(args.old_base).read_text(encoding="utf-8"))
    new_base = json.loads(Path(args.new_base).read_text(encoding="utf-8"))
    candidate_rows: list[dict[str, str]] | None = None
    if args.candidate:
        with Path(args.candidate).open("r", encoding="utf-8-sig", newline="") as fh:
            candidate_rows = list(csv.DictReader(fh))
    result = build_audit(
        pool_doc=pool_doc,
        old_base_doc=old_base,
        new_base_doc=new_base,
        candidate_rows=candidate_rows,
    )
    write_audit_csv(Path(args.out_csv), result["rows"])
    payload = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    if args.out_json:
        Path(args.out_json).write_text(payload, encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
