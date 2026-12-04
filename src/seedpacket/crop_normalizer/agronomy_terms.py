import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from seedpacket.crop_normalizer.contracts import (
    SeedBatchOverlapWarning,
    SeedBatchTermRule,
    SeedBatchTokenSpan,
)

_SED_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def sed_project_nfkc_offsets(variety_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    sed_spans: List[Tuple[int, int]] = []
    sed_chars: List[str] = []
    sed_pos = 0
    sed_len = len(variety_query)
    while sed_pos < sed_len:
        sed_end = sed_pos + 1
        while sed_end < sed_len and unicodedata.combining(variety_query[sed_end]):
            sed_end += 1
        sed_cluster = variety_query[sed_pos:sed_end]
        sed_nfkc = unicodedata.normalize("NFKC", sed_cluster)
        sed_bare = "".join(ch for ch in sed_nfkc if not unicodedata.combining(ch))
        sed_low = sed_bare.lower()
        for sed_ch in sed_low:
            sed_chars.append(sed_ch)
            sed_spans.append((sed_pos, sed_end))
        sed_pos = sed_end
    return sed_spans, "".join(sed_chars), sed_chars


def sed_detect_rule_overlaps(sed_rules: Sequence[SeedBatchTermRule]) -> List[SeedBatchOverlapWarning]:
    sed_grouped: Dict[str, List[SeedBatchTermRule]] = {}
    for sed_rule in sed_rules:
        _, sed_k, _ = sed_project_nfkc_offsets(sed_rule.sed_alias_src)
        sed_grouped.setdefault(sed_k.strip(), []).append(sed_rule)
    sed_warns: List[SeedBatchOverlapWarning] = []
    for sed_src in sorted(sed_grouped):
        sed_ord = sorted(sed_grouped[sed_src], key=lambda r: (r.sed_eff_start, r.sed_eff_end, r.sed_rule_id))
        for sed_i in range(len(sed_ord)):
            sed_l = sed_ord[sed_i]
            for sed_j in range(sed_i + 1, len(sed_ord)):
                sed_r = sed_ord[sed_j]
                if sed_r.sed_eff_start < sed_l.sed_eff_end and sed_l.sed_eff_start < sed_r.sed_eff_end:
                    if sed_l.sed_canon_dst != sed_r.sed_canon_dst:
                        sed_warns.append(
                            SeedBatchOverlapWarning(
                                sed_alias_src=sed_src,
                                sed_first_rule=sed_l.sed_rule_id,
                                sed_second_rule=sed_r.sed_rule_id,
                                sed_ov_start=max(sed_l.sed_eff_start, sed_r.sed_eff_start),
                                sed_ov_end=min(sed_l.sed_eff_end, sed_r.sed_eff_end),
                            )
                        )
    return sed_warns


def sed_build_equivalence_classes(sed_rules: Sequence[SeedBatchTermRule]) -> Dict[str, Tuple[str, ...]]:
    sed_parent: Dict[str, str] = {}

    def sed_find(sed_node: str) -> str:
        while sed_parent[sed_node] != sed_node:
            sed_parent[sed_node] = sed_parent[sed_parent[sed_node]]
            sed_node = sed_parent[sed_node]
        return sed_node

    def sed_unite(sed_a: str, sed_b: str) -> None:
        sed_parent.setdefault(sed_a, sed_a)
        sed_parent.setdefault(sed_b, sed_b)
        sed_ra, sed_rb = sed_find(sed_a), sed_find(sed_b)
        if sed_ra != sed_rb:
            if sed_ra < sed_rb:
                sed_parent[sed_rb] = sed_ra
            else:
                sed_parent[sed_ra] = sed_rb

    for sed_rule in sorted(sed_rules, key=lambda r: r.sed_rule_id):
        _, sed_sn, _ = sed_project_nfkc_offsets(sed_rule.sed_alias_src)
        _, sed_cn, _ = sed_project_nfkc_offsets(sed_rule.sed_canon_dst)
        sed_sc, sed_cc = sed_sn.strip(), sed_cn.strip()
        if sed_sc and sed_cc:
            sed_unite(sed_sc, sed_cc)
            if sed_rule.sed_equiv_grp:
                sed_unite(sed_rule.sed_equiv_grp.lower(), sed_cc)

    sed_buckets: Dict[str, List[str]] = {}
    for sed_node in sorted(sed_parent):
        sed_buckets.setdefault(sed_find(sed_node), []).append(sed_node)
    sed_classes: Dict[str, Tuple[str, ...]] = {}
    for sed_members in sed_buckets.values():
        sed_sorted_m = tuple(sorted(set(sed_members)))
        sed_classes[sed_sorted_m[0]] = sed_sorted_m
    return sed_classes


def sed_select_best_rules(sed_rules: Sequence[SeedBatchTermRule], sed_at: str) -> Dict[str, SeedBatchTermRule]:
    sed_active: Dict[str, List[SeedBatchTermRule]] = {}
    for sed_rule in sed_rules:
        if sed_rule.sed_eff_start <= sed_at < sed_rule.sed_eff_end:
            _, sed_ns, _ = sed_project_nfkc_offsets(sed_rule.sed_alias_src)
            sed_key = sed_ns.strip()
            if sed_key:
                sed_active.setdefault(sed_key, []).append(sed_rule)
    sed_chosen: Dict[str, SeedBatchTermRule] = {}
    for sed_key, sed_cands in sed_active.items():
        sed_ranked = sorted(sed_cands, key=lambda r: (-r.sed_rule_prio, r.sed_rule_id))
        sed_chosen[sed_key] = sed_ranked[0]
    return sed_chosen


def sed_rewrite_with_spans(
    variety_query: str,
    sed_active_map: Dict[str, SeedBatchTermRule],
) -> Tuple[str, str, List[SeedBatchTokenSpan], List[str]]:
    sed_cspans, sed_norm_txt, _ = sed_project_nfkc_offsets(variety_query)
    sed_tok_spans: List[SeedBatchTokenSpan] = []
    sed_parts: List[str] = []
    sed_exp: List[str] = []
    sed_seen = set()

    for sed_m in _SED_TOKEN_RE.finditer(sed_norm_txt):
        sed_ns, sed_ne = sed_m.start(), sed_m.end()
        if sed_ns >= len(sed_cspans) or sed_ne - 1 >= len(sed_cspans):
            continue
        sed_os = sed_cspans[sed_ns][0]
        sed_oe = sed_cspans[sed_ne - 1][1]
        sed_surf = variety_query[sed_os:sed_oe]
        sed_tn = sed_m.group(0)
        sed_hit_rule = sed_active_map.get(sed_tn)
        if sed_hit_rule is None:
            for sed_sk in sorted(sed_active_map, key=lambda k: (-len(k), k)):
                if sed_sk in sed_tn:
                    sed_hit_rule = sed_active_map[sed_sk]
                    break
        if sed_hit_rule is not None:
            _, sed_cn, _ = sed_project_nfkc_offsets(sed_hit_rule.sed_canon_dst)
            sed_rw = sed_cn.strip()
            sed_rid = sed_hit_rule.sed_rule_id
        else:
            sed_rw = sed_tn
            sed_rid = ""
        sed_tok_spans.append(
            SeedBatchTokenSpan(
                sed_surface=sed_surf,
                sed_normalized=sed_tn,
                sed_orig_start=sed_os,
                sed_orig_end=sed_oe,
                sed_rewritten=sed_rw,
                sed_rule_id=sed_rid,
            )
        )
        sed_parts.append(sed_rw)
        for sed_w in sed_rw.split():
            if sed_w and sed_w not in sed_seen:
                sed_seen.add(sed_w)
                sed_exp.append(sed_w)
        if sed_tn and sed_tn not in sed_seen:
            sed_seen.add(sed_tn)
            sed_exp.append(sed_tn)

    return sed_norm_txt, " ".join(sed_parts), sed_tok_spans, sed_exp


def sed_merge_dialog_context(sed_cur_terms: List[str], sed_history: List[str]) -> Tuple[str, ...]:
    sed_extra: List[str] = []
    for sed_hint in sed_history[:2]:
        sed_clean = sed_hint.strip()
        if sed_clean and sed_clean not in sed_cur_terms:
            sed_extra.append(sed_clean)
    return tuple(sed_extra)

