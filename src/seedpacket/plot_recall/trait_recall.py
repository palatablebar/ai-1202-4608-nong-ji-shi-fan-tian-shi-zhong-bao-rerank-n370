import math
import re
from typing import Dict, List, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.plot_recall.contracts import SeedBatchRecallHit, SeedBatchRecallResult

_SED_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def sed_doc_tokens(crop_pack: SeedBatchCatalogItem) -> List[str]:
    sed_pass = str(crop_pack.sed_meta.get("passage", ""))
    sed_comb = f"{crop_pack.variety_title} {crop_pack.variety_code} {' '.join(crop_pack.sed_tags)} {sed_pass}".lower()
    sed_base = _SED_DOC_TOK_RE.findall(sed_comb)
    sed_pcs = list(sed_base)
    for sed_tk in sed_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in sed_tk) and len(sed_tk) >= 2:
            for sed_bi in range(len(sed_tk) - 1):
                sed_pcs.append(sed_tk[sed_bi:sed_bi + 2])
    return sed_pcs


def sed_query_subterms(sed_terms: Sequence[str]) -> List[str]:
    sed_out: List[str] = []
    sed_seen = set()
    for sed_tm in sed_terms:
        sed_cl = sed_tm.lower().strip()
        if sed_cl and sed_cl not in sed_seen:
            sed_seen.add(sed_cl)
            sed_out.append(sed_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in sed_cl) and len(sed_cl) >= 2:
            for sed_bi in range(len(sed_cl) - 1):
                sed_bg = sed_cl[sed_bi:sed_bi + 2]
                if sed_bg not in sed_seen:
                    sed_seen.add(sed_bg)
                    sed_out.append(sed_bg)
    return sed_out


