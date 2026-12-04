"""M8 新品探索分流契约：推广站×分流层稳定分桶、探索策略与决策快照。

业务背景：县域示范田推广抗逆新品时，试种查询链路需要按「推广站 + 分流层」
做确定性分桶——同一推广站在同一分流层的多次申领必须落入同一分桶，换层则
重新独立计算。只有落在探索臂（treatment）且护栏未熔断时，才给新品追加探索
权重；熔断后推荐清单照常产出，仅停止新品加权，有效臂回退为 control。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from seedpacket.soil_moisture_feed.contracts import SeedBatchGuardrailSummary


SED_ARM_CONTROL = "control"
SED_ARM_TREATMENT = "treatment"

#: 稳定哈希盐值：升级盐值会重新切分流量，默认与台账世代解耦、保持跨进程一致。
SED_DEFAULT_BUCKET_SALT = "seedpacket-trial-exploration-v1"


@dataclass(frozen=True)
class SedExplorationPolicy:
    """探索分流与新品加权的系统判定参数（何时越界、给多少权重由系统统一配置）。"""

    #: 分桶总数（0..bucket_count-1），桶内再按 treatment_share 映射到探索臂。
    bucket_count: int = 100
    #: 探索臂（新品加权）占比，其余桶落入对照臂。
    treatment_share: float = 0.5
    #: 稳定分桶哈希盐。
    hash_salt: str = SED_DEFAULT_BUCKET_SALT
    #: 探索臂下新品在精排 logit 上追加的探索权重（与既有冷启量纲一致）。
    new_variety_boost: float = 0.35
    #: 无推广站标识（匿名查询）时不参与实验分流，一律按对照臂基线排序。
    enable_anonymous: bool = False

    def __post_init__(self) -> None:
        if int(self.bucket_count) <= 0:
            raise ValueError("SED_INVALID_BUCKET_COUNT")
        if not 0.0 <= float(self.treatment_share) <= 1.0:
            raise ValueError("SED_INVALID_TREATMENT_SHARE")
        if float(self.new_variety_boost) < 0.0:
            raise ValueError("SED_INVALID_EXPLORATION_BOOST")

    @property
    def treatment_bucket_count(self) -> int:
        """落入探索臂的桶数量（四舍五入到整数桶，保证配比可复现）。"""
        return max(0, min(int(self.bucket_count), round(float(self.treatment_share) * int(self.bucket_count))))

    def serialize_sed_policy(self) -> Dict[str, Any]:
        return {
            "bucket_count": int(self.bucket_count),
            "treatment_share": round(float(self.treatment_share), 6),
            "treatment_buckets": self.treatment_bucket_count,
            "hash_salt": self.hash_salt,
            "new_variety_boost": round(float(self.new_variety_boost), 6),
            "enable_anonymous": bool(self.enable_anonymous),
        }


@dataclass(frozen=True)
class SedStationBucket:
    """单个「推广站 × 分流层」的确定性分桶结果。"""

    station_id: str
    layer: str
    scope_key: str
    hash_digest: str
    bucket_index: int
    bucket_count: int
    treatment_bucket_count: int
    arm: str
    identity_present: bool

    def serialize_sed_bucket(self) -> Dict[str, Any]:
        return {
            "station_id": self.station_id,
            "layer": self.layer,
            "bucket_scope": self.scope_key,
            "bucket_hash": self.hash_digest[:16],
            "bucket_index": int(self.bucket_index),
            "bucket_count": int(self.bucket_count),
            "treatment_bucket_count": int(self.treatment_bucket_count),
            "assigned_arm": self.arm,
            "identity_present": bool(self.identity_present),
        }


@dataclass(frozen=True)
class SedExplorationDecision:
    """一次试种查询的探索决策：分桶、有效臂、加权开关与熔断上下文。"""

    bucket: SedStationBucket
    effective_arm: str
    weighting_enabled: bool
    boost_weight: float
    breaker_tripped: bool
    breaker_source: str
    breaker_reason: str
    guardrail: SeedBatchGuardrailSummary = field(default_factory=SeedBatchGuardrailSummary)
    policy: SedExplorationPolicy = field(default_factory=SedExplorationPolicy)
    evaluated_at: str = ""

    def serialize_sed_exploration(self) -> Dict[str, Any]:
        return {
            **self.bucket.serialize_sed_bucket(),
            "assigned_arm": self.bucket.arm,
            "effective_arm": self.effective_arm,
            "weighting_enabled": bool(self.weighting_enabled),
            "new_variety_boost": round(float(self.boost_weight), 6),
            "breaker_tripped": bool(self.breaker_tripped),
            "breaker_source": self.breaker_source,
            "breaker_reason": self.breaker_reason,
            "evaluated_at": self.evaluated_at,
            "policy": self.policy.serialize_sed_policy(),
            "guardrail": self.guardrail.serialize_sed_guardrail(),
        }
