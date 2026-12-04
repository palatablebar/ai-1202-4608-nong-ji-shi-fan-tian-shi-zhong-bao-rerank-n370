import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from seedpacket.crop_normalizer.contracts import SeedBatchParsedQuery
from seedpacket.quarantine_rules.contracts import SeedBatchVisibilitySnapshot
from seedpacket.seasonal_reranker.contracts import SeedBatchRankingPlan
from seedpacket.trial_manifest.contracts import SeedBatchEditionVector, SeedBatchReceiptCheck, TrialManifest
from seedpacket.trial_manifest.seed_receipt import (
    sed_atomic_write_json,
    sed_build_receipt_id,
    sed_compare_editions,
    sed_compute_edition_digest,
)


class SeedBatchStaleReceiptError(RuntimeError):
    def __init__(self, sed_chk: SeedBatchReceiptCheck) -> None:
        super().__init__(sed_chk.sed_block_reason)
        self.sed_check = sed_chk


class SeedBatchAuditService:
    def __init__(self, sed_conn: sqlite3.Connection) -> None:
        self._sed_conn = sed_conn

    def read_sed_editions(self) -> SeedBatchEditionVector:
        sed_rows = self._sed_conn.execute("SELECT sed_domain_slot, sed_generation FROM sed_edition_ledger").fetchall()
        sed_vals = {str(sl): int(gn) for sl, gn in sed_rows}
        return SeedBatchEditionVector(
            sed_lex_g=sed_vals.get("lexicon", 1),
            sed_cat_g=sed_vals.get("catalog", 1),
            sed_res_g=sed_vals.get("restriction", 1),
            sed_tel_g=sed_vals.get("telemetry", 1),
        )

    def issue_sed_receipt(
        self,
        sed_parsed: SeedBatchParsedQuery,
        sed_vis: SeedBatchVisibilitySnapshot,
        sed_plan: SeedBatchRankingPlan,
        sed_cat_gen: int,
        sed_tel_gen: int,
        sed_at: str,
        sed_export: Optional[Path] = None,
    ) -> TrialManifest:
        sed_editions = SeedBatchEditionVector(
            sed_lex_g=sed_parsed.sed_lex_gen,
            sed_cat_g=sed_cat_gen,
            sed_res_g=sed_vis.sed_rest_gen,
            sed_tel_g=sed_tel_gen,
        )
        sed_iids = tuple(e.seed_id for e in sed_plan.sed_entries)
        sed_dig = sed_compute_edition_digest(sed_editions, sed_iids, sed_plan.sed_outcome_code)
        sed_rid = sed_build_receipt_id(sed_at, sed_parsed.variety_query, sed_dig)
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT OR REPLACE INTO sed_issued_receipts "
                "(sed_receipt_id, sed_issued_at, sed_query_text, sed_outcome_code, sed_editions_json, sed_edition_digest, sed_result_ids_json, sed_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT sed_feedback_cnt FROM sed_issued_receipts WHERE sed_receipt_id = ?), 0))",
                (
                    sed_rid,
                    sed_at,
                    sed_parsed.variety_query,
                    sed_plan.sed_outcome_code,
                    json.dumps(sed_editions.serialize_sed_editions(), sort_keys=True),
                    sed_dig,
                    json.dumps(list(sed_iids), ensure_ascii=False),
                    sed_rid,
                ),
            )
        sed_slip = TrialManifest(
            sed_receipt_id=sed_rid,
            sed_issued_at=sed_at,
            sed_query_text=sed_parsed.variety_query,
            sed_outcome_code=sed_plan.sed_outcome_code,
            sed_editions=sed_editions,
            sed_edition_digest=sed_dig,
            sed_item_ids=sed_iids,
            sed_feedback_cnt=0,
        )
        if sed_export is not None:
            sed_atomic_write_json(sed_export, sed_slip.serialize_sed_receipt())
        return sed_slip

    def load_sed_receipt(self, sed_receipt_id: str) -> Optional[TrialManifest]:
        sed_row = self._sed_conn.execute(
            "SELECT sed_receipt_id, sed_issued_at, sed_query_text, sed_outcome_code, sed_editions_json, sed_edition_digest, sed_result_ids_json, sed_feedback_cnt "
            "FROM sed_issued_receipts WHERE sed_receipt_id = ?",
            (sed_receipt_id,),
        ).fetchone()
        if sed_row is None:
            return None
        sed_ed = json.loads(sed_row[4])
        return TrialManifest(
            sed_receipt_id=sed_row[0],
            sed_issued_at=sed_row[1],
            sed_query_text=sed_row[2],
            sed_outcome_code=sed_row[3],
            sed_editions=SeedBatchEditionVector(
                sed_lex_g=int(sed_ed["lexicon"]),
                sed_cat_g=int(sed_ed["catalog"]),
                sed_res_g=int(sed_ed["restriction"]),
                sed_tel_g=int(sed_ed["telemetry"]),
            ),
            sed_edition_digest=sed_row[5],
            sed_item_ids=tuple(json.loads(sed_row[6])),
            sed_feedback_cnt=int(sed_row[7]),
        )

    def verify_sed_receipt(self, sed_receipt_id: str) -> SeedBatchReceiptCheck:
        sed_slip = self.load_sed_receipt(sed_receipt_id)
        if sed_slip is None:
            return SeedBatchReceiptCheck(sed_receipt_id=sed_receipt_id, sed_valid=False, sed_block_reason="SED_RECEIPT_NOT_FOUND")
        sed_live = self.read_sed_editions()
        return sed_compare_editions(sed_receipt_id, sed_slip.sed_editions, sed_live)

    def submit_sed_feedback(self, sed_receipt_id: str, sed_note: str, sed_at: str) -> Dict[str, Any]:
        sed_chk = self.verify_sed_receipt(sed_receipt_id)
        if not sed_chk.sed_valid:
            raise SeedBatchStaleReceiptError(sed_chk)
        with self._sed_conn:
            self._sed_conn.execute(
                "UPDATE sed_issued_receipts SET sed_feedback_cnt = sed_feedback_cnt + 1 WHERE sed_receipt_id = ?",
                (sed_receipt_id,),
            )
            self._sed_conn.execute(
                "INSERT INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sed_state_key) DO UPDATE SET sed_state_json=excluded.sed_state_json, sed_updated_at=excluded.sed_updated_at",
                (f"sed_fb:{sed_receipt_id}", json.dumps({"note": sed_note, "at": sed_at}, ensure_ascii=False), sed_at),
            )
        sed_upd = self.load_sed_receipt(sed_receipt_id)
        return {
            "receipt_id": sed_receipt_id,
            "accepted": True,
            "feedback_count": sed_upd.sed_feedback_cnt if sed_upd else 1,
            "live_editions": sed_chk.sed_live_ed,
        }
