import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.plot_recall.contracts import SeedBatchRecallResult
from seedpacket.soil_moisture_feed.contracts import SeedBatchSignalBundle
from seedpacket.seasonal_reranker.contracts import SeedBatchRankingPlan
from seedpacket.seasonal_reranker.quota_diversity import sed_select_entries


class SeedBatchRankerService:
    def __init__(self, sed_conn: Optional[sqlite3.Connection] = None) -> None:
        self._sed_conn = sed_conn

    def is_sed_breaker_tripped(self) -> bool:
        if self._sed_conn is None:
            return False
        sed_row = self._sed_conn.execute(
            "SELECT sed_state_json FROM sed_runtime_state WHERE sed_state_key = ?",
            ("sed_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(sed_row[0]).get("tripped", False)) if sed_row else False

    def trip_sed_breaker(self, sed_rsn: str, sed_at: str) -> Dict[str, Any]:
        if self._sed_conn is None:
            return {"tripped": True, "reason": sed_rsn}
        sed_doc = json.dumps({"tripped": True, "reason": sed_rsn}, ensure_ascii=False)
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sed_state_key) DO UPDATE SET sed_state_json=excluded.sed_state_json, sed_updated_at=excluded.sed_updated_at",
                ("sed_experiment_breaker", sed_doc, sed_at),
            )
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = sed_generation + 1, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_at, "restriction"),
            )
        return {"tripped": True, "reason": sed_rsn}

    def reset_sed_breaker(self, sed_at: str) -> Dict[str, Any]:
        if self._sed_conn is None:
            return {"tripped": False}
        sed_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sed_state_key) DO UPDATE SET sed_state_json=excluded.sed_state_json, sed_updated_at=excluded.sed_updated_at",
                ("sed_experiment_breaker", sed_doc, sed_at),
            )
        return {"tripped": False}

    def rank_sed_candidates(
        self,
        sed_rec: SeedBatchRecallResult,
        crop_packs: Sequence[SeedBatchCatalogItem],
        sed_bundle: SeedBatchSignalBundle,
        sed_limit: int = 5,
        sed_subj: str = "",
        sed_layer: str = "",
        sed_at: str = "2026-12-02T10:00:00Z",
    ) -> SeedBatchRankingPlan:
        if not sed_rec.sed_hits:
            sed_ref = "SED_REFUSED_NO_AUTHORIZED_EVIDENCE" if "diversity" == "dialog_rag" else ""
            return SeedBatchRankingPlan(sed_outcome_code=sed_rec.sed_status, sed_entries=(), sed_answer=sed_ref)
        sed_imap = {it.seed_id: it for it in crop_packs}
        sed_ents, sed_qts = sed_select_entries(sed_rec.sed_hits, sed_imap, sed_bundle.sed_signals, sed_limit=sed_limit)
        return SeedBatchRankingPlan(sed_outcome_code=sed_rec.sed_status, sed_entries=tuple(sed_ents), sed_quotas=sed_qts)
