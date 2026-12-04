from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchTelemetryPoint:
    seed_id: str
    sed_obs_val: float
    sed_obs_unit: str
    sed_schema_ver: str
    sed_sampled_at: str
    sed_arrived_at: str
    sed_exp_arm: str = ""
    sed_arm_impr: int = 0
    sed_arm_fail: int = 0

    def serialize_sed_point(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "raw_value": self.sed_obs_val,
            "unit": self.sed_obs_unit,
            "schema_ver": self.sed_schema_ver,
            "sampled_at": self.sed_sampled_at,
            "ingested_at": self.sed_arrived_at,
            "arm": self.sed_exp_arm,
            "exposures": self.sed_arm_impr,
            "failures": self.sed_arm_fail,
        }


@dataclass(frozen=True)
class SeedBatchResolvedSignal:
    seed_id: str
    sed_canon_val: float
    sed_obs_unit: str
    sed_zscore: float
    sed_src_kind: str
    sed_schema_ver: str
    sed_fb_reason: str = ""
    sed_decay: float = 1.0

    def serialize_sed_signal(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "canonical_value": round(self.sed_canon_val, 6),
            "unit": self.sed_obs_unit,
            "z_score": round(self.sed_zscore, 6),
            "source_kind": self.sed_src_kind,
            "schema_ver": self.sed_schema_ver,
            "fallback_reason": self.sed_fb_reason,
            "decay_factor": round(self.sed_decay, 6),
        }


@dataclass(frozen=True)
class SeedBatchGuardrailSummary:
    sed_ctrl_n: int = 0
    sed_trt_n: int = 0
    sed_trt_fail: int = 0
    sed_chi2: float = 0.0
    sed_fail_rate: float = 0.0
    sed_breached: bool = False
    sed_breach_msg: str = ""
    # 以下为 M8 时点护栏的可观测扩展字段（均有默认值，旧构造方式保持兼容）。
    sed_ctrl_fail: int = 0
    sed_chi2_p: float = 1.0
    sed_breach_codes: Tuple[str, ...] = field(default_factory=tuple)
    sed_evaluated_at: str = ""
    sed_visible_points: int = 0
    sed_policy_snapshot: Dict[str, Any] = field(default_factory=dict)

    def serialize_sed_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.sed_ctrl_n,
            "treatment_exposures": self.sed_trt_n,
            "treatment_failures": self.sed_trt_fail,
            "control_failures": self.sed_ctrl_fail,
            "srm_chi2": round(self.sed_chi2, 6),
            "srm_p_value": round(self.sed_chi2_p, 6),
            "failure_rate": round(self.sed_fail_rate, 6),
            "breached": self.sed_breached,
            "breach_reason": self.sed_breach_msg,
            "breach_codes": list(self.sed_breach_codes),
            "evaluated_at": self.sed_evaluated_at,
            "visible_observations": self.sed_visible_points,
            "policy": dict(self.sed_policy_snapshot),
        }


@dataclass(frozen=True)
class SeedBatchSignalBundle:
    sed_tel_gen: int
    sed_active_schema: str
    sed_signals: Dict[str, SeedBatchResolvedSignal] = field(default_factory=dict)
    sed_guardrail: SeedBatchGuardrailSummary = field(default_factory=SeedBatchGuardrailSummary)

    def serialize_sed_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.sed_tel_gen,
            "active_schema": self.sed_active_schema,
            "signals": {k: v.serialize_sed_signal() for k, v in sorted(self.sed_signals.items())},
            "guardrail": self.sed_guardrail.serialize_sed_guardrail(),
        }
