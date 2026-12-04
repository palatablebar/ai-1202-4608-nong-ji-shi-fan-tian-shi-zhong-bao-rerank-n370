"""新品探索权重的纯函数计算（与排序 logit 量纲保持一致）。"""

from __future__ import annotations

from typing import Optional

from seedpacket.exploration.contracts import SedExplorationPolicy


def sed_compute_new_variety_exploration_weight(
    is_new_variety: bool,
    *,
    arm: str,
    weighting_enabled: bool,
    policy: Optional[SedExplorationPolicy] = None,
) -> float:
    """仅当候选为新品、请求有效臂为 treatment 且加权未被熔断停止时返回探索权重。

    熔断或对照臂下返回 ``0.0``，调用方据此回退到基线排序，清单本身不受影响。
    """
    if not is_new_variety or not weighting_enabled:
        return 0.0
    if str(arm or "").lower() != "treatment":
        return 0.0
    sed_pol = policy or SedExplorationPolicy()
    return float(sed_pol.new_variety_boost)


def sed_apply_exploration_logit(
    base_logit: float,
    is_new_variety: bool,
    exploration_weight: float,
) -> float:
    """把探索权重叠加到精排 logit（权重非负，熔断后传入 0 即等价基线）。"""
    sed_w = max(0.0, float(exploration_weight or 0.0))
    if is_new_variety and sed_w > 0.0:
        return float(base_logit) + sed_w
    return float(base_logit)
