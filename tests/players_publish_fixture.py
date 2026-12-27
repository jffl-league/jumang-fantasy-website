"""WB-04S.2 测试夹具：合成小规模多联盟工作区（零真实名册 / 零私人缓存 / 零联网）。

所有队名、经理名与球员名均为合成占位；parquet 由测试在临时目录生成，
不读取 `_pbp_cache/players.parquet` 或仓库真实快照。固定数量仅对应本合成夹具。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

LEAGUE_IDS = {"alpha": 101, "beta": 102, "gamma": 103}
DEFAULT_SYNCED_AT = "2026-12-16T00:00:00Z"
PARQUET_NAME = "players.parquet"


def parquet_rows(season: int) -> list[dict[str, Any]]:
    return [
        {
            "gsis_id": "00-0000001",
            "espn_id": "1001",
            "display_name": "Synthetic Alpha QB",
            "position": "QB",
            "position_group": "QB",
            "ngs_position": "QB",
            "latest_team": "CIN",
            "status": "ACT",
            "last_season": season,
        },
        {
            "gsis_id": "00-0000009",
            "espn_id": "2001",
            "display_name": "Synthetic Base RB",
            "position": "RB",
            "position_group": "RB",
            "ngs_position": "RB",
            "latest_team": "BAL",
            "status": "ACT",
            "last_season": season,
        },
    ]


def write_parquet(path: Path, rows: list[dict[str, Any]]) -> Path:
    import pyarrow as pa  # type: ignore[import-untyped]
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    columns = [
        "gsis_id",
        "espn_id",
        "display_name",
        "position",
        "position_group",
        "ngs_position",
        "latest_team",
        "status",
        "last_season",
    ]
    normalized = [{column: row.get(column) for column in columns} for row in rows]
    schema = pa.schema(
        [
            ("gsis_id", pa.string()),
            ("espn_id", pa.string()),
            ("display_name", pa.string()),
            ("position", pa.string()),
            ("position_group", pa.string()),
            ("ngs_position", pa.string()),
            ("latest_team", pa.string()),
            ("status", pa.string()),
            ("last_season", pa.int64()),
        ]
    )
    table = pa.Table.from_pylist(normalized, schema=schema)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_workspace(
    base: Path,
    *,
    season: int = 2026,
    week: int = 15,
    atlas_weeks: list[int] | None = None,
    synced_at: str = DEFAULT_SYNCED_AT,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Path]:
    """构造合成仓库、图鉴、三个联盟名册快照、players.parquet 与独立运行目录。"""
    repo = base / "repo"
    _write_json(
        repo / "config" / "league.json",
        {
            "defaultLeague": "alpha",
            "defaultSeason": season,
            "leagues": ["alpha", "beta", "gamma"],
        },
    )
    for slug, league_id in LEAGUE_IDS.items():
        _write_json(
            repo / "config" / "leagues" / f"{slug}.json",
            {
                "slug": slug,
                "name": f"{slug} Synthetic League",
                "defaultLeagueId": league_id,
                "syncEnabled": True,
            },
        )

    _write_json(
        repo / "preview-fusion" / "atlas" / "data" / "atlas-index.json",
        {
            "schemaVersion": "wb04a-test-atlas-1",
            "season": season,
            "weeksReg": list(atlas_weeks if atlas_weeks is not None else range(1, week + 1)),
            "defaultLeague": "alpha",
            "roster": [
                {
                    "id": "00-0000001",
                    "name": "Synthetic Alpha QB",
                    "pos": "QB",
                    "rawPos": "QB",
                    "team": "CIN",
                    "espnId": "1001",
                    "rank": 1,
                },
                {
                    "id": "00-0000002",
                    "name": "Synthetic Beta WR",
                    "pos": "WR",
                    "rawPos": "WR",
                    "team": "BUF",
                    "espnId": "1002",
                    "rank": 2,
                },
            ],
        },
    )

    for slug in LEAGUE_IDS:
        team_name = f"Zeta Secret Team {slug}"
        manager_name = f"Zeta Secret Manager {slug}"
        roster_rows = [
            {
                "id": 1001,
                "name": "Synthetic Alpha QB",
                "position": "QB",
                "nflTeam": "CIN",
                "slotId": 0,
                "slot": "QB",
                "group": "starter",
                "injuryStatus": "ACTIVE",
                "projected": 10.0,
                "points": None,
            },
            {
                "id": 1002,
                "name": "Synthetic Beta WR",
                "position": "WR",
                "nflTeam": "BUF",
                "slotId": 1,
                "slot": "WR",
                "group": "starter",
                "injuryStatus": "ACTIVE",
                "projected": 9.0,
                "points": None,
            },
            {
                "id": 2001,
                "name": "Synthetic Base RB",
                "position": "RB",
                "nflTeam": "BAL",
                "slotId": 2,
                "slot": "RB",
                "group": "starter",
                "injuryStatus": "ACTIVE",
                "projected": 8.0,
                "points": None,
            },
            {
                "id": -16004,
                "name": "Synthetic D/ST",
                "position": "D/ST",
                "nflTeam": "CIN",
                "slotId": 20,
                "slot": "BE",
                "group": "bench",
                "injuryStatus": "ACTIVE",
                "projected": 5.0,
                "points": None,
            },
        ]
        snapshot_path = (
            repo / "preview-fusion" / "data" / "league.json"
            if slug == "alpha"
            else repo / "preview-fusion" / "data" / slug / "league.json"
        )
        _write_json(
            snapshot_path,
            {
                "schemaVersion": "test-league-1",
                "leagueId": LEAGUE_IDS[slug],
                "leagueName": f"{slug} Synthetic League",
                "season": season,
                "week": week,
                "syncedAt": synced_at,
                "teams": [
                    {
                        "id": 1,
                        "name": team_name,
                        "managers": [{"name": manager_name}],
                        "roster": roster_rows,
                    }
                ],
            },
        )

    parquet_path = write_parquet(base / PARQUET_NAME, rows or parquet_rows(season))
    runtime_dev = base / "runtime" / "dev"
    runtime_prod = base / "runtime" / "prod"
    return {
        "repo": repo,
        "site": repo / "preview-fusion",
        "runtime": runtime_dev,
        "runtime_prod": runtime_prod,
        "parquet": parquet_path,
    }


def snapshot_paths(repo: Path) -> list[Path]:
    return [
        repo / "preview-fusion" / "data" / "league.json",
        repo / "preview-fusion" / "data" / "beta" / "league.json",
        repo / "preview-fusion" / "data" / "gamma" / "league.json",
    ]


def atlas_path(repo: Path) -> Path:
    return repo / "preview-fusion" / "atlas" / "data" / "atlas-index.json"


def patch_json(path: Path, **updates: Any) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc.update(updates)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def patch_snapshots(repo: Path, **updates: Any) -> None:
    for path in snapshot_paths(repo):
        patch_json(path, **updates)


def asgi_get(
    app: Any,
    url_path: str,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(url_path)
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()
    ]
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode("latin-1"),
        "query_string": parsed.query.encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8765),
    }
    sent_request = False
    status_code = 500
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def _run() -> None:
        done = asyncio.Event()

        async def receive() -> dict[str, Any]:
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                for k, v in message.get("headers", []):
                    resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if chunk:
                    body_chunks.append(chunk)
                if not message.get("more_body", False):
                    done.set()

        await app(scope, receive, send)

    asyncio.run(_run())
    return status_code, resp_headers, b"".join(body_chunks)


def make_app(repo: Path, site: Path, base_list_dir: Path | None) -> Any:
    from src.server.app import ServerConfig, create_app

    config = ServerConfig(
        root=repo,
        db_path=repo / "no-such.db",
        site_dir=site,
        env_name="dev",
        default_league="alpha",
        base_list_dir=base_list_dir,
    )
    return create_app(config)
