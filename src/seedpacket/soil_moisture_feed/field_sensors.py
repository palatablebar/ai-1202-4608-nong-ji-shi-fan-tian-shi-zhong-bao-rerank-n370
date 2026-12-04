from datetime import datetime
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.soil_moisture_feed.contracts import (
    SeedBatchGuardrailSummary,
    SeedBatchResolvedSignal,
    SeedBatchTelemetryPoint,
)

_SED_PRI_UNIT = "ratio"
_SED_ALT_UNIT = "pct"
_SED_ALT_SCALE = Decimal("0.0100000000")

#: 护栏臂名归一化别名：台账与试验埋点可能使用的不同写法统一到 control/treatment。
_SED_ARM_ALIASES: Dict[str, str] = {
    "control": "control",
    "ctrl": "control",
    "c": "control",
    "base": "control",
    "对照": "control",
    "对照组": "control",
    "treatment": "treatment",
    "treat": "treatment",
    "trt": "treatment",
    "t": "treatment",
    "test": "treatment",
    "experiment": "treatment",
    "explore": "treatment",
    "exploration": "treatment",
    "new": "treatment",
    "实验": "treatment",
    "探索": "treatment",
    "试验组": "treatment",
}


@dataclass(frozen=True)
class SedGuardrailPolicy:
    """护栏越界判定参数（系统统一判断何时熔断，兼顾出苗保底与小样本新品）。"""

    #: SRM 卡方检验中对照组的期望流量占比（默认 50/50 分流）。
    expected_control_share: float = 0.5
    #: SRM 触发所需的最小臂曝光总量（低于该样本量不做失衡判定，避免小样本误报）。
    srm_min_total_exposures: int = 20
    #: df=1 卡方临界值：3.841 对应单侧 alpha=0.05，6.635 对应 alpha=0.01。
    srm_chi2_critical: float = 3.841458820694124
    #: 处理臂失败率上限（对应出苗保底地板，默认 20% 失败 / 80% 出苗）。
    fail_rate_max: float = 0.20
    #: 失败率判定所需的最小处理臂曝光量（小样本优质新品不因几次偶发失败被熔断）。
    fail_min_exposures: int = 20

    def serialize_sed_guardrail_policy(self) -> Dict[str, Any]:
        return {
            "expected_control_share": float(self.expected_control_share),
            "srm_min_total_exposures": int(self.srm_min_total_exposures),
            "srm_chi2_critical": float(self.srm_chi2_critical),
            "fail_rate_max": float(self.fail_rate_max),
            "fail_min_exposures": int(self.fail_min_exposures),
        }


def sed_normalize_experiment_arm(sed_arm: str) -> str:
    """把埋点臂名归一化为 ``control`` / ``treatment``；无法识别返回空串。"""
    sed_key = str(sed_arm or "").strip().lower()
    return _SED_ARM_ALIASES.get(sed_key, "")


def sed_chi2_srm_statistic(sed_ctrl_n: int, sed_trt_n: int, sed_ctrl_share: float = 0.5) -> float:
    """两臂流量配比的皮尔逊卡方统计量（df=1）。"""
    sed_total = int(sed_ctrl_n) + int(sed_trt_n)
    if sed_total <= 0:
        return 0.0
    sed_pc = max(1e-9, min(1.0 - 1e-9, float(sed_ctrl_share)))
    sed_ec = sed_total * sed_pc
    sed_et = sed_total * (1.0 - sed_pc)
    if sed_ec <= 0.0 or sed_et <= 0.0:
        return 0.0
    return (float(sed_ctrl_n) - sed_ec) ** 2 / sed_ec + (float(sed_trt_n) - sed_et) ** 2 / sed_et


def sed_chi2_survival_df1(sed_chi2: float) -> float:
    """df=1 卡方分布的上侧概率 p = erfc(sqrt(chi2/2))。"""
    if sed_chi2 <= 0.0:
        return 1.0
    return math.erfc(math.sqrt(max(0.0, float(sed_chi2)) / 2.0))


def sed_eligible_guardrail_points(
    sed_readings: Sequence[SeedBatchTelemetryPoint],
    sed_at: str,
) -> List[SeedBatchTelemetryPoint]:
    """只保留申领时点已到齐的观测：采样时间与到达时间均不晚于 ``sed_at``。

    晚到记录（采样虽早但到达晚，或采样本身在申领之后）一律排除，保证晚到
    数据不能提前触发熔断。
    """
    sed_out: List[SeedBatchTelemetryPoint] = []
    for sed_obs in sed_readings:
        if sed_obs.sed_sampled_at <= sed_at and sed_obs.sed_arrived_at <= sed_at:
            sed_out.append(sed_obs)
    return sed_out


