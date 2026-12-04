from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchRestrictionRule:
    seed_id: str
    sed_block_reason: str
    sed_win_start: str
    sed_win_end: str
    sed_is_blocked: bool

    def serialize_sed_restriction(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "reason_code": self.sed_block_reason,
            "win_start": self.sed_win_start,
            "win_end": self.sed_win_end,
            "suspended": self.sed_is_blocked,
        }


@dataclass(frozen=True)
class SeedBatchAccessGrant:
    sed_user_id: str
    sed_tenant: str
    sed_role: str
    sed_win_start: str
    sed_win_end: str
    sed_revoked: bool

    def serialize_sed_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.sed_user_id,
            "tenant": self.sed_tenant,
            "role": self.sed_role,
            "win_start": self.sed_win_start,
            "win_end": self.sed_win_end,
            "revoked": self.sed_revoked,
        }


@dataclass(frozen=True)
class SeedBatchGateDecision:
    seed_id: str
    sed_allowed: bool
    sed_block_reason: str

    def serialize_sed_decision(self) -> Dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "allowed": self.sed_allowed,
            "reason_code": self.sed_block_reason,
        }


@dataclass(frozen=True)
class SeedBatchVisibilitySnapshot:
    sed_rest_gen: int
    sed_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    sed_blocked: Tuple[SeedBatchGateDecision, ...] = field(default_factory=tuple)
    sed_all_masked: bool = False
    sed_mask_reason: str = ""

    def serialize_sed_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.sed_rest_gen,
            "visible_ids": list(self.sed_visible_ids),
            "blocked": [b.serialize_sed_decision() for b in self.sed_blocked],
            "all_masked": self.sed_all_masked,
            "mask_reason": self.sed_mask_reason,
        }
