from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchRecallHit:
    seed_id: str
    sed_bm25: float
    sed_sec_raw: float
    sed_rrf: float
    sed_ips: float
    sed_matched: Tuple[str, ...]
    sed_ch_note: str
    sed_tier: int = 0

    def serialize_sed_hit(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "bm25_raw": round(self.sed_bm25, 6),
            "secondary_raw": round(self.sed_sec_raw, 6),
            "rrf_score": round(self.sed_rrf, 6),
            "ips_weight": round(self.sed_ips, 6),
            "matched_terms": list(self.sed_matched),
            "channel_note": self.sed_ch_note,
            "relaxation_tier": self.sed_tier,
        }


@dataclass(frozen=True)
class SeedBatchRecallResult:
    sed_status: str
    sed_tier_used: int
    sed_trace: Tuple[str, ...] = field(default_factory=tuple)
    sed_hits: Tuple[SeedBatchRecallHit, ...] = field(default_factory=tuple)

    def serialize_sed_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.sed_status,
            "relaxation_tier": self.sed_tier_used,
            "relaxation_trace": list(self.sed_trace),
            "hits": [h.serialize_sed_hit() for h in self.sed_hits],
        }
