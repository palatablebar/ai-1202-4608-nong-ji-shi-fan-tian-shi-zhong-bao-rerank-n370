from typing import Dict, List, Optional, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.quarantine_rules.contracts import (
    SeedBatchAccessGrant,
    SeedBatchGateDecision,
    SeedBatchRestrictionRule,
)


def sed_in_half_open(sed_at: str, sed_start: str, sed_end: str) -> bool:
    return sed_start <= sed_at < sed_end


def sed_verify_user_acl(
    crop_pack: SeedBatchCatalogItem,
    sed_grant: Optional[SeedBatchAccessGrant],
    sed_at: str,
) -> Optional[str]:
    if sed_grant is not None and sed_grant.sed_revoked:
        return "SED_OPERATOR_SUSPENDED"
    return None


def sed_evaluate_visibility(
    crop_packs: Sequence[SeedBatchCatalogItem],
    sed_rules: Sequence[SeedBatchRestrictionRule],
    sed_at: str,
    sed_grant: Optional[SeedBatchAccessGrant] = None,
) -> Tuple[List[str], List[SeedBatchGateDecision], bool, str]:
    sed_by_id: Dict[str, List[SeedBatchRestrictionRule]] = {}
    for sed_rule in sed_rules:
        sed_by_id.setdefault(sed_rule.seed_id, []).append(sed_rule)

    sed_vis: List[str] = []
    sed_blk: List[SeedBatchGateDecision] = []

    for crop_pack in sorted(crop_packs, key=lambda x: x.seed_id):
        sed_irules = sorted(sed_by_id.get(crop_pack.seed_id, []), key=lambda r: (r.sed_win_start, r.sed_block_reason))
        sed_hit_reason: Optional[str] = None
        for sed_rule in sed_irules:
            if sed_rule.sed_is_blocked and sed_in_half_open(sed_at, sed_rule.sed_win_start, sed_rule.sed_win_end):
                sed_hit_reason = sed_rule.sed_block_reason
                break
        if sed_hit_reason is not None:
            sed_blk.append(SeedBatchGateDecision(crop_pack.seed_id, False, sed_hit_reason))
            continue

        if not sed_in_half_open(sed_at, crop_pack.sed_win_start, crop_pack.sed_win_end):
            sed_blk.append(SeedBatchGateDecision(crop_pack.seed_id, False, "SED_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        sed_acl_err = sed_verify_user_acl(crop_pack, sed_grant, sed_at)
        if sed_acl_err is not None:
            sed_blk.append(SeedBatchGateDecision(crop_pack.seed_id, False, sed_acl_err))
            continue

        sed_vis.append(crop_pack.seed_id)

    if not crop_packs:
        return [], sed_blk, False, "SED_CORPUS_EMPTY"
    if not sed_vis:
        sed_top = sed_blk[0].sed_block_reason if sed_blk else "SED_ALL_MASKED"
        return [], sed_blk, True, sed_top
    return sed_vis, sed_blk, False, ""
