import math
from typing import Dict, List, Optional, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.plot_recall.contracts import SeedBatchRecallHit
from seedpacket.soil_moisture_feed.contracts import SeedBatchResolvedSignal
from seedpacket.seasonal_reranker.contracts import SeedBatchExplorationContext, SeedBatchRankedEntry


def sed_stable_softmax(sed_logits: Sequence[float], sed_temp: float = 1.0) -> List[float]:
    if not sed_logits:
        return []
    sed_t = max(1e-6, float(sed_temp))
    sed_sc = [float(x) / sed_t for x in sed_logits]
    sed_pk = max(sed_sc)
    sed_ex = [math.exp(x - sed_pk) for x in sed_sc]
    sed_dn = sum(sed_ex)
    if sed_dn <= 0.0:
        return [1.0 / len(sed_logits) for _ in sed_logits]
    return [v / sed_dn for v in sed_ex]


def sed_hamilton_quota(sed_weights: Dict[str, float], sed_slots: int) -> Dict[str, int]:
    if sed_slots <= 0 or not sed_weights:
        return {}
    sed_tw = sum(max(0.0, v) for v in sed_weights.values())
    if sed_tw <= 0.0:
        sed_ks = sorted(sed_weights)
        sed_base = sed_slots // len(sed_ks)
        sed_rem = sed_slots % len(sed_ks)
        return {k: sed_base + (1 if i < sed_rem else 0) for i, k in enumerate(sed_ks)}
    sed_ex = {k: (max(0.0, v) / sed_tw) * sed_slots for k, v in sed_weights.items()}
    sed_fl = {k: int(math.floor(v)) for k, v in sed_ex.items()}
    sed_left = sed_slots - sum(sed_fl.values())
    sed_rems = sorted(sed_ex.keys(), key=lambda k: (-(sed_ex[k] - sed_fl[k]), k))
    for sed_rk in sed_rems[:sed_left]:
        sed_fl[sed_rk] += 1
    return sed_fl


def sed_exploration_bucket_key(
    crop_pack: SeedBatchCatalogItem,
    sed_ctx: Optional[SeedBatchExplorationContext],
) -> str:
    """配额分桶键：探索加权启用时新品单独进入 ``sed_new_explore`` 桶保底曝光。"""
    if sed_ctx is not None and sed_ctx.active and crop_pack.variety_is_new:
        return "sed_new_explore"
    return crop_pack.crop_family


