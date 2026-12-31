"""FastAPI 静态数据兼容路由（`/build-info.json`、`/data/*`、`/atlas/data/*`）。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from src.db.store import SHARED_LEAGUE_SLUG
from src.server.helpers import (
    LEAGUE_DATA_MAP,
    SHARED_DATA_MAP,
    ServerConfig,
    _doc_response,
    _etag_matches,
    _is_core_filtered_base_list,
    _is_safe_segment,
    _open_store_if_ready,
    _raw_json_response,
    _resolve_base_list_file,
    _resolve_core_paths,
    _resolve_runtime_artifact,
    _safe_static_file,
)


def _register_data_compat_routes(app: FastAPI, config: ServerConfig) -> None:
    @app.get("/build-info.json")
    def root_build_info_compat() -> Response:
        target = _resolve_runtime_artifact(config, "build-info.json")
        if target is not None:
            return FileResponse(target, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/周报长图.png")
    def root_long_report_compat() -> Response:
        target = _resolve_runtime_artifact(config, "周报长图.png")
        if target is not None:
            return FileResponse(target, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/data/{filename}")
    def data_root_compat(filename: str, request: Request) -> Response:
        if not _is_safe_segment(filename):
            raise HTTPException(status_code=404, detail="Not found")
        target: tuple[str, str] | None = None
        if filename in SHARED_DATA_MAP:
            target = (SHARED_LEAGUE_SLUG, SHARED_DATA_MAP[filename])
        elif filename in LEAGUE_DATA_MAP:
            target = (config.default_league, LEAGUE_DATA_MAP[filename])
        if target is not None:
            store = _open_store_if_ready(config)
            if store is not None:
                with store:
                    doc = store.get_document(target[0], target[1])
                if doc is not None:
                    return _doc_response(doc, request)
        fallback = _resolve_runtime_artifact(config, "data", filename)
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    # 单应用只保留一个已验证版本。缓存只读原始名单，核心成员权限仍按请求处理。
    validated_list: tuple[tuple[Any, ...], str, dict[str, Any], str] | None = None

    def list_signature(target: Path, season: int) -> tuple[Any, ...] | None:
        from src.players import registry

        paths = [target]
        paths.extend(
            config.root / str(spec["path"])
            for spec in registry.discover_snapshot_sources(config.root)
        )
        parts: list[Any] = [season]
        try:
            for path in paths:
                st = path.stat()
                parts.append(
                    (path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
                )
        except OSError:
            return None
        return tuple(parts)

    @app.get("/data/center/base-list.json")
    def center_base_list_compat(request: Request) -> Response:
        target = _resolve_base_list_file(config)
        if target is None:
            raise HTTPException(status_code=404, detail="Not found")
        from src.players import publish, registry

        target_season = registry.resolve_target_season(config.root)
        if target_season is None:
            raise HTTPException(status_code=404, detail="Not found")
        nonlocal validated_list
        signature = list_signature(target, target_season)
        cached = validated_list
        if cached is not None and cached[0] == signature:
            _, raw_text, doc, digest = cached
        else:
            raw_text, doc, errors = publish.load_valid_published(
                target, root=config.root, target_season=target_season
            )
            if raw_text is None or doc is None or errors:
                raise HTTPException(status_code=404, detail="Not found")
            digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            if signature is not None and signature == list_signature(target, target_season):
                validated_list = (signature, raw_text, doc, digest)
        core_paths = _resolve_core_paths(config)
        if core_paths["core"] is not None and not _is_core_filtered_base_list(doc):
            # 核心模式已启用但活动名单不是经核心过滤的精简版本：不得以全量名单兜底公开
            from src.players import base_list, core_roster, draft_supply

            membership = draft_supply.resolve_core_membership(
                core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
            if membership.ids is None:
                return JSONResponse(
                    {
                        "schema": "wb04b31-core-unavailable",
                        "state": "degraded",
                        "reason": "core_roster_unavailable",
                        "detail": "核心名单暂不可用，且当前基础名单不是已验证的精简版本；不提供全量名单。",
                    },
                    status_code=503,
                    headers={
                        "Cache-Control": "no-store",
                        "X-JFFL-Core-Status": "unavailable",
                        "X-JFFL-Env": config.env_name,
                    },
                )
            allowed_ids = set(membership.ids)
            rows = [
                row
                for row in doc.get("rows") or []
                if isinstance(row, Mapping)
                and (
                    str(row.get("espnId") or "").strip() in allowed_ids
                    or str(row.get("playerKey") or "").startswith("espn:")
                    and str(row.get("playerKey"))[5:] in allowed_ids
                )
            ]
            filtered_doc: dict[str, Any] = {
                **doc,
                "rows": rows,
                "counts": base_list._recount_rows(rows),
            }
            sources = [
                s
                for s in (doc.get("sources") or [])
                if isinstance(s, Mapping) and s.get("type") != "core_roster"
            ]
            sources.append(
                {
                    "id": "core_roster",
                    "type": "core_roster",
                    "label": "当季核心球员名单（降级回退过滤视图）",
                    "appliesTo": [],
                    "appliesToLabel": "全部已配置联盟",
                    "season": membership.season,
                    "weeks": [],
                    "week": None,
                    "coverage": f"核心名单 {len(rows)} 人（降级回退：{membership.source}）",
                    "observedAt": None,
                    "timeNote": None,
                    "note": "活动基础名单未含核心元数据；按回退核心成员即时过滤，不公开全量池",
                }
            )
            filtered_doc["sources"] = sources
            exclusions = dict(doc.get("exclusions") or {})
            exclusions["coreRoster"] = {
                "schema": core_roster.CORE_SCHEMA,
                "plan": membership.plan,
                "source": membership.source,
                "degraded": True,
                "sourceRows": len(doc.get("rows") or []),
                "publishedRows": len(rows),
                "excludedRows": len(doc.get("rows") or []) - len(rows),
                "policy": {
                    "plan": membership.plan,
                    "topRankedLimit": membership.top_limit,
                },
            }
            filtered_doc["exclusions"] = exclusions
            filtered_doc["dataVersion"] = base_list.compute_data_version(filtered_doc)
            raw_text = base_list.serialize_base_list(filtered_doc)
            digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        return _raw_json_response(raw_text, digest, request)

    def _draft_error(
        status_code: int,
        reason: str,
        *,
        schema: str,
        league: Any = None,
    ) -> JSONResponse:
        payload: dict[str, Any] = {"schema": schema, "state": "error", "reason": reason}
        if league is not None:
            payload["league"] = league
        return JSONResponse(
            payload,
            status_code=status_code,
            headers={"Cache-Control": "no-store", "X-JFFL-Env": config.env_name},
        )

    def _draft_json(
        raw_payload: dict[str, Any],
        etag: str | None,
        request: Request,
        *,
        no_store: bool = False,
    ) -> Response:
        if no_store:
            raw = json.dumps(raw_payload, ensure_ascii=False, separators=(",", ":"))
            return Response(
                content=raw,
                media_type="application/json; charset=utf-8",
                headers={
                    "Cache-Control": "no-store",
                    "Pragma": "no-cache",
                    "X-JFFL-Env": config.env_name,
                },
            )
        headers = {"Cache-Control": "no-cache", "X-JFFL-Env": config.env_name}
        if etag:
            headers["ETag"] = etag
            # 条件请求命中同一版本时返回 304，避免重复传输整份复盘 / 快照正文
            if _etag_matches(request.headers.get("if-none-match"), etag):
                return Response(status_code=304, headers=headers)
        raw = json.dumps(raw_payload, ensure_ascii=False, separators=(",", ":"))
        return Response(content=raw, media_type="application/json; charset=utf-8", headers=headers)

    @app.get("/data/center/draft-recap-2026.json")
    def draft_recap_2026(
        request: Request,
        league: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> Response:
        from src.players import draft_supply

        if league is None or not str(league).strip():
            return _draft_error(400, "missing_league", schema=draft_supply.RECAP_SCHEMA)
        if q is not None and len(q) > draft_supply.MAX_QUERY_LENGTH:
            return _draft_error(
                400, "query_too_long", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        core_paths = _resolve_core_paths(config)
        try:
            payload, etag = draft_supply.load_recap_payload(
                config.root,
                draft_data_dir=config.draft_data_dir,
                env_name=config.env_name,
                league=league,
                query=q,
                core_roster_path=core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
        except draft_supply.UnknownLeague:
            return _draft_error(
                404, "unknown_league", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        except draft_supply.DraftDataError as err:
            return _draft_error(
                503,
                str(err) or "recap_unavailable",
                schema=draft_supply.RECAP_SCHEMA,
                league=league,
            )
        except Exception:  # noqa: BLE001 - 数据供给失败不回退其他联盟或 200 伪造空态
            return _draft_error(
                503, "recap_read_failed", schema=draft_supply.RECAP_SCHEMA, league=league
            )
        return _draft_json(payload, etag, request)

    @app.get("/data/center/draft-reference-2026.json")
    def draft_reference_2026(
        request: Request,
        season: int | None = Query(default=None),
    ) -> Response:
        from src.players import archive_reference

        try:
            payload, etag = archive_reference.load_reference_payload(
                config.root,
                draft_data_dir=config.draft_data_dir,
                site_dir=config.site_dir,
                env_name=config.env_name,
                preview_enabled=config.reference_preview,
                season=season,
                approval_enabled=config.reference_approval,
            )
        except archive_reference.ReferenceDataError as err:
            return _draft_error(
                503, str(err) or "reference_invalid", schema=archive_reference.REFERENCE_SCHEMA
            )
        except Exception:  # noqa: BLE001 - 读取异常不返回任何离线行
            return _draft_error(
                503, "reference_read_failed", schema=archive_reference.REFERENCE_SCHEMA
            )
        # 预览、内部测试批准（state=approved）与所有空态 / 被阻止响应禁止任何缓存（含浏览器与 CDN），
        # 且不返回 ETag 触发 304；仅正式展示状态（state=ok，含正式公开展示批准路径）保留
        # no-cache + ETag 条件请求。撤销批准文件后回到 no-store 空态，旧 If-None-Match 不会命中 304。
        no_store = payload.get("state") != "ok"
        return _draft_json(payload, None if no_store else etag, request, no_store=no_store)

    @app.get("/data/center/draft-snapshot-2027.json")
    def draft_snapshot_2027(
        request: Request,
        league: str | None = Query(default=None),
        source: str | None = Query(default=None),
        scoring: str | None = Query(default=None),
    ) -> Response:
        from src.players import draft_supply

        if league is None or not str(league).strip():
            return _draft_error(400, "missing_league", schema=draft_supply.SNAPSHOT_QUERY_SCHEMA)
        core_paths = _resolve_core_paths(config)
        try:
            payload, etag, status_code = draft_supply.load_snapshot_payload(
                root=config.root,
                db_path=config.db_path,
                env_name=config.env_name,
                league=league,
                source=source,
                scoring=scoring,
                core_roster_path=core_paths["core"],
                previous_core_path=core_paths["previous"],
                base_list_path=core_paths["base_list"],
            )
        except draft_supply.UnknownLeague:
            return _draft_error(
                404,
                "unknown_league",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        except draft_supply.DraftDataError as err:
            return _draft_error(
                503,
                str(err) or "snapshot_unavailable",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        except Exception:  # noqa: BLE001
            return _draft_error(
                503,
                "snapshot_read_failed",
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        if status_code != 200:
            return _draft_error(
                status_code,
                str(payload.get("reason") or "snapshot_unavailable"),
                schema=draft_supply.SNAPSHOT_QUERY_SCHEMA,
                league=league,
            )
        return _draft_json(payload, etag, request)

    @app.get("/data/{slug}/{filename}")
    def data_league_compat(slug: str, filename: str, request: Request) -> Response:
        if not _is_safe_segment(slug) or not _is_safe_segment(filename):
            raise HTTPException(status_code=404, detail="Not found")
        if filename in LEAGUE_DATA_MAP:
            store = _open_store_if_ready(config)
            if store is not None:
                with store:
                    doc = store.get_document(slug, LEAGUE_DATA_MAP[filename])
                if doc is not None:
                    return _doc_response(doc, request)
        fallback = _resolve_runtime_artifact(config, "data", slug, filename)
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/atlas/data/atlas-index.json")
    def atlas_index_compat(request: Request) -> Response:
        store = _open_store_if_ready(config)
        if store is not None:
            with store:
                doc = store.get_atlas_index()
            if doc is not None:
                return _doc_response(doc, request)
        fallback = _safe_static_file(config.site_dir / "atlas" / "data", "atlas-index.json")
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/atlas/data/players-{pos}.json")
    def atlas_pos_compat(pos: str, request: Request) -> Response:
        if not _is_safe_segment(pos):
            raise HTTPException(status_code=404, detail="Not found")
        store = _open_store_if_ready(config)
        if store is not None:
            with store:
                fast_tag = store.get_atlas_position_etag_digest(pos)
                if fast_tag is not None:
                    etag = f'"{fast_tag[1][:16]}"'
                    if _etag_matches(request.headers.get("if-none-match"), etag):
                        return Response(
                            status_code=304,
                            headers={"ETag": etag, "Cache-Control": "no-cache"},
                        )
                raw_pair = store.get_atlas_position_bundle_raw(pos)
            if raw_pair is not None:
                return _raw_json_response(raw_pair[0], raw_pair[1], request)
        fallback = _safe_static_file(
            config.site_dir / "atlas" / "data", f"players-{pos.lower()}.json"
        )
        if fallback is not None:
            return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="Not found")
