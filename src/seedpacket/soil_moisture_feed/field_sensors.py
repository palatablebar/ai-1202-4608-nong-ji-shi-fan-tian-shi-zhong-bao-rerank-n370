from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.soil_moisture_feed.contracts import (
    SeedBatchGuardrailSummary,
    SeedBatchResolvedSignal,
    SeedBatchTelemetryPoint,
)

_SED_PRI_UNIT = "ratio"
_SED_ALT_UNIT = "pct"
_SED_ALT_SCALE = Decimal("0.0100000000")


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


def sed_compute_srm_guardrail(
    sed_readings: Sequence[SeedBatchTelemetryPoint],
    sed_at: str,
) -> SeedBatchGuardrailSummary:
    _ = (sed_readings, sed_at)
    return SeedBatchGuardrailSummary()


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
