from typing import Sequence

from seedpacket.crop_normalizer.contracts import SeedBatchParsedQuery
from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.quarantine_rules.contracts import SeedBatchVisibilitySnapshot
from seedpacket.plot_recall.contracts import SeedBatchRecallResult
from seedpacket.plot_recall.trait_recall import sed_execute_recall


class SeedBatchRecallService:
    def retrieve_sed_candidates(
        self,
        sed_parsed: SeedBatchParsedQuery,
        crop_packs: Sequence[SeedBatchCatalogItem],
        sed_vis: SeedBatchVisibilitySnapshot,
        sed_tzone: str = "",
        sed_bscale: float = 1.0,
        sed_sscale: float = 1.0,
    ) -> SeedBatchRecallResult:
        sed_vset = set(sed_vis.sed_visible_ids)
        sed_vitems = [it for it in crop_packs if it.seed_id in sed_vset]
        return sed_execute_recall(
            sed_vis_items=sed_vitems,
            sed_qterms=sed_parsed.sed_terms,
            sed_tzone=sed_tzone,
            sed_all_masked=sed_vis.sed_all_masked,
            sed_mreason=sed_vis.sed_mask_reason,
            sed_bscale=sed_bscale,
            sed_sscale=sed_sscale,
        )