def sed_bm25_scores(
    crop_packs: Sequence[SeedBatchCatalogItem],
    sed_qterms: Sequence[str],
    sed_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    sed_ndocs = len(crop_packs)
    if sed_ndocs == 0:
        return {}, {}
    sed_exp_q = sed_query_subterms(sed_qterms)
    sed_tok_map = {it.seed_id: sed_doc_tokens(it) for it in crop_packs}
    sed_avg = sum(len(t) for t in sed_tok_map.values()) / float(sed_ndocs)
    if sed_avg <= 0.0:
        return {}, {}
    sed_df: Dict[str, int] = {}
    for sed_tlist in sed_tok_map.values():
        for sed_ut in set(sed_tlist):
            sed_df[sed_ut] = sed_df.get(sed_ut, 0) + 1

    sed_scores: Dict[str, float] = {}
    sed_m_map: Dict[str, Tuple[str, ...]] = {}
    for crop_pack in crop_packs:
        sed_dtoks = sed_tok_map[crop_pack.seed_id]
        sed_dlen = len(sed_dtoks)
        sed_tf: Dict[str, int] = {}
        for sed_t in sed_dtoks:
            sed_tf[sed_t] = sed_tf.get(sed_t, 0) + 1
        sed_tot = 0.0
        sed_matched: List[str] = []
        sed_blob = f"{crop_pack.variety_title} {crop_pack.variety_code} {' '.join(crop_pack.sed_tags)} {crop_pack.sed_meta.get('passage', '')}".lower()
        for sed_qt in sed_exp_q:
            sed_fr = sed_tf.get(sed_qt, 0)
            if sed_fr == 0 and sed_qt in sed_blob:
                sed_fr = 1
            if sed_fr > 0:
                sed_matched.append(sed_qt)
                sed_dfv = sed_df.get(sed_qt, 1)
                sed_idf = math.log(1.0 + (sed_ndocs - sed_dfv + 0.5) / (sed_dfv + 0.5))
                sed_den = sed_fr + 1.5 * (0.25 + 0.75 * (sed_dlen / sed_avg))
                sed_tot += sed_idf * (sed_fr * 2.5) / sed_den
        if sed_tot > 0.0:
            sed_scores[crop_pack.seed_id] = sed_tot * sed_bscale
            sed_m_map[crop_pack.seed_id] = tuple(sorted(set(sed_matched)))
    return sed_scores, sed_m_map


def sed_secondary_channel_score(
    crop_pack: SeedBatchCatalogItem,
    sed_qterms: Sequence[str],
    sed_tzone: str,
    sed_sscale: float = 1.0,
) -> Tuple[float, str]:
    sed_cl = crop_pack.variety_code.lower()
    sed_tt = " ".join(crop_pack.sed_tags).lower()
    sed_ph = 0.50 if any(t and (t in sed_cl or sed_cl.startswith(t)) for t in sed_qterms) else 0.0
    sed_th = sum(1 for t in sed_qterms if t and t in sed_tt)
    sed_co = sed_th / float(max(1, len(sed_qterms)))
    sed_zb = 0.35 if (sed_tzone and crop_pack.crop_family == sed_tzone) else 0.0
    return (sed_ph + 0.5 * sed_co + sed_zb) * sed_sscale, "sed_diversity_channel"


def sed_ips_weight(sed_exp_pos: int) -> float:
    sed_p = max(1, int(sed_exp_pos))
    sed_prop = 1.0 / math.log2(sed_p + 1.0)
    return min(2.0, 1.0 / sed_prop)


def _sed_dual_pass(
    sed_vis_items: Sequence[SeedBatchCatalogItem],
    sed_qterms: Sequence[str],
    sed_tzone: str,
    sed_bscale: float,
    sed_sscale: float,
    sed_tier: int,
) -> List[SeedBatchRecallHit]:
    sed_pool = [it for it in sed_vis_items if not sed_tzone or it.crop_family == sed_tzone]
    if not sed_pool:
        return []
    sed_bmap, sed_mmap = sed_bm25_scores(sed_pool, sed_qterms, sed_bscale=sed_bscale)
    if not sed_bmap:
        return []
    sed_smap: Dict[str, float] = {}
    sed_nmap: Dict[str, str] = {}
    for crop_pack in sed_pool:
        if crop_pack.seed_id in sed_bmap:
            sed_sv, sed_nt = sed_secondary_channel_score(crop_pack, sed_qterms, sed_tzone, sed_sscale=sed_sscale)
            sed_smap[crop_pack.seed_id] = sed_sv
            sed_nmap[crop_pack.seed_id] = sed_nt

    sed_bord = sorted(sed_bmap, key=lambda iid: (-sed_bmap[iid], iid))
    sed_sord = sorted(sed_smap, key=lambda iid: (-sed_smap[iid], iid))
    sed_brk = {iid: idx + 1 for idx, iid in enumerate(sed_bord)}
    sed_srk = {iid: idx + 1 for idx, iid in enumerate(sed_sord)}
    sed_imap = {it.seed_id: it for it in sed_pool}

    sed_out: List[SeedBatchRecallHit] = []
    for sed_iid in sed_bord:
        sed_ra = sed_brk[sed_iid]
        sed_rb = sed_srk.get(sed_iid, len(sed_sord) + 1)
        sed_rrf = (1.0 / (60.0 + sed_ra)) + (1.0 / (60.0 + sed_rb))
        sed_iw = sed_ips_weight(sed_imap[sed_iid].variety_exp_pos)
        sed_out.append(
            SeedBatchRecallHit(
                seed_id=sed_iid,
                sed_bm25=sed_bmap[sed_iid],
                sed_sec_raw=sed_smap.get(sed_iid, 0.0),
                sed_rrf=sed_rrf * (0.85 + 0.15 * sed_iw),
                sed_ips=sed_iw,
                sed_matched=sed_mmap.get(sed_iid, ()),
                sed_ch_note=sed_nmap.get(sed_iid, "sed_rrf"),
                sed_tier=sed_tier,
            )
        )
    sed_out.sort(key=lambda h: (-h.sed_rrf, h.seed_id))
    return sed_out


def sed_execute_recall(
    sed_vis_items: Sequence[SeedBatchCatalogItem],
    sed_qterms: Sequence[str],
    sed_tzone: str = "",
    sed_all_masked: bool = False,
    sed_mreason: str = "",
    sed_bscale: float = 1.0,
    sed_sscale: float = 1.0,
) -> SeedBatchRecallResult:
    if sed_all_masked:
        return SeedBatchRecallResult(
            sed_status=sed_mreason or "SED_ALL_MASKED",
            sed_tier_used=0,
            sed_trace=("sed:all_candidates_masked",),
            sed_hits=(),
        )
    if not sed_vis_items:
        return SeedBatchRecallResult(
            sed_status="SED_CORPUS_EMPTY",
            sed_tier_used=0,
            sed_trace=("sed:visible_corpus_empty",),
            sed_hits=(),
        )
    sed_trc: List[str] = ["sed:tier0_strict_visible_recall"]
    sed_rhits = _sed_dual_pass(sed_vis_items, sed_qterms, sed_tzone, sed_bscale, sed_sscale, sed_tier=0)

    if not sed_rhits and sed_tzone:
        sed_rhits = _sed_dual_pass(sed_vis_items, sed_qterms, "", sed_bscale, sed_sscale, sed_tier=0)

    if not sed_rhits:
        sed_trc.append("sed:zero_relevant_hits")
        return SeedBatchRecallResult(
            sed_status="SED_ZERO_RELEVANT_HITS",
            sed_tier_used=0,
            sed_trace=tuple(sed_trc),
            sed_hits=(),
        )
    sed_tu = sed_rhits[0].sed_tier
    sed_code = "SED_RELAXED_OK" if sed_tu > 0 else "SED_OK"
    return SeedBatchRecallResult(
        sed_status=sed_code,
        sed_tier_used=sed_tu,
        sed_trace=tuple(sed_trc),
        sed_hits=tuple(sed_rhits),
    )
