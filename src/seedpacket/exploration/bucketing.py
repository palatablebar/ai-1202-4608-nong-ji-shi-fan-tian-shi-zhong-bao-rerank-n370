"""推广站×分流层确定性分桶。

使用 SHA-256 稳定哈希（而非进程内随机化的内置 ``hash``），保证同一
``(station_id, layer)`` 在任意进程、任意时间重复申领都落到同一桶；分流层
参与哈希作用域，换层即得到独立的桶映射，互不影响。
"""

from __future__ import annotations

import hashlib
from typing import Optional

from seedpacket.exploration.contracts import (
    SED_ARM_CONTROL,
    SED_ARM_TREATMENT,
    SedExplorationPolicy,
    SedStationBucket,
)


def sed_normalize_identity(sed_value: Optional[str]) -> str:
    """规范化标识：去首尾空白；空值统一为空串。"""
    return str(sed_value or "").strip()


def sed_build_bucket_scope(sed_station_id: str, sed_layer: str) -> str:
    """构造分桶作用域键：层在前、站在后，显式分隔避免拼接歧义。"""
    return f"layer={sed_normalize_identity(sed_layer)}|station={sed_normalize_identity(sed_station_id)}"


def sed_build_bucket_hash_key(sed_station_id: str, sed_layer: str, sed_salt: str) -> str:
    """构造带盐的稳定哈希输入。"""
    return f"{sed_salt}\x1f{sed_build_bucket_scope(sed_station_id, sed_layer)}"


def sed_stable_bucket_digest(
    sed_station_id: str,
    sed_layer: str,
    sed_salt: str = "seedpacket-trial-exploration-v1",
) -> str:
    """返回完整 SHA-256 十六进制摘要（跨进程稳定）。"""
    sed_key = sed_build_bucket_hash_key(sed_station_id, sed_layer, sed_salt)
    return hashlib.sha256(sed_key.encode("utf-8")).hexdigest()


def sed_stable_bucket_index(
    sed_station_id: str,
    sed_layer: str,
    sed_bucket_count: int = 100,
    sed_salt: str = "seedpacket-trial-exploration-v1",
) -> int:
    """把 ``(推广站, 分流层)`` 稳定映射到 ``[0, bucket_count)`` 的桶序号。"""
    sed_count = max(1, int(sed_bucket_count))
    sed_digest = sed_stable_bucket_digest(sed_station_id, sed_layer, sed_salt)
    # 取摘要前 8 字节作为无符号整数，取模得到桶号；相同输入永远相同输出。
    sed_int = int.from_bytes(bytes.fromhex(sed_digest[:16]), byteorder="big", signed=False)
    return sed_int % sed_count


def sed_assign_station_bucket(
    sed_station_id: Optional[str],
    sed_layer: Optional[str],
    sed_policy: Optional[SedExplorationPolicy] = None,
) -> SedStationBucket:
    """计算推广站在指定分流层下的分桶与实验臂。

    无推广站标识的匿名请求不参与实验：固定落 0 号对照桶并标记
    ``identity_present=False``，由决策层关闭新品加权。
    """
    sed_pol = sed_policy or SedExplorationPolicy()
    sed_station = sed_normalize_identity(sed_station_id)
    sed_layer_norm = sed_normalize_identity(sed_layer)
    sed_scope = sed_build_bucket_scope(sed_station, sed_layer_norm)
    sed_digest = sed_stable_bucket_digest(sed_station, sed_layer_norm, sed_pol.hash_salt)

    if not sed_station and not sed_pol.enable_anonymous:
        return SedStationBucket(
            station_id=sed_station,
            layer=sed_layer_norm,
            scope_key=sed_scope,
            hash_digest=sed_digest,
            bucket_index=0,
            bucket_count=int(sed_pol.bucket_count),
            treatment_bucket_count=int(sed_pol.treatment_bucket_count),
            arm=SED_ARM_CONTROL,
            identity_present=False,
        )

    sed_idx = sed_stable_bucket_index(
        sed_station,
        sed_layer_norm,
        sed_pol.bucket_count,
        sed_pol.hash_salt,
    )
    sed_arm = (
        SED_ARM_TREATMENT
        if sed_idx < int(sed_pol.treatment_bucket_count)
        else SED_ARM_CONTROL
    )
    return SedStationBucket(
        station_id=sed_station,
        layer=sed_layer_norm,
        scope_key=sed_scope,
        hash_digest=sed_digest,
        bucket_index=sed_idx,
        bucket_count=int(sed_pol.bucket_count),
        treatment_bucket_count=int(sed_pol.treatment_bucket_count),
        arm=sed_arm,
        identity_present=bool(sed_station),
    )
