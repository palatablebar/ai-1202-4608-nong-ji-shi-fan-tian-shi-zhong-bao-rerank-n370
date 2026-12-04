from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchCatalogItem:
    seed_id: str
    variety_title: str
    crop_family: str
    variety_code: str
    sed_tags: Tuple[str, ...]
    germination_rate: float
    sed_base_score: float
    variety_exp_pos: int
    variety_is_new: bool
    sed_win_start: str
    sed_win_end: str
    sed_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_sed_item(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "title": self.variety_title,
            "crop_family": self.crop_family,
            "spec_code": self.variety_code,
            "tags": list(self.sed_tags),
            "germination_rate": self.germination_rate,
            "sed_base_score": self.sed_base_score,
            "exposure_pos": self.variety_exp_pos,
            "is_new": self.variety_is_new,
            "window_start": self.sed_win_start,
            "window_end": self.sed_win_end,
            "extra_meta": dict(self.sed_meta),
        }


@dataclass(frozen=True)
class SeedBatchRejectedRow:
    sed_row_idx: int
    sed_cand_id: str
    sed_block_reason: str
    sed_detail: str

    def serialize_sed_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.sed_row_idx,
            "candidate_id": self.sed_cand_id,
            "reason_code": self.sed_block_reason,
            "detail": self.sed_detail,
        }


@dataclass(frozen=True)
class SeedBatchStageSummary:
    sed_batch_id: str
    sed_accepted_n: int
    sed_rejected_rows: Tuple[SeedBatchRejectedRow, ...]

    def serialize_sed_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.sed_batch_id,
            "accepted_count": self.sed_accepted_n,
            "rejected": [r.serialize_sed_rejected() for r in self.sed_rejected_rows],
        }


@dataclass(frozen=True)
class SeedBatchEditionRecord:
    sed_generation: int
    sed_item_n: int
    sed_source_action: str
    sed_pub_at: str

    def serialize_sed_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.sed_generation,
            "item_count": self.sed_item_n,
            "source_action": self.sed_source_action,
            "published_at": self.sed_pub_at,
        }
