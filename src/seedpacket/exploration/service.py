"""M8 新品探索服务：把稳定分桶、时点护栏与持久化熔断开关汇总为探索决策。

供管道、HTTP/CLI 与外部测试统一调用；重排链路内部直接使用
:func:`seedpacket.exploration.decision.sed_resolve_exploration_decision`。
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from seedpacket.exploration.contracts import (
    SedExplorationDecision,
    SedExplorationPolicy,
    SedStationBucket,
)
from seedpacket.exploration.bucketing import sed_assign_station_bucket
from seedpacket.exploration.decision import sed_resolve_exploration_decision
from seedpacket.soil_moisture_feed.contracts import SeedBatchGuardrailSummary
from seedpacket.soil_moisture_feed.field_sensors import sed_compute_srm_guardrail
from seedpacket.soil_moisture_feed.service import SeedBatchTelemetryService


def _sed_read_breaker_state(sed_conn: Optional[sqlite3.Connection]) -> Dict[str, Any]:
    """延迟导入重排服务以避免 exploration ↔ seasonal_reranker 包级循环导入。"""
    from seedpacket.seasonal_reranker.service import SeedBatchRankerService

    return SeedBatchRankerService(sed_conn).read_sed_breaker_state()


class SeedBatchExplorationService:
    """推广站分层分桶与探索护栏的只读判定服务（熔断开关状态来自运行时台账）。"""

    def __init__(
        self,
        sed_conn: Optional[sqlite3.Connection] = None,
        sed_policy: Optional[SedExplorationPolicy] = None,
    ) -> None:
        self._sed_conn = sed_conn
        self._sed_policy = sed_policy or SedExplorationPolicy()

    @property
    def sed_policy(self) -> SedExplorationPolicy:
        return self._sed_policy

    def assign_bucket(self, station_id: str, layer: str) -> SedStationBucket:
        """同一推广站在同一分流层稳定落桶，换层另算。"""
        return sed_assign_station_bucket(station_id, layer, self._sed_policy)

    def read_point_in_time_guardrail(self, sed_at: str) -> SeedBatchGuardrailSummary:
        """读取申领时点已到齐观测并计算 SRM/失败率护栏摘要。"""
        if self._sed_conn is None:
            return sed_compute_srm_guardrail((), sed_at)
        readings = SeedBatchTelemetryService(self._sed_conn).list_sed_points()
        return sed_compute_srm_guardrail(readings, sed_at)

    def resolve_decision(
        self,
        station_id: str = "",
        layer: str = "",
        at: str = "2026-12-02T10:00:00Z",
        guardrail: Optional[SeedBatchGuardrailSummary] = None,
    ) -> SedExplorationDecision:
        """汇总分桶、时点护栏与人工熔断开关，产出本次查询的探索决策。"""
        sed_grd = guardrail if guardrail is not None else self.read_point_in_time_guardrail(at)
        sed_state = _sed_read_breaker_state(self._sed_conn)
        return sed_resolve_exploration_decision(
            sed_station_id=station_id,
            sed_layer=layer,
            sed_guardrail=sed_grd,
            sed_persisted_tripped=bool(sed_state["tripped"]),
            sed_persisted_reason=str(sed_state["reason"]),
            sed_policy=self._sed_policy,
            sed_at=at,
        )

    def serialize_decision(
        self,
        station_id: str = "",
        layer: str = "",
        at: str = "2026-12-02T10:00:00Z",
        guardrail: Optional[SeedBatchGuardrailSummary] = None,
    ) -> Dict[str, Any]:
        return self.resolve_decision(station_id, layer, at, guardrail).serialize_sed_exploration()
