import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.plot_recall.contracts import SeedBatchRecallResult
from seedpacket.soil_moisture_feed.contracts import SeedBatchSignalBundle
from seedpacket.seasonal_reranker.contracts import SeedBatchRankingPlan
from seedpacket.seasonal_reranker.quota_diversity import sed_select_entries
from seedpacket.exploration.contracts import SedExplorationPolicy
from seedpacket.exploration.decision import (
    sed_decision_to_rank_context,
    sed_resolve_exploration_decision,
)


class SeedBatchRankerService:
    def __init__(self, sed_conn: Optional[sqlite3.Connection] = None) -> None:
        self._sed_conn = sed_conn

    def read_sed_breaker_state(self) -> Dict[str, Any]:
        """读取持久化熔断开关（人工 trip/reset）的完整状态。"""
        if self._sed_conn is None:
            return {"tripped": False, "reason": "", "updated_at": ""}
        sed_row = self._sed_conn.execute(
            "SELECT sed_state_json, sed_updated_at FROM sed_runtime_state WHERE sed_state_key = ?",
            ("sed_experiment_breaker",),
        ).fetchone()
        if sed_row is None:
            return {"tripped": False, "reason": "", "updated_at": ""}
        try:
            sed_doc = json.loads(sed_row[0])
        except (TypeError, json.JSONDecodeError):
            sed_doc = {}
        return {
            "tripped": bool(sed_doc.get("tripped", False)),
            "reason": str(sed_doc.get("reason", "")),
            "updated_at": str(sed_row[1] or ""),
        }

    def is_sed_breaker_tripped(self) -> bool:
        return bool(self.read_sed_breaker_state()["tripped"])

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
        sed_station: str = "",
        sed_policy: Optional[SedExplorationPolicy] = None,
    ) -> SeedBatchRankingPlan:
        """执行配额重排并叠加「推广站×分流层」新品探索权重与时点护栏熔断。"""
        sed_breaker_state = self.read_sed_breaker_state()
        sed_decision = sed_resolve_exploration_decision(
            sed_station_id=sed_station or sed_subj,
            sed_layer=sed_layer,
            sed_guardrail=sed_bundle.sed_guardrail,
            sed_persisted_tripped=sed_breaker_state["tripped"],
            sed_persisted_reason=sed_breaker_state["reason"],
            sed_policy=sed_policy,
            sed_at=sed_at,
        )
        sed_ctx = sed_decision_to_rank_context(sed_decision)
        sed_exploration_data = sed_decision.serialize_sed_exploration()

        if not sed_rec.sed_hits:
            sed_ref = "SED_REFUSED_NO_AUTHORIZED_EVIDENCE" if "diversity" == "dialog_rag" else ""
            return SeedBatchRankingPlan(
                sed_outcome_code=sed_rec.sed_status,
                sed_entries=(),
                sed_answer=sed_ref,
                sed_exp_arm=sed_decision.effective_arm,
                sed_tripped=sed_decision.breaker_tripped,
                sed_trip_msg=sed_decision.breaker_reason,
                sed_exploration=sed_exploration_data,
            )

        sed_imap = {it.seed_id: it for it in crop_packs}
        sed_ents, sed_qts = sed_select_entries(
            sed_rec.sed_hits,
            sed_imap,
            sed_bundle.sed_signals,
            sed_limit=sed_limit,
            sed_exploration=sed_ctx,
        )
        return SeedBatchRankingPlan(
            sed_outcome_code=sed_rec.sed_status,
            sed_entries=tuple(sed_ents),
            sed_quotas=sed_qts,
            sed_exp_arm=sed_decision.effective_arm,
            sed_tripped=sed_decision.breaker_tripped,
            sed_trip_msg=sed_decision.breaker_reason,
            sed_exploration=sed_exploration_data,
        )
