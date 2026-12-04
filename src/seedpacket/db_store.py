"""农技示范田试种包重排 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_SED_DB_REL = Path("data/seedpacket_ledger.sqlite3")
SED_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_sed_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 SEEDPACKET_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("SEEDPACKET_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_SED_DB_REL


def _build_sed_schema_statements() -> Tuple[str, ...]:
    """构造农技示范田试种包重排所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS sed_edition_ledger (
            sed_domain_slot TEXT PRIMARY KEY,
            sed_generation INTEGER NOT NULL,
            sed_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_lexicon_rules (
            sed_rule_id TEXT PRIMARY KEY,
            sed_alias_src TEXT NOT NULL,
            sed_canon_dst TEXT NOT NULL,
            sed_rule_prio INTEGER NOT NULL,
            sed_equiv_grp TEXT NOT NULL,
            sed_eff_start TEXT NOT NULL,
            sed_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_active_varieties (
            seed_id TEXT PRIMARY KEY,
            variety_title TEXT NOT NULL,
            crop_family TEXT NOT NULL,
            variety_code TEXT NOT NULL,
            variety_tags_json TEXT NOT NULL,
            germination_rate REAL NOT NULL,
            sed_base_score REAL NOT NULL,
            variety_exp_pos INTEGER NOT NULL,
            variety_is_new INTEGER NOT NULL,
            sed_win_start TEXT NOT NULL,
            sed_win_end TEXT NOT NULL,
            variety_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_staged_varieties (
            sed_batch_id TEXT NOT NULL,
            seed_id TEXT NOT NULL,
            sed_snapshot_json TEXT NOT NULL,
            sed_updated_at TEXT NOT NULL,
            PRIMARY KEY (sed_batch_id, seed_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_catalog_snapshots (
            sed_generation INTEGER PRIMARY KEY,
            sed_source_action TEXT NOT NULL,
            sed_updated_at TEXT NOT NULL,
            sed_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_restriction_rules (
            seed_id TEXT NOT NULL,
            sed_block_reason TEXT NOT NULL,
            sed_win_start TEXT NOT NULL,
            sed_win_end TEXT NOT NULL,
            sed_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (seed_id, sed_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_telemetry_feed (
            seed_id TEXT NOT NULL,
            sed_obs_val REAL NOT NULL,
            sed_obs_unit TEXT NOT NULL,
            sed_schema_ver TEXT NOT NULL,
            sed_sampled_at TEXT NOT NULL,
            sed_arrived_at TEXT NOT NULL,
            sed_exp_arm TEXT NOT NULL,
            sed_arm_impr INTEGER NOT NULL,
            sed_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_issued_receipts (
            sed_receipt_id TEXT PRIMARY KEY,
            sed_issued_at TEXT NOT NULL,
            sed_query_text TEXT NOT NULL,
            sed_outcome_code TEXT NOT NULL,
            sed_editions_json TEXT NOT NULL,
            sed_edition_digest TEXT NOT NULL,
            sed_result_ids_json TEXT NOT NULL,
            sed_feedback_cnt INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sed_runtime_state (
            sed_state_key TEXT PRIMARY KEY,
            sed_state_json TEXT NOT NULL,
            sed_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_sed_tel_item ON sed_telemetry_feed (seed_id, sed_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_sed_rest_item ON sed_restriction_rules (seed_id, sed_is_blocked)",
    )


class AgronomyLedger:
    """管理农技示范田试种包重排的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.sed_db_path = Path(db_path)
        self.sed_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._sed_conn: sqlite3.Connection = sqlite3.connect(
            str(self.sed_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._sed_conn.execute("PRAGMA journal_mode=WAL")
        self._sed_conn.execute("PRAGMA synchronous=NORMAL")
        self._sed_conn.execute("PRAGMA foreign_keys=ON")
        self._sed_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_sed_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._sed_conn

    def initialize_sed_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._sed_conn:
            for ddl_sql in _build_sed_schema_statements():
                self._sed_conn.execute(ddl_sql)
            for slot_name in SED_EDITION_SLOTS:
                self._sed_conn.execute(
                    "INSERT OR IGNORE INTO sed_edition_ledger (sed_domain_slot, sed_generation, sed_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def fetch_sed_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "sed_lexicon_rules",
            "varieties": "sed_active_varieties",
            "staged_rows": "sed_staged_varieties",
            "snapshots": "sed_catalog_snapshots",
            "restrictions": "sed_restriction_rules",
            "telemetry_points": "sed_telemetry_feed",
            "receipts": "sed_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._sed_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_sed_journal_mode(self) -> str:
        row = self._sed_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._sed_conn is not None:
            self._sed_conn.close()
