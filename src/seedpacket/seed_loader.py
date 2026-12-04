"""农技示范田试种包重排基线样例数据与脏场景数据装载器。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_SED_SEED_REL = Path("sample_data/baseline_seed.json")
DEFAULT_SED_DIRTY_REL = Path("sample_data/dirty_scenario.json")


def locate_sed_asset(rel_path: Path) -> Path:
    """从当前工作目录或包上级目录定位样例 JSON 文件。"""
    if rel_path.is_file():
        return rel_path
    pkg_root = Path(__file__).resolve().parents[2]
    candidate = pkg_root / rel_path
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"SED_ASSET_NOT_FOUND:{rel_path}")


def load_sed_dirty_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    """读取脏数据演练包（含脏查询、零结果查询与含坏行的暂存批次）。"""
    target = Path(path) if path is not None else locate_sed_asset(DEFAULT_SED_DIRTY_REL)
    return json.loads(target.read_text(encoding="utf-8"))


def _seed_sed_is_populated(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(1) FROM sed_active_varieties").fetchone()
    return bool(row and int(row[0]) > 0)


def load_sed_baseline_seed(
    conn: sqlite3.Connection,
    seed_path: Optional[Path] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """幂等装载农技示范田试种包重排基线词典、主目录、限制项、授权与遥测读数。"""
    if _seed_sed_is_populated(conn) and not force:
        cat_cnt = int(conn.execute("SELECT COUNT(1) FROM sed_active_varieties").fetchone()[0])
        return {"seeded": False, "reason": "already_populated", "varieties_count": cat_cnt}

    target = Path(seed_path) if seed_path is not None else locate_sed_asset(DEFAULT_SED_SEED_REL)
    payload = json.loads(target.read_text(encoding="utf-8"))
    init_at = str(payload.get("seeded_at", "2026-12-01T00:00:00Z"))

    with conn:
        if force:
            for tbl in (
                "sed_lexicon_rules",
                "sed_active_varieties",
                "sed_staged_varieties",
                "sed_catalog_snapshots",
                "sed_restriction_rules",
                "sed_telemetry_feed",
                "sed_issued_receipts",
                "sed_runtime_state",
            ):
                conn.execute(f"DELETE FROM {tbl}")
            for slot in ("lexicon", "catalog", "restriction", "telemetry"):
                conn.execute(
                    "INSERT OR REPLACE INTO sed_edition_ledger (sed_domain_slot, sed_generation, sed_updated_at) VALUES (?, ?, ?)",
                    (slot, 1, init_at),
                )

        for rule in payload.get("lexicon", []):
            conn.execute(
                "INSERT OR REPLACE INTO sed_lexicon_rules "
                "(sed_rule_id, sed_alias_src, sed_canon_dst, sed_rule_prio, sed_equiv_grp, sed_eff_start, sed_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(rule["rule_id"]),
                    str(rule["source"]),
                    str(rule["canonical"]),
                    int(rule.get("priority", 10)),
                    str(rule.get("equiv_group", "")),
                    str(rule.get("eff_start", "2026-01-01T00:00:00Z")),
                    str(rule.get("eff_end", "2027-01-01T00:00:00Z")),
                ),
            )

        snapshot_items = []
        for row in payload.get("items", []):
            extra = dict(row.get("extra_meta", {}))
            tags = list(row.get("tags", []))
            conn.execute(
                "INSERT OR REPLACE INTO sed_active_varieties "
                "(seed_id, variety_title, crop_family, variety_code, variety_tags_json, germination_rate, "
                "sed_base_score, variety_exp_pos, variety_is_new, sed_win_start, sed_win_end, variety_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(row["item_id"]),
                    str(row["title"]),
                    str(row["zone"]),
                    str(row["code"]),
                    json.dumps(tags, ensure_ascii=False),
                    float(row["base_metric"]),
                    float(row["base_score"]),
                    int(row.get("exposure_pos", 1)),
                    1 if row.get("is_new", False) else 0,
                    str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            snapshot_items.append(
                {
                    "seed_id": str(row["item_id"]),
                    "title": str(row["title"]),
                    "crop_family": str(row["zone"]),
                    "spec_code": str(row["code"]),
                    "tags": tags,
                    "germination_rate": float(row["base_metric"]),
                    "sed_base_score": float(row["base_score"]),
                    "exposure_pos": int(row.get("exposure_pos", 1)),
                    "is_new": bool(row.get("is_new", False)),
                    "window_start": str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    "window_end": str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    "extra_meta": extra,
                }
            )

        conn.execute(
            "INSERT OR REPLACE INTO sed_catalog_snapshots (sed_generation, sed_source_action, sed_updated_at, sed_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (1, "seed_baseline", init_at, json.dumps(snapshot_items, ensure_ascii=False)),
        )

        for rest in payload.get("restrictions", []):
            conn.execute(
                "INSERT OR REPLACE INTO sed_restriction_rules "
                "(seed_id, sed_block_reason, sed_win_start, sed_win_end, sed_is_blocked) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    str(rest["item_id"]),
                    str(rest.get("reason", "SED_HOLD")),
                    str(rest.get("win_start", "2026-01-01T00:00:00Z")),
                    str(rest.get("win_end", "2027-01-01T00:00:00Z")),
                    1 if rest.get("suspended", True) else 0,
                ),
            )

        for grant in payload.get("grants", []):
            uid = str(grant["user_id"]).strip()
            if uid:
                conn.execute(
                    "INSERT OR REPLACE INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) "
                    "VALUES (?, ?, ?)",
                    (f"sed_grant:{uid}", json.dumps(grant, ensure_ascii=False), init_at),
                )

        for pt in payload.get("telemetry", []):
            conn.execute(
                "INSERT INTO sed_telemetry_feed "
                "(seed_id, sed_obs_val, sed_obs_unit, sed_schema_ver, sed_sampled_at, sed_arrived_at, "
                "sed_exp_arm, sed_arm_impr, sed_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(pt["item_id"]),
                    float(pt["value"]),
                    str(pt.get("unit", "ratio")),
                    str(pt.get("schema_ver", "v2")),
                    str(pt.get("sampled_at", init_at)),
                    str(pt.get("ingested_at", init_at)),
                    str(pt.get("arm", "")),
                    int(pt.get("exposures", 0)),
                    int(pt.get("failures", 0)),
                ),
            )

        conn.execute(
            "INSERT OR REPLACE INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?)",
            ("sed_telemetry_schema", "v2", init_at),
        )

    return {
        "seeded": True,
        "lexicon_count": len(payload.get("lexicon", [])),
        "varieties_count": len(payload.get("items", [])),
        "restriction_count": len(payload.get("restrictions", [])),
        "telemetry_count": len(payload.get("telemetry", [])),
        "grant_count": len(payload.get("grants", [])),
    }
