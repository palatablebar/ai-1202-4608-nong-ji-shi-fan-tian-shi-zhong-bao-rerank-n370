"""M8 新品探索加权与分流护栏包：稳定分桶、探索决策、权重计算与服务门面。"""

from seedpacket.exploration.bucketing import (
    sed_assign_station_bucket,
    sed_build_bucket_scope,
    sed_stable_bucket_digest,
    sed_stable_bucket_index,
)
from seedpacket.exploration.contracts import (
    SED_ARM_CONTROL,
    SED_ARM_TREATMENT,
    SED_DEFAULT_BUCKET_SALT,
    SedExplorationDecision,
    SedExplorationPolicy,
    SedStationBucket,
)
from seedpacket.exploration.decision import (
    sed_decision_to_rank_context,
    sed_resolve_exploration_decision,
    sed_summarize_decision,
)
from seedpacket.exploration.service import SeedBatchExplorationService
from seedpacket.exploration.weighting import (
    sed_apply_exploration_logit,
    sed_compute_new_variety_exploration_weight,
)

# 语义别名：部分调用方以「实验臂分配」命名同一确定性分桶入口。
sed_assign_experiment_arm = sed_assign_station_bucket

__all__ = [
    "SED_ARM_CONTROL",
    "SED_ARM_TREATMENT",
    "SED_DEFAULT_BUCKET_SALT",
    "SeedBatchExplorationService",
    "SedExplorationDecision",
    "SedExplorationPolicy",
    "SedStationBucket",
    "sed_apply_exploration_logit",
    "sed_assign_experiment_arm",
    "sed_assign_station_bucket",
    "sed_build_bucket_scope",
    "sed_compute_new_variety_exploration_weight",
    "sed_decision_to_rank_context",
    "sed_resolve_exploration_decision",
    "sed_stable_bucket_digest",
    "sed_stable_bucket_index",
    "sed_summarize_decision",
]