def sed_compute_srm_guardrail(
    sed_readings: Sequence[SeedBatchTelemetryPoint],
    sed_at: str,
    sed_policy: Optional[SedGuardrailPolicy] = None,
) -> SeedBatchGuardrailSummary:
    """基于申领时点已到齐的臂级观测计算 SRM 失衡与处理臂失败率护栏摘要。

    判定规则（系统统一阈值，见 :class:`SedGuardrailPolicy`）：

    * 样本总量达到下限且卡方统计量越过临界值 → ``SED_GUARDRAIL_SRM_BREACH``；
    * 处理臂曝光达到下限且失败率严格越界 → ``SED_GUARDRAIL_FAILURE_RATE_BREACH``；
    * 样本不足时只观测不熔断，避免误杀小样本优质新品。
    """
    sed_pol = sed_policy or SedGuardrailPolicy()
    sed_visible = sed_eligible_guardrail_points(sed_readings, sed_at)

    sed_ctrl_n = 0
    sed_trt_n = 0
    sed_ctrl_fail = 0
    sed_trt_fail = 0
    for sed_obs in sed_visible:
        sed_arm = sed_normalize_experiment_arm(sed_obs.sed_exp_arm)
        if sed_arm == "control":
            sed_ctrl_n += max(0, int(sed_obs.sed_arm_impr))
            sed_ctrl_fail += max(0, int(sed_obs.sed_arm_fail))
        elif sed_arm == "treatment":
            sed_trt_n += max(0, int(sed_obs.sed_arm_impr))
            sed_trt_fail += max(0, int(sed_obs.sed_arm_fail))

    sed_total_n = sed_ctrl_n + sed_trt_n
    sed_chi2 = sed_chi2_srm_statistic(sed_ctrl_n, sed_trt_n, sed_pol.expected_control_share)
    sed_p_value = sed_chi2_survival_df1(sed_chi2)
    sed_fail_rate = (sed_trt_fail / float(sed_trt_n)) if sed_trt_n > 0 else 0.0

    sed_codes: List[str] = []
    sed_messages: List[str] = []

    if sed_total_n >= int(sed_pol.srm_min_total_exposures) and sed_chi2 >= float(sed_pol.srm_chi2_critical):
        sed_codes.append("SED_GUARDRAIL_SRM_BREACH")
        sed_messages.append(
            f"SRM流量配比失衡 chi2={sed_chi2:.3f}(p={sed_p_value:.4f}) "
            f"control={sed_ctrl_n}/treatment={sed_trt_n} "
            f"expected_control_share={sed_pol.expected_control_share:.2f}"
        )

    if sed_trt_n >= int(sed_pol.fail_min_exposures) and sed_fail_rate > float(sed_pol.fail_rate_max):
        sed_codes.append("SED_GUARDRAIL_FAILURE_RATE_BREACH")
        sed_messages.append(
            f"处理臂失败率越界 fail_rate={sed_fail_rate:.4f}>"
            f"{float(sed_pol.fail_rate_max):.2f} (failures={sed_trt_fail}/exposures={sed_trt_n})"
        )

    return SeedBatchGuardrailSummary(
        sed_ctrl_n=sed_ctrl_n,
        sed_trt_n=sed_trt_n,
        sed_trt_fail=sed_trt_fail,
        sed_chi2=round(sed_chi2, 6),
        sed_fail_rate=round(sed_fail_rate, 6),
        sed_breached=bool(sed_codes),
        sed_breach_msg="; ".join(sed_messages),
        sed_ctrl_fail=sed_ctrl_fail,
        sed_chi2_p=round(sed_p_value, 6),
        sed_breach_codes=tuple(sed_codes),
        sed_evaluated_at=sed_at,
        sed_visible_points=len(sed_visible),
        sed_policy_snapshot=sed_pol.serialize_sed_guardrail_policy(),
    )