def sed_select_entries(
    sed_hits: Sequence[SeedBatchRecallHit],
    sed_imap: Dict[str, SeedBatchCatalogItem],
    sed_smap: Dict[str, SeedBatchResolvedSignal],
    sed_limit: int,
    sed_temp: float = 1.25,
    sed_ood_th: float = 0.015,
    sed_exploration: Optional[SeedBatchExplorationContext] = None,
) -> Tuple[List[SeedBatchRankedEntry], Dict[str, int]]:
    # 每条候选记录：(logit, 目录项, 召回命中, 遥测信号, 实际施加的探索权重)
    sed_sc: List[Tuple[float, SeedBatchCatalogItem, SeedBatchRecallHit, SeedBatchResolvedSignal, float]] = []
    for sed_hit in sed_hits:
        crop_pack = sed_imap[sed_hit.seed_id]
        sed_sig = sed_smap[sed_hit.seed_id]
        sed_lg = (sed_hit.sed_rrf * 32.0) + (crop_pack.sed_base_score * 1.4)
        sed_lg += max(-0.5, min(0.5, sed_sig.sed_zscore * 0.2))
        sed_explore_w = 0.0
        if sed_exploration is None:
            # 未提供实验上下文（直接调用旧入口）时保留历史新品冷启加权。
            if crop_pack.variety_is_new:
                sed_lg += 0.35
        elif sed_exploration.active and crop_pack.variety_is_new and sed_exploration.new_variety_boost > 0.0:
            # 仅探索臂且护栏未熔断：给抗逆新品追加探索权重。
            sed_explore_w = float(sed_exploration.new_variety_boost)
            sed_lg += sed_explore_w
        sed_sc.append((sed_lg, crop_pack, sed_hit, sed_sig, sed_explore_w))

    sed_probs = sed_stable_softmax([r[0] for r in sed_sc], sed_temp=sed_temp)
    sed_zw: Dict[str, float] = {}
    for sed_idx, (_, crop_pack, _, _, _) in enumerate(sed_sc):
        sed_bk = sed_exploration_bucket_key(crop_pack, sed_exploration)
        sed_zw[sed_bk] = sed_zw.get(sed_bk, 0.0) + max(0.1, sed_probs[sed_idx])
    sed_tn = min(sed_limit, len(sed_sc))
    sed_qts = sed_hamilton_quota(sed_zw, sed_tn)

    sed_cands = sorted(
        [(sed_probs[i], sed_sc[i][0], sed_sc[i][1], sed_sc[i][2], sed_sc[i][3], sed_sc[i][4]) for i in range(len(sed_sc))],
        key=lambda r: (-r[0], r[2].seed_id),
    )
    sed_chosen: List[SeedBatchRankedEntry] = []
    sed_used_c: Dict[str, int] = {}
    sed_used_id = set()
    sed_entry_arm = sed_exploration.arm if sed_exploration is not None else ""

    for sed_pr, sed_lg, crop_pack, sed_hit, sed_sig, sed_explore_w in sed_cands:
        sed_bk = sed_exploration_bucket_key(crop_pack, sed_exploration)
        if sed_used_c.get(sed_bk, 0) < sed_qts.get(sed_bk, 1) and len(sed_chosen) < sed_tn:
            sed_used_c[sed_bk] = sed_used_c.get(sed_bk, 0) + 1
            sed_used_id.add(crop_pack.seed_id)
            if sed_exploration is not None and sed_exploration.active and crop_pack.variety_is_new:
                sed_dec_reason = "SED_NEW_EXPLORATION_WEIGHTED"
            else:
                sed_dec_reason = "SED_DIVERSITY_QUOTA"
            sed_chosen.append(
                SeedBatchRankedEntry(
                    seed_id=crop_pack.seed_id,
                    variety_title=crop_pack.variety_title,
                    crop_family=crop_pack.crop_family,
                    sed_score=sed_lg,
                    sed_prob=sed_pr,
                    sed_sig_val=sed_sig.sed_canon_val,
                    sed_sig_src=sed_sig.sed_src_kind,
                    sed_fb_reason=sed_sig.sed_fb_reason,
                    sed_dec_reason=sed_dec_reason,
                    sed_ood=(sed_hit.sed_rrf < sed_ood_th),
                    sed_exp_arm=sed_entry_arm,
                    sed_explore_weight=sed_explore_w,
                )
            )
    for sed_pr, sed_lg, crop_pack, sed_hit, sed_sig, sed_explore_w in sed_cands:
        if len(sed_chosen) >= sed_tn:
            break
        if crop_pack.seed_id not in sed_used_id:
            sed_used_id.add(crop_pack.seed_id)
            sed_chosen.append(
                SeedBatchRankedEntry(
                    seed_id=crop_pack.seed_id,
                    variety_title=crop_pack.variety_title,
                    crop_family=crop_pack.crop_family,
                    sed_score=sed_lg,
                    sed_prob=sed_pr,
                    sed_sig_val=sed_sig.sed_canon_val,
                    sed_sig_src=sed_sig.sed_src_kind,
                    sed_fb_reason=sed_sig.sed_fb_reason,
                    sed_dec_reason="SED_OVERFLOW_RANKED",
                    sed_ood=(sed_hit.sed_rrf < sed_ood_th),
                    sed_exp_arm=sed_entry_arm,
                    sed_explore_weight=sed_explore_w,
                )
            )
    return sed_chosen, sed_qts

