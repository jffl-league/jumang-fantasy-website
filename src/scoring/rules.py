"""Parse ESPN NFL scoring rules (including `pointsOverrides`) and export per-league JSON."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, cast

from src.common.io import atomic_write
from src.scoring.constants import BENCH_SLOT_IDS, IR_SLOT_IDS, SLOT_MAP, STAT_MAPPING

logger = logging.getLogger("NflSettingsParser")


class NflSettingsParser:
    """Parse NFL scoring settings, position overrides, and lineup slot counts."""

    @staticmethod
    def parse_scoring_settings(payload: dict[str, Any]) -> dict[str, Any]:
        """Extract normalized scoring weights, slot counts, and league metadata."""
        settings_obj = cast(dict[str, Any], payload.get("settings") or {})
        scoring_settings = cast(dict[str, Any], settings_obj.get("scoringSettings") or {})
        scoring_items = cast(list[dict[str, Any]], scoring_settings.get("scoringItems") or [])
        raw_rules: dict[str, float] = {}
        for item in scoring_items:
            stat_id = str(item.get("statId"))
            if stat_id not in STAT_MAPPING:
                continue
            rule_name = STAT_MAPPING[stat_id]
            points = item.get("points")
            pts_float = float(points) if points is not None else 0.0
            raw_overrides = cast(dict[str, Any], item.get("pointsOverrides") or {})
            overrides = {str(k): float(v) for k, v in raw_overrides.items() if v is not None}
            if stat_id == "24" and "2" in overrides:
                rb_pts = overrides["2"]
                other_vals = [v for k, v in overrides.items() if k != "2" and v != 0.0]
                if other_vals and any(v != rb_pts for v in other_vals):
                    raw_rules["Rush Yds (RB)"] = rb_pts
                    raw_rules["Rush Yds (Other)"] = other_vals[0]
                else:
                    raw_rules["Rush Yds"] = rb_pts
                continue
            if pts_float == 0.0 and overrides:
                non_zero = [v for v in overrides.values() if v != 0.0]
                if non_zero:
                    pts_float = non_zero[0]
            if item.get("isBonus", False) and pts_float == 0.0:
                continue
            if rule_name not in raw_rules or (raw_rules[rule_name] == 0.0 and pts_float != 0.0):
                raw_rules[rule_name] = pts_float
            dst_override = overrides.get("16")
            if (
                dst_override is not None
                and dst_override != 0.0
                and pts_float != 0.0
                and dst_override != pts_float
            ):
                raw_rules[f"D/ST {rule_name}"] = dst_override
        if any(k.startswith("D/ST ") and "Pts Allowed" in k for k in raw_rules):
            raw_rules.setdefault("D/ST 18-27 Pts Allowed", 0.0)
        if any(k.startswith("D/ST ") and "Yds Allowed" in k for k in raw_rules):
            raw_rules.setdefault("D/ST 300-349 Yds Allowed", 0.0)
        canonical_order: list[str] = []
        dst_deferred: list[str] = []
        for stat_name in STAT_MAPPING.values():
            if stat_name == "Rush Yds":
                canonical_order.extend(["Rush Yds (RB)", "Rush Yds (Other)", "Rush Yds"])
            elif stat_name.startswith("D/ST ") or stat_name in (
                "Blocked Kick Return TD",
                "KR TD",
                "PR TD",
                "Kickoff Return Yds",
                "Punt Return Yds",
            ):
                dst_deferred.append(stat_name)
            else:
                canonical_order.append(stat_name)
                dst_deferred.append(f"D/ST {stat_name}")
        canonical_order.extend(dst_deferred)
        rules: dict[str, float] = {}
        for key in canonical_order:
            if key in raw_rules:
                rules[key] = raw_rules[key]
        for key, val in raw_rules.items():
            if key not in rules:
                rules[key] = val
        roster_settings = cast(dict[str, Any], settings_obj.get("rosterSettings") or {})
        slot_counts_raw = cast(dict[str, Any], roster_settings.get("lineupSlotCounts") or {})
        slots_configured: dict[str, int] = {}
        total_starters = 0
        total_bench = 0
        total_ir = 0
        for slot_id_str, count in sorted(slot_counts_raw.items(), key=lambda pair: int(pair[0])):
            cnt = int(count or 0)
            if cnt <= 0:
                continue
            slot_id = int(slot_id_str)
            slot_name = SLOT_MAP.get(slot_id, f"SLOT_{slot_id}")
            slots_configured[slot_name] = cnt
            if slot_id in BENCH_SLOT_IDS:
                total_bench += cnt
            elif slot_id in IR_SLOT_IDS:
                total_ir += cnt
            else:
                total_starters += cnt
        if total_starters == 0 and total_bench == 0:
            total_starters = 15
            total_bench = 6
            total_ir = 4
        acq_sett = cast(dict[str, Any], settings_obj.get("acquisitionSettings") or {})
        waiver_order_reset = bool(acq_sett.get("waiverOrderReset", True))
        waiver_hours = int(acq_sett.get("waiverHours", 24))
        matchup_acq_limit_raw = float(acq_sett.get("matchupAcquisitionLimit", -1.0))
        teams_raw = cast(list[dict[str, Any]], payload.get("teams") or [])
        league_info: dict[str, Any] = {
            "name": settings_obj.get("name", "Unknown League"),
            "size": len(teams_raw),
            "rules": rules,
            "slots": slots_configured,
            "roster_summary": {
                "starters": total_starters,
                "bench": total_bench,
                "ir": total_ir,
                "total_roster": total_starters + total_bench,
            },
            "transaction_limits": {
                "waiver_order_reset": waiver_order_reset,
                "waiver_hours": waiver_hours,
                "matchup_acquisition_limit_raw": matchup_acq_limit_raw,
            },
        }
        logger.info("Parsed %d scoring rules for league: %s", len(rules), league_info["name"])
        return league_info


class StrictRules(dict):
    """Fail closed on missing scoring weights, never substitute generic defaults."""

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return self[key]
        # Eager inner fallback is discarded by both configured positional rates.
        if key == "Rush Yds" and "Rush Yds (RB)" in self and "Rush Yds (Other)" in self:
            return float("nan")
        raise ValueError("Missing explicit scoring weight: " + str(key))


def build_scoring_document(
    payload: dict[str, Any], *, slug: str, season: int | None = None
) -> dict[str, Any] | None:
    """从 ESPN payload 提取标准化的公开联盟计分规则文档（零凭据）。"""
    settings = payload.get("settings")
    if not isinstance(settings, dict):
        return None
    scoring_settings = settings.get("scoringSettings")
    if not isinstance(scoring_settings, dict):
        return None
    items = scoring_settings.get("scoringItems")
    if not isinstance(items, list) or not items:
        return None

    parsed = NflSettingsParser.parse_scoring_settings(payload)
    resolved_season = season if season is not None else payload.get("seasonId")
    # 最小结构化计分来源：仅保留导出种子所需的数值字段，供 JFFL-Seed V1 转换复用，
    # 不写入 Cookie、令牌、成员信息或原始 API 响应。
    source_stats: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict) or item.get("statId") is None:
            continue
        points = item.get("points")
        overrides = item.get("pointsOverrides") or {}
        clean_overrides = {
            str(k): float(v)
            for k, v in overrides.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        source_stats.append(
            {
                "statId": str(item["statId"]),
                "points": float(points)
                if isinstance(points, (int, float)) and not isinstance(points, bool)
                else None,
                "pointsOverrides": clean_overrides,
            }
        )
    return {
        "schemaVersion": 1,
        "leagueSlug": slug,
        "leagueId": payload.get("id") or payload.get("leagueId"),
        "leagueName": parsed["name"],
        "season": resolved_season,
        "rules": parsed["rules"],
        "sourceStats": source_stats,
        "slots": parsed["slots"],
        "rosterSummary": parsed["roster_summary"],
    }


def write_league_scoring(
    data_dir: Path,
    payload: dict[str, Any],
    *,
    slug: str,
    season: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """幂等原子写入 `data/<slug>/scoring.json`（内容未变时跳过写盘）。"""
    doc = build_scoring_document(payload, slug=slug, season=season)
    if doc is None:
        return {"status": "SKIP_NO_SCORING", "rulesCount": 0}

    rules_count = len(doc["rules"])
    out_path = data_dir / "scoring.json"
    if out_path.is_file():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            if old == doc:
                return {"status": "NO_CHANGE", "rulesCount": rules_count}
        except Exception:
            pass

    if dry_run:
        return {"status": "DRY_RUN", "rulesCount": rules_count}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        out_path,
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return {"status": "BUILT", "rulesCount": rules_count, "file": out_path.name}
