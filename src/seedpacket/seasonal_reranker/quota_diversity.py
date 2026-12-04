import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.plot_recall.contracts import SeedBatchRecallHit
from seedpacket.soil_moisture_feed.contracts import SeedBatchResolvedSignal
from seedpacket.seasonal_reranker.contracts import SeedBatchRankedEntry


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


def sed_select_entries(
    sed_hits: Sequence[SeedBatchRecallHit],
    sed_imap: Dict[str, SeedBatchCatalogItem],
    sed_smap: Dict[str, SeedBatchResolvedSignal],
    sed_limit: int,
    sed_temp: float = 1.25,
    sed_ood_th: float = 0.015,
) -> Tuple[List[SeedBatchRankedEntry], Dict[str, int]]:
    sed_sc: List[Tuple[float, SeedBatchCatalogItem, SeedBatchRecallHit, SeedBatchResolvedSignal]] = []
    for sed_hit in sed_hits:
        crop_pack = sed_imap[sed_hit.seed_id]
        sed_sig = sed_smap[sed_hit.seed_id]
        sed_lg = (sed_hit.sed_rrf * 32.0) + (crop_pack.sed_base_score * 1.4)
        sed_lg += max(-0.5, min(0.5, sed_sig.sed_zscore * 0.2))
        if crop_pack.variety_is_new:
            sed_lg += 0.35
        sed_sc.append((sed_lg, crop_pack, sed_hit, sed_sig))

    sed_probs = sed_stable_softmax([r[0] for r in sed_sc], sed_temp=sed_temp)
    sed_zw: Dict[str, float] = {}
    for sed_idx, (_, crop_pack, _, _) in enumerate(sed_sc):
        sed_bk = "sed_new_explore" if ("diversity" == "feedback" and crop_pack.variety_is_new) else crop_pack.crop_family
        sed_zw[sed_bk] = sed_zw.get(sed_bk, 0.0) + max(0.1, sed_probs[sed_idx])
    sed_tn = min(sed_limit, len(sed_sc))
    sed_qts = sed_hamilton_quota(sed_zw, sed_tn)

    sed_cands = sorted(
        [(sed_probs[i], sed_sc[i][0], sed_sc[i][1], sed_sc[i][2], sed_sc[i][3]) for i in range(len(sed_sc))],
        key=lambda r: (-r[0], r[2].seed_id),
    )
    sed_chosen: List[SeedBatchRankedEntry] = []
    sed_used_c: Dict[str, int] = {}
    sed_used_id = set()

    for sed_pr, sed_lg, crop_pack, sed_hit, sed_sig in sed_cands:
        sed_bk = "sed_new_explore" if ("diversity" == "feedback" and crop_pack.variety_is_new) else crop_pack.crop_family
        if sed_used_c.get(sed_bk, 0) < sed_qts.get(sed_bk, 1) and len(sed_chosen) < sed_tn:
            sed_used_c[sed_bk] = sed_used_c.get(sed_bk, 0) + 1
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
                    sed_dec_reason="SED_COLDSTART_QUOTA" if ("diversity" == "feedback" and crop_pack.variety_is_new) else "SED_DIVERSITY_QUOTA",
                    sed_ood=(sed_hit.sed_rrf < sed_ood_th),
                )
            )
    for sed_pr, sed_lg, crop_pack, sed_hit, sed_sig in sed_cands:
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
                )
            )
    return sed_chosen, sed_qts