def sed_convert_to_canonical_unit(sed_val: float, sed_unit: str) -> Tuple[float, str]:
    sed_cu = sed_unit.strip()
    sed_dv = Decimal(str(sed_val))
    if sed_cu == _SED_PRI_UNIT:
        sed_q = sed_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(sed_q), _SED_PRI_UNIT
    if sed_cu == _SED_ALT_UNIT:
        sed_c = (sed_dv * _SED_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(sed_c), _SED_PRI_UNIT
    raise ValueError(f"SED_UNSUPPORTED_UNIT: {sed_cu}")


def sed_welford_standardize(sed_vals: Dict[str, float], sed_eps: float = 1e-9) -> Dict[str, float]:
    if not sed_vals:
        return {}
    sed_keys = sorted(sed_vals)
    sed_n = 0
    sed_mu = 0.0
    sed_m2 = 0.0
    for sed_k in sed_keys:
        sed_x = float(sed_vals[sed_k])
        sed_n += 1
        sed_d1 = sed_x - sed_mu
        sed_mu += sed_d1 / sed_n
        sed_d2 = sed_x - sed_mu
        sed_m2 += sed_d1 * sed_d2
    sed_var = max(0.0, sed_m2 / sed_n)
    sed_den = math.sqrt(sed_var + sed_eps)
    return {sed_k: (float(sed_vals[sed_k]) - sed_mu) / sed_den for sed_k in sed_keys}


def sed_time_decay(sed_samp_iso: str, sed_at: str, sed_hl_h: float = 24.0) -> float:
    sed_t0 = datetime.fromisoformat(sed_samp_iso.replace("Z", "+00:00"))
    sed_t1 = datetime.fromisoformat(sed_at.replace("Z", "+00:00"))
    sed_age = max(0.0, (sed_t1 - sed_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * sed_age / max(1.0, sed_hl_h))


def sed_resolve_point_in_time_signals(
    crop_packs: Sequence[SeedBatchCatalogItem],
    sed_readings: Sequence[SeedBatchTelemetryPoint],
    sed_at: str,
) -> Dict[str, SeedBatchResolvedSignal]:
    sed_latest: Dict[str, SeedBatchTelemetryPoint] = {}
    sed_late = set()
    for sed_obs in sed_readings:
        if sed_obs.sed_sampled_at <= sed_at and sed_obs.sed_arrived_at <= sed_at:
            sed_prev = sed_latest.get(sed_obs.seed_id)
            if sed_prev is None or (sed_obs.sed_sampled_at, sed_obs.sed_arrived_at) >= (sed_prev.sed_sampled_at, sed_prev.sed_arrived_at):
                sed_latest[sed_obs.seed_id] = sed_obs
        else:
            sed_late.add(sed_obs.seed_id)

    sed_nums: Dict[str, float] = {}
    sed_st: Dict[str, Tuple[str, str, str, float]] = {}
    for crop_pack in sorted(crop_packs, key=lambda x: x.seed_id):
        sed_obs = sed_latest.get(crop_pack.seed_id)
        if sed_obs is not None:
            try:
                sed_cv, _ = sed_convert_to_canonical_unit(sed_obs.sed_obs_val, sed_obs.sed_obs_unit)
                sed_dc = sed_time_decay(sed_obs.sed_sampled_at, sed_at)
                sed_nums[crop_pack.seed_id] = sed_cv
                sed_st[crop_pack.seed_id] = ("telemetry_live", sed_obs.sed_schema_ver, "", sed_dc)
                continue
            except ValueError:
                pass
        sed_fbr = "SED_TELEMETRY_LATE_FALLBACK" if crop_pack.seed_id in sed_late else "SED_CATALOG_NOMINAL_FALLBACK"
        sed_nums[crop_pack.seed_id] = float(crop_pack.germination_rate)
        sed_st[crop_pack.seed_id] = ("catalog_fallback", "nominal", sed_fbr, 1.0)

    sed_zmap = sed_welford_standardize(sed_nums)
    sed_res: Dict[str, SeedBatchResolvedSignal] = {}
    for sed_iid in sorted(sed_nums):
        sed_sk, sed_sv, sed_fb, sed_dc = sed_st[sed_iid]
        sed_res[sed_iid] = SeedBatchResolvedSignal(
            seed_id=sed_iid,
            sed_canon_val=sed_nums[sed_iid],
            sed_obs_unit=_SED_PRI_UNIT,
            sed_zscore=sed_zmap.get(sed_iid, 0.0),
            sed_src_kind=sed_sk,
            sed_schema_ver=sed_sv,
            sed_fb_reason=sed_fb,
            sed_decay=sed_dc,
        )
    return sed_res
