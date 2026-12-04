"""探索决策：分桶结果 × 时点护栏 × 持久化熔断开关 → 本次查询的有效臂与加权开关。

熔断语义（与业务约定严格对齐）：

* 护栏只使用申领时点 ``at`` 之前**已到达**的观测（到达时间与采样时间均不晚于
  ``at``），晚到记录不会让更早的申领提前停试；
* 样本失衡（SRM 卡方越界）或处理臂失败率越界才判定护栏触发；
* 触发（或人工熔断开关打开）后，推荐清单照常产出，只是新品探索加权停止，
  有效臂回退为 ``control``。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from seedpacket.exploration.bucketing import sed_assign_station_bucket
from seedpacket.exploration.contracts import (
    SED_ARM_CONTROL,
    SedExplorationDecision,
    SedExplorationPolicy,
)
from seedpacket.soil_moisture_feed.contracts import SeedBatchGuardrailSummary


def sed_resolve_exploration_decision(
    *,
    sed_station_id: str = "",
    sed_layer: str = "",
    sed_guardrail: Optional[SeedBatchGuardrailSummary] = None,
    sed_persisted_tripped: bool = False,
    sed_persisted_reason: str = "",
    sed_policy: Optional[SedExplorationPolicy] = None,
    sed_at: str = "",
) -> SedExplorationDecision:
    """汇总分桶、护栏与熔断开关，产出本次查询的探索决策快照。"""
    sed_pol = sed_policy or SedExplorationPolicy()
    sed_grd = sed_guardrail or SeedBatchGuardrailSummary()
    sed_bucket = sed_assign_station_bucket(sed_station_id, sed_layer, sed_pol)

    sed_guardrail_tripped = bool(getattr(sed_grd, "sed_breached", False))
    sed_tripped = bool(sed_persisted_tripped or sed_guardrail_tripped)

    if sed_persisted_tripped and sed_guardrail_tripped:
        sed_source = "breaker_and_guardrail"
    elif sed_persisted_tripped:
        sed_source = "manual_breaker_switch"
    elif sed_guardrail_tripped:
        sed_source = "point_in_time_guardrail"
    else:
        sed_source = "none"

    sed_reasons = []
    if sed_persisted_tripped:
        sed_reasons.append(str(sed_persisted_reason or "SED_MANUAL_BREAKER_OPEN"))
    if sed_guardrail_tripped:
        sed_reasons.append(str(sed_grd.sed_breach_msg or "SED_GUARDRAIL_BREACH"))
    sed_reason = " | ".join(r for r in sed_reasons if r)

    # 只有「有推广站身份 + 确定性落在探索臂 + 熔断未打开」时才施加新品探索权重。
    sed_weighting = bool(
        sed_bucket.identity_present
        and sed_bucket.arm == "treatment"
        and not sed_tripped
    )
    if sed_tripped or not sed_bucket.identity_present:
        sed_effective_arm = SED_ARM_CONTROL
    else:
        sed_effective_arm = sed_bucket.arm

    sed_boost = float(sed_pol.new_variety_boost) if sed_weighting else 0.0

    return SedExplorationDecision(
        bucket=sed_bucket,
        effective_arm=sed_effective_arm,
        weighting_enabled=sed_weighting,
        boost_weight=sed_boost,
        breaker_tripped=sed_tripped,
        breaker_source=sed_source,
        breaker_reason=sed_reason,
        guardrail=sed_grd,
        policy=sed_pol,
        evaluated_at=str(sed_at or ""),
    )


def sed_decision_to_rank_context(sed_decision: SedExplorationDecision):
    """把决策转换为重排器使用的轻量上下文。"""
    from seedpacket.seasonal_reranker.contracts import SeedBatchExplorationContext

    return SeedBatchExplorationContext(
        active=bool(sed_decision.weighting_enabled),
        arm=sed_decision.effective_arm,
        new_variety_boost=float(sed_decision.boost_weight),
    )


def sed_summarize_decision(sed_decision: SedExplorationDecision) -> Dict[str, Any]:
    """决策的 JSON 摘要（供日志/运维快速核对）。"""
    return sed_decision.serialize_sed_exploration()
