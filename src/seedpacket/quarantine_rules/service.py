import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.quarantine_rules.contracts import (
    SeedBatchAccessGrant,
    SeedBatchRestrictionRule,
    SeedBatchVisibilitySnapshot,
)
from seedpacket.quarantine_rules.sowing_window import sed_evaluate_visibility


class SeedBatchRestrictionService:
    def __init__(self, sed_conn: sqlite3.Connection) -> None:
        self._sed_conn = sed_conn

    def current_sed_rest_gen(self) -> int:
        sed_row = self._sed_conn.execute(
            "SELECT sed_generation FROM sed_edition_ledger WHERE sed_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(sed_row[0]) if sed_row else 1

    def list_sed_restrictions(self) -> List[SeedBatchRestrictionRule]:
        sed_rows = self._sed_conn.execute(
            "SELECT seed_id, sed_block_reason, sed_win_start, sed_win_end, sed_is_blocked "
            "FROM sed_restriction_rules ORDER BY seed_id ASC, sed_win_start ASC"
        ).fetchall()
        return [
            SeedBatchRestrictionRule(
                seed_id=r[0],
                sed_block_reason=r[1],
                sed_win_start=r[2],
                sed_win_end=r[3],
                sed_is_blocked=bool(r[4]),
            )
            for r in sed_rows
        ]

    def set_sed_restriction(self, sed_payload: Dict[str, Any], sed_at: str) -> Dict[str, Any]:
        sed_tid = str(sed_payload.get("seed_id", sed_payload.get("item_id", ""))).strip()
        sed_rc = str(sed_payload.get("reason", sed_payload.get("reason_code", "SED_MANUAL_HOLD"))).strip()
        sed_ws = str(sed_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        sed_we = str(sed_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        sed_sp = bool(sed_payload.get("suspended", True))
        if not sed_tid or sed_we <= sed_ws:
            raise ValueError("SED_INVALID_RESTRICTION")
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_restriction_rules (seed_id, sed_block_reason, sed_win_start, sed_win_end, sed_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(seed_id, sed_win_start) DO UPDATE SET "
                "sed_block_reason=excluded.sed_block_reason, sed_win_end=excluded.sed_win_end, sed_is_blocked=excluded.sed_is_blocked",
                (sed_tid, sed_rc, sed_ws, sed_we, 1 if sed_sp else 0),
            )
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = sed_generation + 1, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_at, "restriction"),
            )
        return {"seed_id": sed_tid, "suspended": sed_sp, "restriction_generation": self.current_sed_rest_gen()}

    def upsert_sed_grant(self, sed_payload: Dict[str, Any], sed_at: str) -> Dict[str, Any]:
        sed_uid = str(sed_payload.get("user_id", "")).strip()
        sed_ten = str(sed_payload.get("tenant", "")).strip()
        sed_rol = str(sed_payload.get("role", "")).strip()
        sed_ws = str(sed_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        sed_we = str(sed_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        sed_rev = bool(sed_payload.get("revoked", False))
        if not sed_uid or sed_we <= sed_ws:
            raise ValueError("SED_INVALID_GRANT")
        sed_k = f"sed_grant:{sed_uid}"
        sed_doc = json.dumps(
            {"user_id": sed_uid, "tenant": sed_ten, "role": sed_rol, "win_start": sed_ws, "win_end": sed_we, "revoked": sed_rev},
            ensure_ascii=False,
        )
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sed_state_key) DO UPDATE SET sed_state_json=excluded.sed_state_json, sed_updated_at=excluded.sed_updated_at",
                (sed_k, sed_doc, sed_at),
            )
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = sed_generation + 1, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_at, "restriction"),
            )
        return {"user_id": sed_uid, "revoked": sed_rev, "restriction_generation": self.current_sed_rest_gen()}

    def get_sed_grant(self, sed_uid: Optional[str]) -> Optional[SeedBatchAccessGrant]:
        if not sed_uid:
            return None
        sed_row = self._sed_conn.execute(
            "SELECT sed_state_json FROM sed_runtime_state WHERE sed_state_key = ?",
            (f"sed_grant:{sed_uid}",),
        ).fetchone()
        if sed_row is None:
            return None
        sed_d = json.loads(sed_row[0])
        return SeedBatchAccessGrant(
            sed_user_id=str(sed_d["user_id"]),
            sed_tenant=str(sed_d["tenant"]),
            sed_role=str(sed_d["role"]),
            sed_win_start=str(sed_d["win_start"]),
            sed_win_end=str(sed_d["win_end"]),
            sed_revoked=bool(sed_d["revoked"]),
        )

    def evaluate_sed_items(
        self,
        crop_packs: Sequence[SeedBatchCatalogItem],
        sed_at: str,
        sed_uid: Optional[str] = None,
    ) -> SeedBatchVisibilitySnapshot:
        sed_gr = self.get_sed_grant(sed_uid)
        sed_vids, sed_blk, sed_am, sed_mr = sed_evaluate_visibility(
            crop_packs, self.list_sed_restrictions(), sed_at, sed_grant=sed_gr
        )
        return SeedBatchVisibilitySnapshot(
            sed_rest_gen=self.current_sed_rest_gen(),
            sed_visible_ids=tuple(sed_vids),
            sed_blocked=tuple(sed_blk),
            sed_all_masked=sed_am,
            sed_mask_reason=sed_mr,
        )
