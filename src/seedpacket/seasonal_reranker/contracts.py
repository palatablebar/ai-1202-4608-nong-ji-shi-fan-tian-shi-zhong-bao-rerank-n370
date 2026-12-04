from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchExplorationContext:
    """重排阶段使用的新品探索上下文（由 exploration 决策映射而来）。"""

    active: bool = False
    arm: str = ""
    new_variety_boost: float = 0.0


@dataclass(frozen=True)
class SeedBatchRankedEntry:
    seed_id: str
    variety_title: str
    crop_family: str
    sed_score: float
    sed_prob: float
    sed_sig_val: float
    sed_sig_src: str
    sed_fb_reason: str
    sed_dec_reason: str
    sed_ood: bool = False
    sed_exp_arm: str = ""
    sed_quote: str = ""
    sed_qstart: int = -1
    sed_qend: int = -1
    sed_members: Tuple[str, ...] = field(default_factory=tuple)
    sed_explore_weight: float = 0.0

    def serialize_sed_entry(self) -> Dict[str, Any]:
        sed_out: Dict[str, Any] = {
            "seed_id": self.seed_id,
            "title": self.variety_title,
            "crop_family": self.crop_family,
            "final_score": round(self.sed_score, 6),
            "calibrated_prob": round(self.sed_prob, 6),
            "signal": {
                "value": round(self.sed_sig_val, 6),
                "unit": "ratio",
                "source": self.sed_sig_src,
                "fallback_reason": self.sed_fb_reason,
            },
            "decision_reason": self.sed_dec_reason,
            "ood_rejected": self.sed_ood,
        }
        if self.sed_exp_arm:
            sed_out["assigned_arm"] = self.sed_exp_arm
        if self.sed_explore_weight > 0.0:
            sed_out["exploration_weight"] = round(self.sed_explore_weight, 6)
        if self.sed_quote:
            sed_out["citation"] = {
                "quote": self.sed_quote,
                "start": self.sed_qstart,
                "end": self.sed_qend,
            }
        if self.sed_members:
            sed_out["cluster_members"] = list(self.sed_members)
        return sed_out


@dataclass(frozen=True)
class SeedBatchRankingPlan:
    sed_outcome_code: str
    sed_entries: Tuple[SeedBatchRankedEntry, ...] = field(default_factory=tuple)
    sed_quotas: Dict[str, int] = field(default_factory=dict)
    sed_exp_arm: str = ""
    sed_tripped: bool = False
    sed_trip_msg: str = ""
    sed_answer: str = ""
    sed_exploration: Dict[str, Any] = field(default_factory=dict)

    def serialize_sed_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.sed_outcome_code,
            "recommended_varieties": [e.serialize_sed_entry() for e in self.sed_entries],
            "quota_allocation": dict(self.sed_quotas),
            "experiment_arm": self.sed_exp_arm,
            "breaker_tripped": self.sed_tripped,
            "breaker_reason": self.sed_trip_msg,
            "grounded_answer": self.sed_answer,
            "exploration": dict(self.sed_exploration),
        }
