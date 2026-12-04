from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchEditionVector:
    sed_lex_g: int
    sed_cat_g: int
    sed_res_g: int
    sed_tel_g: int

    def serialize_sed_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.sed_lex_g,
            "catalog": self.sed_cat_g,
            "restriction": self.sed_res_g,
            "telemetry": self.sed_tel_g,
        }


@dataclass(frozen=True)
class TrialManifest:
    sed_receipt_id: str
    sed_issued_at: str
    sed_query_text: str
    sed_outcome_code: str
    sed_editions: SeedBatchEditionVector
    sed_edition_digest: str
    sed_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    sed_feedback_cnt: int = 0

    def serialize_sed_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.sed_receipt_id,
            "issued_at": self.sed_issued_at,
            "query_text": self.sed_query_text,
            "outcome_code": self.sed_outcome_code,
            "editions": self.sed_editions.serialize_sed_editions(),
            "edition_digest": self.sed_edition_digest,
            "item_ids": list(self.sed_item_ids),
            "feedback_count": self.sed_feedback_cnt,
        }


@dataclass(frozen=True)
class SeedBatchReceiptCheck:
    sed_receipt_id: str
    sed_valid: bool
    sed_block_reason: str
    sed_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    sed_bound_ed: Dict[str, int] = field(default_factory=dict)
    sed_live_ed: Dict[str, int] = field(default_factory=dict)

    def serialize_sed_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.sed_receipt_id,
            "valid": self.sed_valid,
            "reason_code": self.sed_block_reason,
            "mismatched_slots": list(self.sed_mismatched),
            "bound_editions": dict(self.sed_bound_ed),
            "live_editions": dict(self.sed_live_ed),
        }
